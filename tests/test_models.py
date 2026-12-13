"""models.py のテスト。"""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from briefbot.models import GENRE_IDS, Article, DigestItem, FeedSource, ScoredArticle

JST = timezone(timedelta(hours=9))


def make_source(**overrides: Any) -> FeedSource:
    data: dict[str, Any] = {
        "name": "JVN",
        "url": "https://jvn.jp/rss/jvn.rdf",
        "genre": "it-security",
        "origin": "feed",
    }
    data.update(overrides)
    return FeedSource.model_validate(data)


def make_article(**overrides: Any) -> Article:
    data: dict[str, Any] = {
        "id": "a1",
        "title": "タイトル",
        "url": "https://example.com/news/1?utm_source=rss",
        "normalized_url": "https://example.com/news/1",
        "published_at": datetime(2026, 12, 13, 6, 0, tzinfo=JST),
        "summary": "概要",
        "source": make_source(),
    }
    data.update(overrides)
    return Article.model_validate(data)


def make_digest(**overrides: Any) -> DigestItem:
    data: dict[str, Any] = {
        "genre": "economy",
        "title": "日本語タイトル",
        "summary": "日本語要約",
        "importance": 4,
        "url": "https://example.com/news/1",
        "source_name": "NHK 経済",
        "published_at": datetime(2026, 12, 13, 6, 0, tzinfo=UTC),
        "related_count": 1,
        "member_urls": ["https://example.com/news/1"],
    }
    data.update(overrides)
    return DigestItem.model_validate(data)


class TestGenreIds:
    def test_contains_four_genres(self) -> None:
        assert GENRE_IDS == ("it-security", "lang-framework", "economy", "society")


class TestFeedSource:
    def test_accepts_fixed_genre(self) -> None:
        source = make_source()

        assert source.genre == "it-security"
        assert str(source.url) == "https://jvn.jp/rss/jvn.rdf"

    def test_accepts_auto_genre(self) -> None:
        assert make_source(genre="auto").genre == "auto"

    def test_rejects_unknown_genre(self) -> None:
        with pytest.raises(ValidationError):
            make_source(genre="entertainment")

    def test_rejects_invalid_url(self) -> None:
        with pytest.raises(ValidationError):
            make_source(url="not a url")

    @pytest.mark.parametrize("origin", ["feed", "topic", "github", "community"])
    def test_accepts_known_origins(self, origin: str) -> None:
        assert make_source(origin=origin).origin == origin

    def test_rejects_unknown_origin(self) -> None:
        with pytest.raises(ValidationError):
            make_source(origin="other")


class TestArticle:
    def test_accepts_tz_aware_datetime(self) -> None:
        article = make_article()

        assert article.published_at.utcoffset() == timedelta(hours=9)

    def test_rejects_naive_datetime(self) -> None:
        with pytest.raises(ValidationError):
            make_article(published_at=datetime(2026, 12, 13, 6, 0))

    @pytest.mark.parametrize("field", ["id", "title", "url", "published_at", "source"])
    def test_requires_fields(self, field: str) -> None:
        data = make_article().model_dump()
        del data[field]

        with pytest.raises(ValidationError):
            Article.model_validate(data)


class TestScoredArticle:
    @pytest.mark.parametrize("importance", [1, 3, 5])
    def test_accepts_importance_in_range(self, importance: int) -> None:
        scored = ScoredArticle(article=make_article(), genre="it-security", importance=importance)

        assert scored.importance == importance

    @pytest.mark.parametrize("importance", [0, 6, -1])
    def test_rejects_importance_out_of_range(self, importance: int) -> None:
        with pytest.raises(ValidationError):
            ScoredArticle(article=make_article(), genre="it-security", importance=importance)

    def test_rejects_auto_or_excluded_genre(self) -> None:
        for genre in ("auto", "excluded"):
            with pytest.raises(ValidationError):
                ScoredArticle.model_validate(
                    {"article": make_article(), "genre": genre, "importance": 3}
                )


class TestDigestItem:
    def test_accepts_valid_item(self) -> None:
        item = make_digest()

        assert item.genre == "economy"
        assert item.related_count == 1

    def test_rejects_naive_datetime(self) -> None:
        with pytest.raises(ValidationError):
            make_digest(published_at=datetime(2026, 12, 13, 6, 0))

    @pytest.mark.parametrize("importance", [0, 6])
    def test_rejects_importance_out_of_range(self, importance: int) -> None:
        with pytest.raises(ValidationError):
            make_digest(importance=importance)

    def test_rejects_related_count_below_one(self) -> None:
        with pytest.raises(ValidationError):
            make_digest(related_count=0)


class TestDigestItemMemberUrls:
    def test_keeps_member_urls(self) -> None:
        item = make_digest(member_urls=["https://a.example/1", "https://b.example/2"])

        assert item.member_urls == ["https://a.example/1", "https://b.example/2"]

    def test_requires_at_least_one_member_url(self) -> None:
        with pytest.raises(ValidationError):
            make_digest(member_urls=[])
