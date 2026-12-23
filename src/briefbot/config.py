"""設定ファイル（config/*.yaml）の読み込み・検証と、追跡対象からの自動フィード展開。"""

from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError

from briefbot.models import FeedGenre, FeedSource, GenreId, Importance

SETTINGS_FILE: Final = "settings.yaml"
GENRES_FILE: Final = "genres.yaml"
FEEDS_FILE: Final = "feeds.yaml"
TOPICS_FILE: Final = "topics.yaml"

TOPIC_GENRE: Final[GenreId] = "lang-framework"
"""追跡対象から生成したフィードに割り当てるジャンル。"""

NonEmptyStr = Annotated[str, Field(min_length=1)]
GithubRepo = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")]
"""`owner/repo` 形式の GitHub リポジトリ。"""
CommunityTag = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")]
"""Zenn のトピック名 / Qiita のタグ名。"""
EnvVarName = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]*$")]


class ConfigError(Exception):
    """設定ファイルが不正。`problems` に「ファイル名: 項目パス: 理由」形式の問題を列挙する。"""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = list(problems)
        super().__init__("設定ファイルが不正です:\n" + "\n".join(f"  - {p}" for p in self.problems))


class _ConfigModel(BaseModel):
    # 項目名の打ち間違いを検出するため、未知の項目は拒否する
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- settings.yaml -------------------------------------------------------------------------


class FetchSettings(_ConfigModel):
    timeout_seconds: float = Field(default=15, gt=0)
    concurrency: int = Field(default=10, ge=1)


class GeminiSettings(_ConfigModel):
    # 既定値は config/settings.yaml と揃える（項目を省略しても同じモデル構成で動くように）
    model: NonEmptyStr = "gemini-4-hydrogen"
    fallback_models: tuple[NonEmptyStr, ...] = (
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
    )
    """主モデルが混雑・障害・1 日の上限で失敗したときに、この順に試すモデル（R9.6〜R9.8）。"""
    retries_before_fallback: int = Field(default=1, ge=0)
    """次に試すモデルがあるとき、切り替える前にそのモデルで再試行する回数。

    最後のモデルでは `max_retries` 回まで再試行する。
    """
    temperature: float | None = Field(default=None, ge=0, le=2)
    """指定した場合のみ API に送る。Gemini 3.6 以降のモデルでは非推奨（無視される）。"""
    batch_size: int = Field(default=25, ge=1)
    """第 1 段（採点）で 1 回に送る記事数。

    大きすぎると 1 回の応答に時間がかかり、`request_timeout_seconds` を超えてしまう。
    """
    min_interval_seconds: float = Field(default=6, ge=0)
    max_retries: int = Field(default=2, ge=0)
    retry_initial_wait_seconds: float = Field(default=15, gt=0)
    """再試行までの最初の待機時間。以降は 2 倍ずつ延ばす（上限 60 秒）。"""
    request_timeout_seconds: float = Field(default=120, gt=0)
    """API 呼び出し 1 回あたりのタイムアウト（応答がないまま待ち続けないようにする）。"""
    time_budget_seconds: float = Field(default=900, gt=0)
    """1 回の実行で Gemini 呼び出し（再試行・待機を含む）に使える合計時間。

    超えた場合は以降の呼び出し・再試行を行わず失敗として扱い、ジョブのタイムアウトを防ぐ。
    """
    rescore_failed_batches: bool = True
    """失敗した採点バッチを、全バッチの採点後に 1 回だけ再送する（R9.12）。"""
    rescore_wait_seconds: float = Field(default=30, ge=0)
    """再送前の待機時間。`time_budget_seconds` に含まれる。"""


class SelectionRule(_ConfigModel):
    """通知対象の選定条件。"""

    threshold: Importance = 4
    max_items: int = Field(default=10, ge=1)


class SelectionOverride(_ConfigModel):
    """ジャンル別の選定条件の上書き（指定した項目のみ上書きする）。"""

    threshold: Importance | None = None
    max_items: int | None = Field(default=None, ge=1)


class CommunityFeedsSettings(_ConfigModel):
    enabled: bool = False


