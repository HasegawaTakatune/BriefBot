"""ドメインモデル。"""

from typing import Annotated, Final, Literal, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl

GenreId = Literal["it-security", "lang-framework", "economy", "society"]
"""通知先ジャンル（Discord チャンネル）の ID。"""

GENRE_IDS: Final[tuple[GenreId, ...]] = get_args(GenreId)

FeedGenre = Literal["it-security", "lang-framework", "economy", "society", "auto"]
"""フィードのジャンル。`auto` は総合フィード（Gemini がジャンルを判定する）。"""

FeedOrigin = Literal["feed", "topic", "github", "community"]
"""フィードの由来（feeds.yaml / 追跡対象の公式フィード / GitHub Releases / Zenn・Qiita）。"""

Importance = Annotated[int, Field(ge=1, le=5)]
"""重要度スコア（1〜5）。"""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FeedSource(_Model):
    """収集対象のフィード。"""

    name: str
    url: HttpUrl
    genre: FeedGenre
    origin: FeedOrigin


class Article(_Model):
    """フィードから抽出した記事。"""

    id: str
    """実行内で一意な短い ID（a1, a2, ...）。"""
    title: str
    url: str
    """元 URL（通知に使う）。"""
    normalized_url: str
    published_at: AwareDatetime
    summary: str
    """HTML 除去・切り詰め済みの本文概要。"""
    source: FeedSource


class ScoredArticle(_Model):
    """Gemini 第 1 段でジャンルと重要度が付与された記事。"""

    article: Article
    genre: GenreId
    importance: Importance


class DigestItem(_Model):
    """通知する要約項目。URL・配信元・公開日時・重要度は代表記事の元データから付与する。"""

    genre: GenreId
    title: str
    """日本語タイトル（Gemini）。"""
    summary: str
    """日本語要約（Gemini）。"""
    importance: Importance
    url: str
    source_name: str
    published_at: AwareDatetime
    related_count: int = Field(ge=1)
    """同一出来事としてまとめた記事数。"""
    member_urls: list[str] = Field(min_length=1)
    """グループに含まれる全記事の正規化 URL（代表記事を含む。元データ。通知履歴に使う）。"""
