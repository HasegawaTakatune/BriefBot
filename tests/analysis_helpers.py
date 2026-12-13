"""analyzer / selector のテストで共通に使うデータ生成ヘルパー。"""

from datetime import UTC, datetime, timedelta
from typing import Any

from briefbot.analyzer import AnalysisContext
from briefbot.config import GenreConfig, TopicConfig
from briefbot.models import Article, FeedSource, ScoredArticle

BASE_TIME = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)

GENRES = (
    GenreConfig(
        id="it-security",
        name="IT・ITエンジニア・脆弱性",
        description="IT 業界・セキュリティ・脆弱性情報",
        webhook_env="DISCORD_WEBHOOK_IT_SECURITY",
    ),
    GenreConfig(
        id="lang-framework",
        name="言語・フレームワーク",
        description="プログラミング言語・フレームワークのリリースや動向",
        webhook_env="DISCORD_WEBHOOK_LANG_FRAMEWORK",
    ),
    GenreConfig(
        id="economy",
        name="経済",
        description="経済・金融・市場",
        webhook_env="DISCORD_WEBHOOK_ECONOMY",
    ),
    GenreConfig(
        id="society",
        name="政治・国内・国際",
        description="政治・社会・国際情勢",
        webhook_env="DISCORD_WEBHOOK_SOCIETY",
    ),
)

TOPICS = (
    TopicConfig(name="Laravel", keywords=["Laravel", "Eloquent"]),
    TopicConfig(name="Rust", keywords=["Rust", "Cargo"]),
    TopicConfig(name="Paused", keywords=["Paused"], enabled=False),
)


def context(**overrides: Any) -> AnalysisContext:
    values: dict[str, Any] = {
        "genres": GENRES,
        "topics": TOPICS,
        "batch_size": 40,
        "summary_max_chars": 200,
    }
    values.update(overrides)
    return AnalysisContext(**values)


def source(genre: str = "auto", name: str = "総合ニュース") -> FeedSource:
    return FeedSource.model_validate(
        {"name": name, "url": "https://feed.example.com/rss", "genre": genre, "origin": "feed"}
    )


def article(
    article_id: str,
    *,
    genre: str = "auto",
    title: str | None = None,
    summary: str | None = None,
    feed_name: str = "総合ニュース",
    minutes: int = 0,
) -> Article:
    return Article(
        id=article_id,
        title=title or f"タイトル {article_id}",
        url=f"https://news.example.com/{article_id}?utm_source=rss",
        normalized_url=f"https://news.example.com/{article_id}",
        published_at=BASE_TIME + timedelta(minutes=minutes),
        summary=summary if summary is not None else f"{article_id} の本文概要",
        source=source(genre, feed_name),
    )


def scored(
    article_id: str,
    *,
    genre: str = "it-security",
    importance: int = 4,
    minutes: int = 0,
    feed_name: str = "総合ニュース",
) -> ScoredArticle:
    return ScoredArticle.model_validate(
        {
            "article": article(article_id, minutes=minutes, feed_name=feed_name),
            "genre": genre,
            "importance": importance,
        }
    )


def score_result(
    article_id: str, genre: str = "it-security", importance: int = 4, sufficient: bool = True
) -> dict[str, Any]:
    return {"id": article_id, "genre": genre, "importance": importance, "sufficient": sufficient}
