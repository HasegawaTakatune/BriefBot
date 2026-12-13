"""フィードの取得・解析と、収集ウィンドウ内の記事の抽出。"""

import asyncio
import calendar
import logging
import re
import time
from collections.abc import Iterator, MutableMapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from itertools import count
from typing import Any, Final
from urllib.parse import urlsplit

import feedparser
import httpx

from briefbot.models import Article, FeedSource
from briefbot.report import RunReport
from briefbot.urlnorm import normalize_url

logger = logging.getLogger(__name__)

STAGE: Final = "collect"
USER_AGENT: Final = "BriefBot/0.1 (RSS reader)"
DEFAULT_TIMEOUT_SECONDS: Final = 15.0
DEFAULT_CONCURRENCY: Final = 10

SUMMARY_MAX_CHARS: Final = 800
"""本文概要の最大文字数。"""
ELLIPSIS: Final = "…"


class FeedParseError(Exception):
    """フィードの内容を RSS / Atom / RDF として解析できない。"""


class CollectError(Exception):
    """有効なフィードを 1 件も取得できなかった（R3.7）。"""


@dataclass(frozen=True)
class TimeWindow:
    """収集ウィンドウ。`start < published <= end` の記事を対象にする。"""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("TimeWindow には tz-aware な日時を指定してください")
        if self.start >= self.end:
            raise ValueError("TimeWindow の start は end より前である必要があります")

    @classmethod
    def ending_at(cls, end: datetime, hours: int) -> "TimeWindow":
        """`end` までの直近 `hours` 時間のウィンドウを作る。"""
        return cls(start=end - timedelta(hours=hours), end=end)

    def contains(self, moment: datetime) -> bool:
        return self.start < moment <= self.end


def article_ids() -> Iterator[str]:
    """実行内で一意な短い記事 ID（a1, a2, ...）を順に生成する。"""
    return (f"a{n}" for n in count(1))


# --- テキストの整形 ------------------------------------------------------------------------


class _TextExtractor(HTMLParser):
    _SKIP_TAGS: Final = frozenset({"script", "style"})
    # 境界で単語がつながらないよう空白を入れるブロック要素（インライン要素では入れない）
    _BLOCK_TAGS: Final = frozenset(
        {
            "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
            "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header",
            "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "td", "th",
            "tr", "ul",
        }
    )  # fmt: skip

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
        elif tag in self._BLOCK_TAGS:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self._BLOCK_TAGS:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


_WHITESPACE_RE: Final = re.compile(r"\s+")


def clean_text(value: str, max_chars: int | None = None) -> str:
    """HTML タグを除去して空白を畳み込み、必要なら `max_chars` 文字に切り詰める。"""
    extractor = _TextExtractor()
    extractor.feed(value)
    extractor.close()
    text = extractor.text()
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if max_chars is not None and len(text) > max_chars:
        text = text[: max_chars - len(ELLIPSIS)].rstrip() + ELLIPSIS
    return text


# --- フィードの解析 ------------------------------------------------------------------------


def _entry_datetime(entry: Any) -> datetime | None:
    """公開日時を `published_parsed` → `updated_parsed` の順で採用する（feedparser は UTC）。"""
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if isinstance(parsed, time.struct_time):
            return datetime.fromtimestamp(calendar.timegm(parsed), tz=UTC)
    return None


def _entry_url(entry: Any) -> str | None:
    link = (entry.get("link") or "").strip()
    if not link:
        return None
    parts = urlsplit(link)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    return link


def _entry_summary(entry: Any) -> str:
    raw = entry.get("summary") or ""
    if not raw:
        contents = entry.get("content") or []
        raw = next((c.get("value", "") for c in contents if c.get("value")), "")
    return clean_text(raw, max_chars=SUMMARY_MAX_CHARS)


def _bump(stats: MutableMapping[str, int] | None, key: str) -> None:
    if stats is not None:
        stats[key] = stats.get(key, 0) + 1


