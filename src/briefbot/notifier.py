"""Discord への通知（Webhook ペイロードの組み立て・投稿）とドライラン出力。"""

from datetime import datetime
from typing import Any, Final

from briefbot.config import GenreConfig
from briefbot.models import DigestItem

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


def build_messages(items: list[DigestItem], run_at: datetime) -> list[dict[str, Any]]:
    """通知項目を Webhook のペイロード（メッセージ）の列にする。

    - 1 メッセージあたり Embed 10 件・合計 6000 文字以内に分割する（R8.4）
    - 見出し（`content`）は最初のメッセージにだけ付ける。日時は `run_at` のタイムゾーンで表示する
    - 本文中の `@everyone` などでメンションが飛ばないよう、メンションを無効にする
    - 項目が 0 件なら空リスト（投稿しない。R8.8）
    """
    if not items:
        return []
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
            message["content"] = HEADING_TEMPLATE.format(run_at=run_at, count=len(items))
        messages.append(message)
    return messages