class HistorySettings(_ConfigModel):
    """通知履歴（直近の通知と同じ記事・出来事を再通知しないための履歴）。"""

    path: NonEmptyStr = ".briefbot/history.json"
    """履歴ファイルのパス（実行時のカレントディレクトリからの相対パス）。"""
    retention_hours: int = Field(default=24, ge=1)
    """この時間内に通知した記事・出来事は再通知しない。"""


class Settings(_ConfigModel):
    """実行パラメータ（settings.yaml）。省略した項目は既定値を使う。"""

    timezone: NonEmptyStr = "Asia/Tokyo"
    window_hours: int = Field(default=12, ge=1)
    fetch: FetchSettings = FetchSettings()
    gemini: GeminiSettings = GeminiSettings()
    selection: SelectionRule = SelectionRule()
    summary_max_chars: int = Field(default=200, ge=1)
    community_feeds: CommunityFeedsSettings = CommunityFeedsSettings()
    history: HistorySettings = HistorySettings()


# --- genres.yaml / feeds.yaml / topics.yaml ------------------------------------------------


class GenreConfig(_ConfigModel):
    id: GenreId
    name: NonEmptyStr
    description: NonEmptyStr
    webhook_env: EnvVarName
    selection: SelectionOverride | None = None


class FeedConfig(_ConfigModel):
    name: NonEmptyStr
    url: HttpUrl
    genre: FeedGenre
    """固定ジャンルの ID、または総合フィードを表す `auto`。"""
    enabled: bool = True


class TopicConfig(_ConfigModel):
    name: NonEmptyStr
    keywords: list[NonEmptyStr] = Field(default_factory=list)
    feeds: list[HttpUrl] = Field(default_factory=list)
    github: GithubRepo | None = None
    zenn: CommunityTag | None = None
    qiita: CommunityTag | None = None
    enabled: bool = True


class _GenresFile(_ConfigModel):
    genres: list[GenreConfig]


class _FeedsFile(_ConfigModel):
    feeds: list[FeedConfig]


class _TopicsFile(_ConfigModel):
    topics: list[TopicConfig]


class AppConfig(_ConfigModel):
    """検証済みの設定一式。"""

    settings: Settings
    genres: list[GenreConfig]
    feeds: list[FeedConfig]
    topics: list[TopicConfig]

    def genre(self, genre_id: GenreId) -> GenreConfig:
        for genre in self.genres:
            if genre.id == genre_id:
                return genre
        raise KeyError(genre_id)

    def selection_rules(self) -> dict[GenreId, SelectionRule]:
        """ジャンルごとの選定条件（全体の既定値にジャンル別の上書きをマージしたもの）。"""
        base = self.settings.selection
        rules: dict[GenreId, SelectionRule] = {}
        for genre in self.genres:
            override = genre.selection.model_dump(exclude_none=True) if genre.selection else {}
            rules[genre.id] = base.model_copy(update=override)
        return rules


# --- 読み込み ------------------------------------------------------------------------------


def _read_yaml(path: Path, problems: list[str]) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        problems.append(f"{path.name}: ファイルが見つかりません（{path}）")
        return None
    except OSError as exc:
        problems.append(f"{path.name}: ファイルを読み込めません: {exc}")
        return None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        problems.append(f"{path.name}: YAML の構文が不正です: {exc}")
        return None
    return {} if data is None else data


def _format_loc(loc: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in loc) or "(root)"


