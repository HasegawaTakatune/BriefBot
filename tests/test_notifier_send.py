"""DiscordWebhookNotifier / DryRunNotifier のテスト（タスク 8.2）。"""

import io
import json
from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest
import respx

from briefbot.config import GenreConfig
from briefbot.models import DigestItem
from briefbot.notifier import DiscordWebhookNotifier, DryRunNotifier
from briefbot.report import RunReport

JST = timezone(timedelta(hours=9))
RUN_AT = datetime(2026, 12, 13, 6, 0, tzinfo=JST)
WEBHOOK_URL = "https://discord.com/api/webhooks/123/secret-token"
WEBHOOK_ENV = "DISCORD_WEBHOOK_IT_SECURITY"

GENRE = GenreConfig(
    id="it-security",
    name="IT・ITエンジニア・脆弱性",
    description="IT 業界・セキュリティ",
    webhook_env=WEBHOOK_ENV,
)


def _item(n: int = 1) -> DigestItem:
    return DigestItem.model_validate(
        {
            "genre": "it-security",
            "title": f"見出し {n}",
            "summary": f"要約 {n}",
            "importance": 4,
            "url": f"https://news.example.com/articles/{n}",
            "source_name": "ITmedia NEWS",
            "published_at": datetime(2026, 12, 12, 20, 30, tzinfo=UTC),
            "related_count": 1,
            "member_urls": [f"https://news.example.com/articles/{n}"],
        }
    )


class SleepRecorder:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def _notifier(
    report: RunReport, sleep: SleepRecorder, env: dict[str, str] | None = None
) -> DiscordWebhookNotifier:
    return DiscordWebhookNotifier(
        report,
        env={WEBHOOK_ENV: WEBHOOK_URL} if env is None else env,
        max_retries=3,
        initial_wait=1.0,
        max_wait=30.0,
        sleep=sleep,
    )