def parse_feed(
    content: bytes,
    source: FeedSource,
    window: TimeWindow,
    ids: Iterator[str],
    stats: MutableMapping[str, int] | None = None,
) -> list[Article]:
    """フィードのバイト列を解析し、収集ウィンドウ内の記事を `Article` として返す。

    - 公開日時（published → updated）・URL・タイトルのない記事は除外する
    - 本文概要は HTML を除去し、最大 `SUMMARY_MAX_CHARS` 文字に切り詰める
    - 採用した記事にだけ `ids` から ID を割り当てる
    - 除外した件数は理由ごとに `stats` へ加算する

    解析できない内容（フィードでない・壊れていて記事を 1 件も取り出せない）は `FeedParseError`。
    """
    parsed = feedparser.parse(content)
    entries = parsed.get("entries") or []
    if not entries and (parsed.get("bozo") or not parsed.get("version")):
        reason = parsed.get("bozo_exception") or "RSS / Atom / RDF として認識できません"
        raise FeedParseError(str(reason))

    articles: list[Article] = []
    for entry in entries:
        published_at = _entry_datetime(entry)
        if published_at is None:
            _bump(stats, "articles_without_date")
            continue
        url = _entry_url(entry)
        if url is None:
            _bump(stats, "articles_without_url")
            continue
        if not window.contains(published_at):
            _bump(stats, "articles_outside_window")
            continue
        title = clean_text(entry.get("title") or "")
        if not title:
            _bump(stats, "articles_without_title")
            continue
        articles.append(
            Article(
                id=next(ids),
                title=title,
                url=url,
                normalized_url=normalize_url(url),
                published_at=published_at,
                summary=_entry_summary(entry),
                source=source,
            )
        )
    return articles


# --- 並行取得 ------------------------------------------------------------------------------


def _describe_fetch_error(exc: httpx.HTTPError) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return f"タイムアウトしました（{type(exc).__name__}）"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} が返されました"
    if isinstance(exc, httpx.TransportError):
        return f"接続に失敗しました（{type(exc).__name__}: {exc}）"
    return f"取得に失敗しました（{type(exc).__name__}: {exc}）"


async def _fetch(
    client: httpx.AsyncClient, source: FeedSource, semaphore: asyncio.Semaphore
) -> bytes:
    async with semaphore:
        response = await client.get(str(source.url))
        response.raise_for_status()
        return response.content


async def collect(
    feeds: list[FeedSource],
    window: TimeWindow,
    report: RunReport,
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> list[Article]:
    """全フィードを並行取得・解析し、収集ウィンドウ内の記事を返す。

    - 同時接続数・タイムアウトを制限し、識別可能な User-Agent で取得する（R3.8）
    - 取得・解析に失敗したフィードは `report.warn()` してスキップする（R3.6）
    - 1 件も取得できなかった場合（フィードが 0 件の場合を含む）は `CollectError`（R3.7）
    - 記事 ID はフィードの並び順に採番する（取得完了の順序に左右されない）
    """
    report.count("feeds_total", len(feeds))
    if not feeds:
        raise CollectError("収集対象のフィードがありません")

    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as client:
        results = await asyncio.gather(
            *(_fetch(client, source, semaphore) for source in feeds), return_exceptions=True
        )

    ids = article_ids()
    stats: dict[str, int] = {}
    articles: list[Article] = []
    succeeded = 0
    for source, result in zip(feeds, results, strict=True):
        if isinstance(result, BaseException):
            if not isinstance(result, httpx.HTTPError):
                raise result
            report.warn(
                STAGE, f"フィード '{source.name}' をスキップします: {_describe_fetch_error(result)}"
            )
            continue
        try:
            articles.extend(parse_feed(result, source, window, ids, stats))
        except FeedParseError as exc:
            report.warn(
                STAGE, f"フィード '{source.name}' をスキップします: 解析できません（{exc}）"
            )
            continue
        succeeded += 1

    report.count("feeds_ok", succeeded)
    report.count("feeds_failed", len(feeds) - succeeded)
    report.count("articles_collected", len(articles))
    for key, value in stats.items():
        report.count(key, value)
    logger.info("収集: フィード %d/%d 件成功、記事 %d 件", succeeded, len(feeds), len(articles))

    if succeeded == 0:
        raise CollectError(f"すべてのフィード（{len(feeds)} 件）の取得に失敗しました")
    return articles
