"""Discord への通知（Webhook ペイロードの組み立て・投稿）とドライラン出力。"""

import asyncio
import logging
import os
import sys
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Final, Protocol, TextIO

import httpx

from briefbot.collector import USER_AGENT
from briefbot.config import GenreConfig
from briefbot.models import DigestItem
from briefbot.report import RunReport

logger = logging.getLogger(__name__)

STAGE: Final = "notify"

Genre = GenreConfig
"""通知ジャンルの定義（genres.yaml の 1 項目）。"""

# Discord の制限（https://discord.com/developers/docs/resources/message#embed-object-embed-limits）
MAX_EMBEDS_PER_MESSAGE: Final = 10
MAX_TOTAL_CHARS_PER_MESSAGE: Final = 6000
"""1 メッセージの全 Embed の title / description / footer / fields の合計文字数の上限。"""
EMBED_TITLE_LIMIT: Final = 256
EMBED_DESCRIPTION_LIMIT: Final = 4096
EMBED_FOOTER_LIMIT: Final = 256
"""Discord の上限（2048）より小さくし、1 件の Embed が必ず 6000 文字に収まるようにする。"""

ELLIPSIS: Final = "…"
IMPORTANCE_FIELD_NAME: Final = "重要度"
HEADING_TEMPLATE: Final = "📰 {run_at:%Y-%m-%d %H:%M} のニュース（{count} 件）"
INCOMPLETE_NOTE: Final = " ⚠️ システムエラーのため一部の記事を取得できませんでした"
"""Gemini 分析の失敗で記事を処理できなかったジャンルの見出しに付ける注記（R8.9）。

Discord に投稿する文面から内部構成（利用している外部サービス名など）を推測されないよう、
原因はぼかして書く。詳細は実行ログに残す。
"""


def build_heading(run_at: datetime, count: int, *, incomplete: bool = False) -> str:
    """見出し。処理できなかった記事があれば注記を付け、通知対象がない 0 件と区別する。"""
    heading = HEADING_TEMPLATE.format(run_at=run_at, count=count)
    return heading + INCOMPLETE_NOTE if incomplete else heading


IMPORTANCE_COLORS: Final[dict[int, int]] = {
    5: 0xE74C3C,  # 赤
    4: 0xE67E22,  # 橙
    3: 0xF1C40F,  # 黄
    2: 0x3498DB,  # 青
    1: 0x95A5A6,  # 灰
}


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - len(ELLIPSIS)] + ELLIPSIS


def importance_stars(importance: int) -> str:
    """重要度（1〜5）を ★ で表す（例: 4 → ★★★★☆）。"""
    return "★" * importance + "☆" * (5 - importance)


def build_embed(item: DigestItem) -> dict[str, Any]:
    """通知項目 1 件を Discord の Embed にする（R8.3）。"""
    footer = item.source_name
    if item.related_count > 1:
        footer += f"（関連記事 {item.related_count} 件）"
    return {
        "title": _truncate(item.title, EMBED_TITLE_LIMIT),
        "url": item.url,
        "description": _truncate(item.summary, EMBED_DESCRIPTION_LIMIT),
        "footer": {"text": _truncate(footer, EMBED_FOOTER_LIMIT)},
        "fields": [
            {
                "name": IMPORTANCE_FIELD_NAME,
                "value": importance_stars(item.importance),
                "inline": True,
            }
        ],
        "timestamp": item.published_at.isoformat(),
        "color": IMPORTANCE_COLORS[item.importance],
    }


def embed_size(embed: dict[str, Any]) -> int:
    """Embed の文字数（Discord の合計 6000 文字制限の対象となる項目の合計）。"""
    size = len(embed.get("title", "")) + len(embed.get("description", ""))
    size += len(embed.get("footer", {}).get("text", ""))
    size += len(embed.get("author", {}).get("name", ""))
    for field in embed.get("fields", []):
        size += len(field.get("name", "")) + len(field.get("value", ""))
    return size