class TestDiscordWebhookNotifier:
    @respx.mock
    async def test_posts_messages_and_returns_true(self) -> None:
        route = respx.post(WEBHOOK_URL).respond(200, json={"id": "1"})
        report = RunReport()

        ok = await _notifier(report, SleepRecorder()).send(GENRE, [_item(1), _item(2)], RUN_AT)

        assert ok is True
        assert route.call_count == 1
        request = route.calls.last.request
        assert request.url.params["wait"] == "true"
        body = json.loads(request.content)
        assert body["content"] == "📰 2026-12-13 06:00 のニュース（2 件）"
        assert [e["title"] for e in body["embeds"]] == ["見出し 1", "見出し 2"]
        assert report.errors == []
        assert report.warnings == []

    @respx.mock
    async def test_posts_each_split_message_in_order(self) -> None:
        route = respx.post(WEBHOOK_URL).respond(204)
        report = RunReport()

        ok = await _notifier(report, SleepRecorder()).send(
            GENRE, [_item(n) for n in range(1, 13)], RUN_AT
        )

        assert ok is True
        assert route.call_count == 2
        counts = [len(json.loads(c.request.content)["embeds"]) for c in route.calls]
        assert counts == [10, 2]

    @respx.mock
    async def test_no_items_posts_heading_only(self) -> None:
        route = respx.post(WEBHOOK_URL).respond(204)
        report = RunReport()

        ok = await _notifier(report, SleepRecorder()).send(GENRE, [], RUN_AT)

        assert ok is True
        assert route.call_count == 1
        body = json.loads(route.calls[0].request.content)
        assert body["content"] == "📰 2026-12-13 06:00 のニュース（0 件）"
        assert body["embeds"] == []
        assert report.warnings == []

    @respx.mock
    async def test_incomplete_heading_has_note(self) -> None:
        route = respx.post(WEBHOOK_URL).respond(204)

        ok = await _notifier(RunReport(), SleepRecorder()).send(GENRE, [], RUN_AT, incomplete=True)

        assert ok is True
        body = json.loads(route.calls[0].request.content)
        assert body["content"] == (
            "📰 2026-12-13 06:00 のニュース（0 件）"
            " ⚠️ Gemini の障害で一部の記事を処理できませんでした"
        )

    @respx.mock
    async def test_missing_webhook_url_skips_with_warning(self) -> None:
        route = respx.post(WEBHOOK_URL).respond(204)
        report = RunReport()

        ok = await _notifier(report, SleepRecorder(), env={WEBHOOK_ENV: "  "}).send(
            GENRE, [_item()], RUN_AT
        )

        assert ok is False
        assert route.call_count == 0
        assert len(report.warnings) == 1
        assert WEBHOOK_ENV in report.warnings[0].message
        assert report.errors == []

    @respx.mock
    async def test_429_waits_retry_after_then_resends(self) -> None:
        route = respx.post(WEBHOOK_URL).mock(
            side_effect=[
                httpx.Response(429, json={"retry_after": 2.5, "global": False}),
                httpx.Response(204),
            ]
        )
        sleep = SleepRecorder()
        report = RunReport()

        ok = await _notifier(report, sleep).send(GENRE, [_item()], RUN_AT)

        assert ok is True
        assert route.call_count == 2
        assert sleep.calls == [2.5]
        assert report.errors == []

    @respx.mock
    async def test_429_uses_retry_after_header_when_body_has_none(self) -> None:
        respx.post(WEBHOOK_URL).mock(
            side_effect=[httpx.Response(429, headers={"Retry-After": "4"}), httpx.Response(204)]
        )
        sleep = SleepRecorder()

        ok = await _notifier(RunReport(), sleep).send(GENRE, [_item()], RUN_AT)

        assert ok is True
        assert sleep.calls == [4.0]

    @respx.mock
    async def test_429_wait_is_capped(self) -> None:
        respx.post(WEBHOOK_URL).mock(
            side_effect=[httpx.Response(429, json={"retry_after": 999}), httpx.Response(204)]
        )
        sleep = SleepRecorder()

        await _notifier(RunReport(), sleep).send(GENRE, [_item()], RUN_AT)

        assert sleep.calls == [30.0]

    @respx.mock
    async def test_5xx_retries_with_exponential_backoff(self) -> None:
        route = respx.post(WEBHOOK_URL).mock(
            side_effect=[httpx.Response(500), httpx.Response(502), httpx.Response(204)]
        )
        sleep = SleepRecorder()
        report = RunReport()

        ok = await _notifier(report, sleep).send(GENRE, [_item()], RUN_AT)

        assert ok is True
        assert route.call_count == 3
        assert sleep.calls == [1.0, 2.0]
        assert report.errors == []

    @respx.mock
    async def test_timeout_is_retried(self) -> None:
        route = respx.post(WEBHOOK_URL).mock(
            side_effect=[httpx.ReadTimeout("timeout"), httpx.Response(204)]
        )

        ok = await _notifier(RunReport(), SleepRecorder()).send(GENRE, [_item()], RUN_AT)

        assert ok is True
        assert route.call_count == 2

    @respx.mock
    async def test_gives_up_after_max_retries_and_records_error(self) -> None:
        route = respx.post(WEBHOOK_URL).respond(503)
        sleep = SleepRecorder()
        report = RunReport()

        ok = await _notifier(report, sleep).send(GENRE, [_item()], RUN_AT)

        assert ok is False
        assert route.call_count == 4  # 初回 + 再試行 3 回
        assert sleep.calls == [1.0, 2.0, 4.0]
        assert len(report.errors) == 1
        assert "it-security" in report.errors[0].message
        assert "503" in report.errors[0].message

    @respx.mock
    async def test_client_error_is_not_retried(self) -> None:
        route = respx.post(WEBHOOK_URL).respond(404, json={"message": "Unknown Webhook"})
        report = RunReport()

        ok = await _notifier(report, SleepRecorder()).send(GENRE, [_item()], RUN_AT)

        assert ok is False
        assert route.call_count == 1
        assert len(report.errors) == 1

    @respx.mock
    async def test_stops_after_failed_message(self) -> None:
        route = respx.post(WEBHOOK_URL).mock(side_effect=[httpx.Response(400), httpx.Response(204)])
        report = RunReport()

        ok = await _notifier(report, SleepRecorder()).send(
            GENRE, [_item(n) for n in range(1, 13)], RUN_AT
        )

        assert ok is False
        assert route.call_count == 1

    @respx.mock
    async def test_error_message_does_not_contain_webhook_url(self) -> None:
        respx.post(WEBHOOK_URL).mock(side_effect=httpx.ConnectError(f"failed: {WEBHOOK_URL}"))
        report = RunReport()

        ok = await _notifier(report, SleepRecorder()).send(GENRE, [_item()], RUN_AT)

        assert ok is False
        assert len(report.errors) == 1
        assert "secret-token" not in report.errors[0].message


class TestDryRunNotifier:
    async def test_prints_messages_and_returns_true(self) -> None:
        out = io.StringIO()

        ok = await DryRunNotifier(out).send(GENRE, [_item(1), _item(2)], RUN_AT)

        text = out.getvalue()
        assert ok is True
        assert "[ドライラン]" in text
        assert "IT・ITエンジニア・脆弱性" in text
        assert "📰 2026-12-13 06:00 のニュース（2 件）" in text
        assert "見出し 1" in text
        assert "要約 2" in text
        assert "https://news.example.com/articles/1" in text
        assert "ITmedia NEWS" in text
        assert "★★★★☆" in text

    async def test_no_items_prints_heading_only(self) -> None:
        out = io.StringIO()

        ok = await DryRunNotifier(out).send(GENRE, [], RUN_AT)

        assert ok is True
        assert "📰 2026-12-13 06:00 のニュース（0 件）" in out.getvalue()
        assert "⚠️" not in out.getvalue()

    async def test_incomplete_heading_has_note(self) -> None:
        out = io.StringIO()

        await DryRunNotifier(out).send(GENRE, [_item(1)], RUN_AT, incomplete=True)

        assert "（1 件） ⚠️ Gemini の障害で一部の記事を処理できませんでした" in out.getvalue()

    async def test_does_not_need_webhook_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(WEBHOOK_ENV, raising=False)
        out = io.StringIO()

        assert await DryRunNotifier(out).send(GENRE, [_item()], RUN_AT) is True
