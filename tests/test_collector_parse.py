"""collector.py のフィード解析・記事抽出のテスト（タスク 5.1）。"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from itertools import count
from pathlib import Path

import pytest

from briefbot.collector import (
    SUMMARY_MAX_CHARS,
    FeedParseError,
    TimeWindow,
    article_ids,
    clean_text,
    parse_feed,
)
from briefbot.models import FeedSource

FIXTURES = Path(__file__).parent / "fixtures" / "feeds"
JST = timezone(timedelta(hours=9))

# JST 2026-12-12 18:00 < published <= JST 2026-12-13 06:00
WINDOW = TimeWindow(
    start=datetime(2026, 12, 12, 18, 0, tzinfo=JST),
    end=datetime(2026, 12, 13, 6, 0, tzinfo=JST),
)


def _source(genre: str = "it-security", name: str = "Sample") -> FeedSource:
    return FeedSource.model_validate(
        {"name": name, "url": "https://news.example.com/feed", "genre": genre, "origin": "feed"}
    )


def _ids() -> Iterator[str]:
    return article_ids()


def _read(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class TestTimeWindow:
    def test_ending_at_builds_window_of_given_hours(self) -> None:
        end = datetime(2026, 12, 13, 6, 0, tzinfo=JST)

        window = TimeWindow.ending_at(end, hours=12)

        assert window.start == datetime(2026, 12, 12, 18, 0, tzinfo=JST)
        assert window.end == end

    def test_contains_excludes_start_and_includes_end(self) -> None:
        assert not WINDOW.contains(WINDOW.start)
        assert WINDOW.contains(WINDOW.start + timedelta(seconds=1))
        assert WINDOW.contains(WINDOW.end)
        assert not WINDOW.contains(WINDOW.end + timedelta(seconds=1))

    def test_rejects_naive_datetime(self) -> None:
        with pytest.raises(ValueError):
            TimeWindow(start=datetime(2026, 12, 12, 18, 0), end=WINDOW.end)

    def test_rejects_start_after_end(self) -> None:
        with pytest.raises(ValueError):
            TimeWindow(start=WINDOW.end, end=WINDOW.start)


class TestArticleIds:
    def test_generates_short_sequential_ids(self) -> None:
        ids = article_ids()

        assert [next(ids) for _ in range(3)] == ["a1", "a2", "a3"]


class TestCleanText:
    def test_strips_tags_and_unescapes_entities(self) -> None:
        assert clean_text("<p>深刻な<b>脆弱性</b> &amp; 対応</p>") == "深刻な脆弱性 & 対応"

    def test_collapses_whitespace(self) -> None:
        assert clean_text("<div>a\n\n  b</div><p>c</p>") == "a b c"

    def test_drops_script_and_style_content(self) -> None:
        assert clean_text("<style>p{}</style>本文<script>alert(1)</script>") == "本文"

    def test_truncates_to_max_chars_with_ellipsis(self) -> None:
        text = clean_text("あ" * 1000, max_chars=SUMMARY_MAX_CHARS)

        assert len(text) == SUMMARY_MAX_CHARS
        assert text.endswith("…")

    def test_keeps_text_at_exact_limit(self) -> None:
        assert clean_text("あ" * 10, max_chars=10) == "あ" * 10


class TestParseRss2:
    def test_extracts_articles_within_window_only(self) -> None:
        articles = parse_feed(_read("rss2.xml"), _source(), WINDOW, _ids())

        assert [a.title for a in articles] == ["新しい脆弱性が公開", "ウィンドウ終了ちょうどの記事"]

    def test_fills_fields_from_entry(self) -> None:
        source = _source()

        first = parse_feed(_read("rss2.xml"), source, WINDOW, _ids())[0]

        assert first.id == "a1"
        assert first.url == "https://news.example.com/articles/1?utm_source=rss"
        assert first.normalized_url == "https://news.example.com/articles/1"
        assert first.published_at == datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
        assert first.summary == "深刻な脆弱性が公開されました。& 早急な対応が必要です。"
        assert first.source == source

    def test_published_at_is_timezone_aware(self) -> None:
        articles = parse_feed(_read("rss2.xml"), _source(), WINDOW, _ids())

        assert all(a.published_at.tzinfo is not None for a in articles)

    def test_records_skipped_counts(self) -> None:
        stats: dict[str, int] = {}

        parse_feed(_read("rss2.xml"), _source(), WINDOW, _ids(), stats=stats)

        assert stats == {
            "articles_outside_window": 2,
            "articles_without_date": 1,
            "articles_without_url": 1,
        }


class TestParseAtom:
    def test_prefers_published_over_updated(self) -> None:
        articles = parse_feed(_read("atom.xml"), _source("auto"), WINDOW, _ids())

        assert articles[0].published_at == datetime(2026, 12, 12, 19, 0, tzinfo=UTC)

    def test_falls_back_to_updated_and_content(self) -> None:
        window = TimeWindow.ending_at(datetime(2026, 12, 12, 21, 0, tzinfo=UTC), hours=12)

        articles = parse_feed(_read("atom.xml"), _source("auto"), window, _ids())

        updated_only = next(a for a in articles if a.title == "Only updated date")
        assert updated_only.published_at == datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
        assert updated_only.summary == "Body from content"

    def test_strips_html_from_summary(self) -> None:
        articles = parse_feed(_read("atom.xml"), _source("auto"), WINDOW, _ids())

        assert articles[0].summary == "Version 2.0 brings async support."


class TestParseRdf:
    def test_uses_dc_date(self) -> None:
        articles = parse_feed(_read("rdf.xml"), _source(), WINDOW, _ids())

        assert len(articles) == 1
        assert articles[0].title == "JVNVU#1: 製品 X に脆弱性"
        assert articles[0].published_at == datetime(2026, 12, 12, 18, 0, tzinfo=UTC)
        assert articles[0].url == "https://rdf.example.jp/vu/1"


class TestParseCommon:
    def test_ids_continue_across_feeds(self) -> None:
        ids = article_ids()

        first = parse_feed(_read("rss2.xml"), _source(), WINDOW, ids)
        second = parse_feed(_read("rdf.xml"), _source(), WINDOW, ids)

        assert [a.id for a in first + second] == ["a1", "a2", "a3"]

    def test_truncates_long_summary(self) -> None:
        body = "長い本文" * 300
        feed = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
        <item><title>long</title><link>https://ex.com/a</link><description>{body}</description>
        <pubDate>Sat, 12 Dec 2026 20:00:00 +0000</pubDate></item></channel></rss>""".encode()

        article = parse_feed(feed, _source(), WINDOW, _ids())[0]

        assert len(article.summary) == SUMMARY_MAX_CHARS

    def test_skips_entry_without_title(self) -> None:
        feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
        <item><link>https://ex.com/a</link><description>no title</description>
        <pubDate>Sat, 12 Dec 2026 20:00:00 +0000</pubDate></item></channel></rss>"""
        stats: dict[str, int] = {}

        assert parse_feed(feed, _source(), WINDOW, _ids(), stats=stats) == []
        assert stats == {"articles_without_title": 1}

    def test_skips_non_http_link(self) -> None:
        feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
        <item><title>x</title><link>javascript:alert(1)</link>
        <pubDate>Sat, 12 Dec 2026 20:00:00 +0000</pubDate></item></channel></rss>"""

        assert parse_feed(feed, _source(), WINDOW, _ids()) == []

    def test_empty_summary_is_allowed(self) -> None:
        feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
        <item><title>x</title><link>https://ex.com/a</link>
        <pubDate>Sat, 12 Dec 2026 20:00:00 +0000</pubDate></item></channel></rss>"""

        assert parse_feed(feed, _source(), WINDOW, _ids())[0].summary == ""

    def test_feed_without_entries_returns_empty_list(self) -> None:
        feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
        </channel></rss>"""

        assert parse_feed(feed, _source(), WINDOW, _ids()) == []

    @pytest.mark.parametrize(
        "content",
        [b"<<not xml at all", b"<html><body>Not a feed</body></html>", b""],
    )
    def test_raises_on_unparseable_content(self, content: bytes) -> None:
        with pytest.raises(FeedParseError):
            parse_feed(content, _source(), WINDOW, _ids())

    def test_unused_ids_are_not_consumed_by_skipped_entries(self) -> None:
        ids = count(1)
        generated = (f"a{n}" for n in ids)

        articles = parse_feed(_read("rss2.xml"), _source(), WINDOW, generated)

        assert [a.id for a in articles] == ["a1", "a2"]