def build_messages(
    items: list[DigestItem], run_at: datetime, *, incomplete: bool = False
) -> list[dict[str, Any]]:
    """通知項目を Webhook のペイロード（メッセージ）の列にする。

    - 1 メッセージあたり Embed 10 件・合計 6000 文字以内に分割する（R8.4）
    - 見出し（`content`）は最初のメッセージにだけ付ける。日時は `run_at` のタイムゾーンで表示する
    - 本文中の `@everyone` などでメンションが飛ばないよう、メンションを無効にする
    - 項目が 0 件なら、見出し（0 件）だけのメッセージを 1 つ返す（停止と区別するため。R8.8）
    - `incomplete` なら見出しに注記を付ける（R8.9）
    """
    if not items:
        return [
            {
                "content": build_heading(run_at, 0, incomplete=incomplete),
                "embeds": [],
                "allowed_mentions": {"parse": []},
            }
        ]
    chunks: list[list[dict[str, Any]]] = [[]]
    chunk_size = 0
    for item in items:
        embed = build_embed(item)
        size = embed_size(embed)
        current = chunks[-1]
        if current and (
            len(current) >= MAX_EMBEDS_PER_MESSAGE
            or chunk_size + size > MAX_TOTAL_CHARS_PER_MESSAGE
        ):
            chunks.append([])
            chunk_size = 0
        chunks[-1].append(embed)
        chunk_size += size

    messages: list[dict[str, Any]] = []
    for index, embeds in enumerate(chunks):
        message: dict[str, Any] = {"embeds": embeds, "allowed_mentions": {"parse": []}}
        if index == 0:
            message["content"] = build_heading(run_at, len(items), incomplete=incomplete)
        messages.append(message)
    return messages


# --- 投稿 ----------------------------------------------------------------------------------


class Notifier(Protocol):
    """ジャンルの通知項目を投稿する。"""

    async def send(
        self, genre: Genre, items: list[DigestItem], run_at: datetime, *, incomplete: bool = False
    ) -> bool:
        """全メッセージの投稿に成功したら True（通知履歴への記録に使う。R4.7）。

        項目が 0 件でも見出し（0 件）だけを投稿する（R8.8）。
        `incomplete` なら見出しに注記を付ける（R8.9）。
        """
        ...


DEFAULT_TIMEOUT_SECONDS: Final = 15.0
DEFAULT_MAX_RETRIES: Final = 3
DEFAULT_INITIAL_WAIT: Final = 1.0
DEFAULT_MAX_WAIT: Final = 60.0


class _SendError(Exception):
    """メッセージの投稿に失敗した（メッセージに Webhook URL を含めない）。"""


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """429 応答の待機秒数（本文の `retry_after` → `Retry-After` ヘッダーの順）。"""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        value = body.get("retry_after")
        if isinstance(value, int | float) and value >= 0:
            return float(value)
    header = response.headers.get("Retry-After")
    if header is not None:
        try:
            return max(float(header), 0.0)
        except ValueError:
            return None
    return None