def _validate[M: BaseModel](model: type[M], path: Path, problems: list[str]) -> M | None:
    data = _read_yaml(path, problems)
    if data is None:
        return None
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems.extend(
            f"{path.name}: {_format_loc(err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        return None


def _check_duplicates(
    file_name: str, section: str, field: str, values: Iterable[str], problems: list[str]
) -> None:
    seen: set[str] = set()
    for index, value in enumerate(values):
        if value in seen:
            problems.append(f"{file_name}: {section}.{index}.{field}: '{value}' が重複しています")
        seen.add(value)


def load_config(config_dir: Path) -> AppConfig:
    """`config_dir` 配下の設定ファイルを読み込み・検証する。

    不正な箇所が 1 つでもあれば、すべての問題を集めて `ConfigError` を送出する。
    """
    problems: list[str] = []
    settings = _validate(Settings, config_dir / SETTINGS_FILE, problems)
    genres_file = _validate(_GenresFile, config_dir / GENRES_FILE, problems)
    feeds_file = _validate(_FeedsFile, config_dir / FEEDS_FILE, problems)
    topics_file = _validate(_TopicsFile, config_dir / TOPICS_FILE, problems)

    if genres_file is not None:
        _check_duplicates(GENRES_FILE, "genres", "id", (g.id for g in genres_file.genres), problems)
    if feeds_file is not None:
        _check_duplicates(FEEDS_FILE, "feeds", "name", (f.name for f in feeds_file.feeds), problems)
    if topics_file is not None:
        _check_duplicates(
            TOPICS_FILE, "topics", "name", (t.name for t in topics_file.topics), problems
        )

    if genres_file is not None:
        defined = {g.id for g in genres_file.genres}
        if feeds_file is not None:
            for index, feed in enumerate(feeds_file.feeds):
                if feed.genre != "auto" and feed.genre not in defined:
                    problems.append(
                        f"{FEEDS_FILE}: feeds.{index}.genre: ジャンル '{feed.genre}' は "
                        f"{GENRES_FILE} に定義されていません"
                    )
        if topics_file is not None and topics_file.topics and TOPIC_GENRE not in defined:
            problems.append(
                f"{TOPICS_FILE}: topics: 追跡対象を使うにはジャンル '{TOPIC_GENRE}' を "
                f"{GENRES_FILE} に定義してください"
            )

    if (
        problems
        or settings is None
        or genres_file is None
        or feeds_file is None
        or topics_file is None
    ):
        raise ConfigError(problems)

    return AppConfig(
        settings=settings,
        genres=genres_file.genres,
        feeds=feeds_file.feeds,
        topics=topics_file.topics,
    )


# --- 自動フィード展開 ----------------------------------------------------------------------

GITHUB_RELEASES_URL: Final = "https://github.com/{repo}/releases.atom"
ZENN_TOPIC_URL: Final = "https://zenn.dev/topics/{tag}/feed"
QIITA_TAG_URL: Final = "https://qiita.com/tags/{tag}/feed"


def _topic_sources(topic: TopicConfig, community: bool) -> list[FeedSource]:
    sources = [
        FeedSource(name=f"{topic.name} ({url.host})", url=url, genre=TOPIC_GENRE, origin="topic")
        for url in topic.feeds
    ]
    if topic.github:
        sources.append(
            FeedSource.model_validate(
                {
                    "name": f"{topic.name} Releases (GitHub)",
                    "url": GITHUB_RELEASES_URL.format(repo=topic.github),
                    "genre": TOPIC_GENRE,
                    "origin": "github",
                }
            )
        )
    if community:
        for site, template, tag in (
            ("Zenn", ZENN_TOPIC_URL, topic.zenn),
            ("Qiita", QIITA_TAG_URL, topic.qiita),
        ):
            if tag:
                sources.append(
                    FeedSource.model_validate(
                        {
                            "name": f"{site}: {topic.name}",
                            "url": template.format(tag=tag),
                            "genre": TOPIC_GENRE,
                            "origin": "community",
                        }
                    )
                )
    return sources


def expand_feeds(config: AppConfig) -> list[FeedSource]:
    """収集対象のフィード一覧を作る。

    - feeds.yaml の有効なフィード
    - 有効な追跡対象の公式フィード（`lang-framework` 固定）と GitHub Releases の Atom
    - `community_feeds.enabled` が true の場合のみ、Zenn / Qiita のフィード

    同一 URL のフィードは 1 つにまとめる（先に現れたものを残すが、総合フィード（auto）よりも
    固定ジャンルのフィードを優先する）。
    """
    candidates = [
        FeedSource(name=feed.name, url=feed.url, genre=feed.genre, origin="feed")
        for feed in config.feeds
        if feed.enabled
    ]
    community = config.settings.community_feeds.enabled
    for topic in config.topics:
        if topic.enabled:
            candidates.extend(_topic_sources(topic, community))

    merged: dict[str, FeedSource] = {}
    for source in candidates:
        key = str(source.url)
        existing = merged.get(key)
        if existing is None or (existing.genre == "auto" and source.genre != "auto"):
            merged[key] = source
    return list(merged.values())
