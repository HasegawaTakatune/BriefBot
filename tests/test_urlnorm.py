"""urlnorm.py のテスト。"""

from datetime import UTC, datetime

import pytest

from briefbot.models import Article, FeedGenre, FeedSource
from briefbot.urlnorm import dedup_by_url, normalize_url


class TestNormalizeUrl:
    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            # トラッキングパラメータ
            (
                "https://example.com/a?utm_source=rss&utm_medium=feed&utm_campaign=x",
                "https://example.com/a",
            ),
            ("https://example.com/a?UTM_Source=rss", "https://example.com/a"),
            ("https://example.com/a?fbclid=abc", "https://example.com/a"),
            ("https://example.com/a?gclid=abc", "https://example.com/a"),
            ("https://example.com/a?id=1&utm_content=z&fbclid=f", "https://example.com/a?id=1"),
            # 末尾スラッシュ
            ("https://example.com/a/", "https://example.com/a"),
            ("https://example.com/", "https://example.com"),
            ("https://example.com", "https://example.com"),
            ("https://example.com/a/?id=1", "https://example.com/a?id=1"),
            # scheme / host の大文字小文字
            ("HTTPS://Example.COM/a", "https://example.com/a"),
            # フラグメント
            ("https://example.com/a#section-2", "https://example.com/a"),
            ("https://example.com/a?id=1#top", "https://example.com/a?id=1"),
            # クエリ順
            ("https://example.com/a?b=2&a=1", "https://example.com/a?a=1&b=2"),
            # 既定ポート
            ("https://example.com:443/a", "https://example.com/a"),
            ("http://example.com:80/a", "http://example.com/a"),
            ("http://example.com:8080/a", "http://example.com:8080/a"),
            # 前後の空白
            ("  https://example.com/a  ", "https://example.com/a"),
        ],
    )
    def test_normalizes(self, url: str, expected: str) -> None:
        assert normalize_url(url) == expected

    def test_keeps_path_case(self) -> None:
        assert normalize_url("https://example.com/News/ABC") == "https://example.com/News/ABC"

    def test_keeps_non_tracking_params_and_blank_values(self) -> None:
        assert normalize_url("https://example.com/a?q=&page=2") == "https://example.com/a?page=2&q="

    def test_equivalent_urls_normalize_to_same_value(self) -> None:
        variants = [
            "https://Example.com/news/1/?b=2&a=1&utm_source=rss",
            "https://example.com/news/1?a=1&b=2#comments",
            "HTTPS://EXAMPLE.COM/news/1/?fbclid=xyz&a=1&b=2",
        ]

        assert len({normalize_url(v) for v in variants}) == 1

    def test_different_paths_stay_different(self) -> None:
        assert normalize_url("https://example.com/a") != normalize_url("https://example.com/b")


def make_article(article_id: str, url: str, genre: FeedGenre, source_name: str) -> Article:
    return Article(
        id=article_id,
        title=f"title {article_id}",
        url=url,
        normalized_url=normalize_url(url),
        published_at=datetime(2026, 12, 13, tzinfo=UTC),
        summary="summary",
        source=FeedSource.model_validate(
            {
                "name": source_name,
                "url": "https://feeds.example.com/" + source_name,
                "genre": genre,
                "origin": "feed",
            }
        ),
    )


class TestDedupByUrl:
    def test_removes_duplicates_by_normalized_url(self) -> None:
        articles = [
            make_article("a1", "https://example.com/news/1?utm_source=hn", "auto", "hn"),
            make_article("a2", "https://example.com/news/2", "auto", "hn"),
            make_article("a3", "https://example.com/news/1/", "auto", "infoq"),
        ]

        result = dedup_by_url(articles)

        assert [a.id for a in result] == ["a1", "a2"]

    def test_keeps_first_when_all_auto(self) -> None:
        articles = [
            make_article("a1", "https://example.com/x", "auto", "hn"),
            make_article("a2", "https://example.com/x#c", "auto", "dev"),
        ]

        assert [a.id for a in dedup_by_url(articles)] == ["a1"]

    def test_prefers_fixed_genre_feed_over_auto(self) -> None:
        articles = [
            make_article("a1", "https://jvn.jp/vu/1?utm_source=hn", "auto", "hn"),
            make_article("a2", "https://example.com/other", "auto", "hn"),
            make_article("a3", "https://jvn.jp/vu/1", "it-security", "jvn"),
        ]

        result = dedup_by_url(articles)

        assert [a.id for a in result] == ["a3", "a2"]
        assert result[0].source.genre == "it-security"

    def test_keeps_first_fixed_genre_when_both_fixed(self) -> None:
        articles = [
            make_article("a1", "https://example.com/x", "economy", "nhk"),
            make_article("a2", "https://example.com/x/", "society", "yahoo"),
        ]

        result = dedup_by_url(articles)

        assert [a.id for a in result] == ["a1"]

    def test_fixed_genre_is_not_replaced_by_auto(self) -> None:
        articles = [
            make_article("a1", "https://example.com/x", "economy", "nhk"),
            make_article("a2", "https://example.com/x", "auto", "hn"),
        ]

        assert [a.id for a in dedup_by_url(articles)] == ["a1"]

    def test_empty_input(self) -> None:
        assert dedup_by_url([]) == []

    def test_does_not_mutate_input(self) -> None:
        articles = [
            make_article("a1", "https://example.com/x", "auto", "hn"),
            make_article("a2", "https://example.com/x", "economy", "nhk"),
        ]
        original = list(articles)

        dedup_by_url(articles)

        assert articles == original