class DiscordWebhookNotifier:
    """Discord Webhook へ投稿する `Notifier`。

    - Webhook URL は環境変数 `genre.webhook_env` から読む。未設定ならスキップして警告（R8.2, R8.7）
    - HTTP 429 は `retry_after` 秒待って再送する（上限 `max_wait`。R8.5）
    - 5xx・タイムアウト・接続エラーは指数バックオフで最大 `max_retries` 回再試行する
    - 再試行後も失敗したら、そのジャンルの残りのメッセージは送らずにエラーを記録する（R8.6）
    - 項目が 0 件のジャンルには見出し（0 件）だけを投稿する（R8.8）
    """

    def __init__(
        self,
        report: RunReport,
        *,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        initial_wait: float = DEFAULT_INITIAL_WAIT,
        max_wait: float = DEFAULT_MAX_WAIT,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._report = report
        self._env: Mapping[str, str] = os.environ if env is None else env
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._initial_wait = initial_wait
        self._max_wait = max_wait
        self._sleep = sleep

    async def send(
        self, genre: Genre, items: list[DigestItem], run_at: datetime, *, incomplete: bool = False
    ) -> bool:
        messages = build_messages(items, run_at, incomplete=incomplete)
        url = (self._env.get(genre.webhook_env) or "").strip()
        if not url:
            self._report.warn(
                STAGE,
                f"ジャンル {genre.id} の Webhook URL（環境変数 {genre.webhook_env}）が"
                f"未設定のため、{len(items)} 件の投稿をスキップしました",
            )
            return False

        async with httpx.AsyncClient(
            timeout=self._timeout_seconds, headers={"User-Agent": USER_AGENT}
        ) as client:
            for index, message in enumerate(messages, start=1):
                try:
                    await self._post(client, url, message)
                except _SendError as exc:
                    self._report.error(
                        STAGE,
                        f"ジャンル {genre.id} への投稿に失敗しました"
                        f"（メッセージ {index}/{len(messages)}）: {exc}",
                    )
                    return False
        logger.info("[%s] %d 件を %d メッセージで投稿しました", genre.id, len(items), len(messages))
        return True

    async def _post(self, client: httpx.AsyncClient, url: str, message: dict[str, Any]) -> None:
        backoff = self._initial_wait
        for attempt in range(self._max_retries + 1):
            last_attempt = attempt == self._max_retries
            try:
                response = await client.post(url, params={"wait": "true"}, json=message)
            except httpx.TransportError as exc:  # タイムアウトを含む
                # 例外のメッセージには URL が含まれうるため、型名だけを使う
                reason = f"{type(exc).__name__}"
                wait = backoff
            else:
                status = response.status_code
                if status < 300:
                    return
                reason = f"HTTP {status}"
                if status == 429:
                    suggested = _retry_after_seconds(response)
                    wait = backoff if suggested is None else suggested
                elif status >= 500:
                    wait = backoff
                else:
                    raise _SendError(reason)
            if last_attempt:
                raise _SendError(f"{reason}（再試行 {self._max_retries} 回後）")
            wait = min(wait, self._max_wait)
            logger.warning(
                "Discord への投稿に失敗したため %.1f 秒後に再試行します（%d/%d 回目）: %s",
                wait,
                attempt + 1,
                self._max_retries,
                reason,
            )
            await self._sleep(wait)
            backoff = min(backoff * 2, self._max_wait)
        raise AssertionError("unreachable")  # pragma: no cover


class DryRunNotifier:
    """Discord に投稿せず、投稿予定の内容を標準出力に整形表示する `Notifier`（R1.4）。"""

    def __init__(self, out: TextIO | None = None) -> None:
        self._out = out

    async def send(
        self, genre: Genre, items: list[DigestItem], run_at: datetime, *, incomplete: bool = False
    ) -> bool:
        messages = build_messages(items, run_at, incomplete=incomplete)
        out = self._out if self._out is not None else sys.stdout
        lines = [f"===== [ドライラン] {genre.name}（{genre.id}）====="]
        for index, message in enumerate(messages, start=1):
            lines.append(f"--- メッセージ {index}/{len(messages)} ---")
            if "content" in message:
                lines.append(message["content"])
            for embed in message["embeds"]:
                lines.append("")
                lines.append(f"■ {embed['title']}")
                lines.append(f"  {embed['description']}")
                stars = embed["fields"][0]["value"]
                lines.append(
                    f"  {IMPORTANCE_FIELD_NAME}: {stars}  配信元: {embed['footer']['text']}"
                )
                lines.append(f"  公開日時: {embed['timestamp']}")
                lines.append(f"  {embed['url']}")
        lines.append("")
        print("\n".join(lines), file=out, flush=True)
        return True
