"""notifier のメッセージ組み立て（Webhook ペイロードの生成と分割）のテスト（タスク 8.1）。"""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from briefbot.models import DigestItem
from briefbot.notifier import (
    EMBED_TITLE_LIMIT,
    MAX_EMBEDS_PER_MESSAGE,
    MAX_TOTAL_CHARS_PER_MESSAGE,
    build_embed,
    build_messages,
    embed_size,
    importance_stars,
)

JST = timezone(timedelta(hours=9))
RUN_AT = datetime(2026, 12, 13, 6, 0, tzinfo=JST)
PUBLISHED = datetime(2026, 12, 12, 20, 30, tzinfo=UTC)


def _item(
    n: int = 1,
    *,
    title: str | None = None,
    summary: str | None = None,
    importance: int = 4,
    related_count: int = 1,
    source_name: str = "ITmedia NEWS",
) -> DigestItem:
    return DigestItem.model_validate(
        {
            "genre": "it-security",
            "title": title if title is not None else f"見出し {n}",
            "summary": summary if summary is not None else f"要約 {n}",
            "importance": importance,
            "url": f"https://news.example.com/articles/{n}?utm_source=rss",
            "source_name": source_name,
            "published_at": PUBLISHED,
            "related_count": related_count,
            "member_urls": [f"https://news.example.com/articles/{n}"],
        }
    )


def _all_embeds(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [embed for message in messages for embed in message["embeds"]]


class TestImportanceStars:
    @pytest.mark.parametrize(
        ("importance", "expected"),
        [(1, "★☆☆☆☆"), (3, "★★★☆☆"), (5, "★★★★★")],
    )
    def test_stars(self, importance: int, expected: str) -> None:
        assert importance_stars(importance) == expected


class TestBuildEmbed:
    def test_contains_title_url_summary_source_importance_timestamp(self) -> None:
        embed = build_embed(_item(1, importance=5))

        assert embed["title"] == "見出し 1"
        assert embed["url"] == "https://news.example.com/articles/1?utm_source=rss"
        assert embed["description"] == "要約 1"
        assert embed["footer"] == {"text": "ITmedia NEWS"}
        assert embed["fields"] == [{"name": "重要度", "value": "★★★★★", "inline": True}]
        assert embed["timestamp"] == "2026-12-12T20:30:00+00:00"
        assert isinstance(embed["color"], int)

    def test_color_depends_on_importance(self) -> None:
        colors = {build_embed(_item(importance=i))["color"] for i in range(1, 6)}

        assert len(colors) >= 3

    def test_related_count_is_shown_in_footer(self) -> None:
        embed = build_embed(_item(related_count=3))

        assert embed["footer"] == {"text": "ITmedia NEWS（関連記事 3 件）"}

    def test_long_title_is_truncated_to_limit(self) -> None:
        embed = build_embed(_item(title="あ" * 300))

        assert len(embed["title"]) == EMBED_TITLE_LIMIT
        assert embed["title"].endswith("…")


class TestBuildMessages:
    def test_empty_items_give_heading_only_message(self) -> None:
        assert build_messages([], RUN_AT) == [
            {
                "content": "📰 2026-12-13 06:00 のニュース（0 件）",
                "embeds": [],
                "allowed_mentions": {"parse": []},
            }
        ]

    def test_incomplete_adds_note_to_heading(self) -> None:
        note = " ⚠️ Gemini の障害で一部の記事を処理できませんでした"

        empty = build_messages([], RUN_AT, incomplete=True)
        some = build_messages([_item(n) for n in range(1, 12)], RUN_AT, incomplete=True)

        assert empty[0]["content"] == "📰 2026-12-13 06:00 のニュース（0 件）" + note
        assert some[0]["content"] == "📰 2026-12-13 06:00 のニュース（11 件）" + note
        assert "content" not in some[1]  # 見出しは最初のメッセージだけ

    def test_single_message_with_heading(self) -> None:
        messages = build_messages([_item(1), _item(2)], RUN_AT)

        assert len(messages) == 1
        assert messages[0]["content"] == "📰 2026-12-13 06:00 のニュース（2 件）"
        assert [e["title"] for e in messages[0]["embeds"]] == ["見出し 1", "見出し 2"]

    def test_heading_uses_run_at_timezone(self) -> None:
        run_at = datetime(2026, 12, 13, 9, 0, tzinfo=UTC).astimezone(JST)

        messages = build_messages([_item(1)], run_at)

        assert messages[0]["content"] == "📰 2026-12-13 18:00 のニュース（1 件）"

    def test_splits_every_ten_embeds(self) -> None:
        items = [_item(n) for n in range(1, 24)]

        messages = build_messages(items, RUN_AT)

        assert [len(m["embeds"]) for m in messages] == [10, 10, 3]
        assert [e["title"] for e in _all_embeds(messages)] == [f"見出し {n}" for n in range(1, 24)]

    def test_heading_only_on_first_message(self) -> None:
        messages = build_messages([_item(n) for n in range(1, 12)], RUN_AT)

        assert messages[0]["content"] == "📰 2026-12-13 06:00 のニュース（11 件）"
        assert "content" not in messages[1]

    def test_splits_when_total_characters_exceed_limit(self) -> None:
        # 1 件あたり約 1,800 文字 → 1 メッセージに 3 件まで（6,000 文字以内）
        items = [_item(n, summary="字" * 1800) for n in range(1, 8)]

        messages = build_messages(items, RUN_AT)

        assert [len(m["embeds"]) for m in messages] == [3, 3, 1]
        for message in messages:
            assert sum(embed_size(e) for e in message["embeds"]) <= MAX_TOTAL_CHARS_PER_MESSAGE
            assert len(message["embeds"]) <= MAX_EMBEDS_PER_MESSAGE

    def test_every_message_respects_limits_with_long_fields(self) -> None:
        items = [
            _item(n, title="T" * 400, summary="S" * 5000, source_name="F" * 3000)
            for n in range(1, 6)
        ]

        messages = build_messages(items, RUN_AT)

        assert len(_all_embeds(messages)) == 5
        for message in messages:
            assert sum(embed_size(e) for e in message["embeds"]) <= MAX_TOTAL_CHARS_PER_MESSAGE
            for embed in message["embeds"]:
                assert len(embed["title"]) <= EMBED_TITLE_LIMIT

    def test_disables_mentions(self) -> None:
        messages = build_messages([_item(1, summary="@everyone 緊急")], RUN_AT)

        assert messages[0]["allowed_mentions"] == {"parse": []}
