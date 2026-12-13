"""report.py のテスト。"""

import io
import logging
from collections.abc import Iterator

import pytest

from briefbot.report import (
    MASK,
    RunReport,
    SecretMaskingFilter,
    collect_secrets,
    install_secret_masking,
)

WEBHOOK = "https://discord.com/api/webhooks/123456789/abcDEF-secret_token"
API_KEY = "AIzaSyTEST-api-key-0123456789"


class TestRunReportExitCode:
    def test_zero_when_no_issue(self) -> None:
        assert RunReport().exit_code == 0

    def test_zero_when_only_warnings(self) -> None:
        report = RunReport()
        report.warn("collect", "feed skipped")

        assert report.exit_code == 0

    def test_one_when_error_recorded(self) -> None:
        report = RunReport()
        report.warn("collect", "feed skipped")
        report.error("score", "batch failed")

        assert report.exit_code == 1

    def test_two_when_config_error_recorded(self) -> None:
        report = RunReport()
        report.error("score", "batch failed")
        report.config_error("feeds.yaml: feeds.0.url: invalid URL")

        assert report.exit_code == 2


class TestRunReportRecording:
    def test_records_warnings_and_errors_with_stage(self) -> None:
        report = RunReport()
        report.warn("collect", "w1")
        report.error("notify", "e1")

        assert [(i.stage, i.message) for i in report.warnings] == [("collect", "w1")]
        assert [(i.stage, i.message) for i in report.errors] == [("notify", "e1")]

    def test_config_error_counts_as_error(self) -> None:
        report = RunReport()
        report.config_error("bad config")

        assert [(i.stage, i.message) for i in report.errors] == [("config", "bad config")]

    def test_warn_and_error_are_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        report = RunReport()
        with caplog.at_level(logging.WARNING):
            report.warn("collect", "feed skipped")
            report.error("score", "batch failed")

        levels = [(r.levelno, r.getMessage()) for r in caplog.records]
        assert (logging.WARNING, "[collect] feed skipped") in levels
        assert (logging.ERROR, "[score] batch failed") in levels

    def test_count_accumulates_values(self) -> None:
        report = RunReport()
        report.count("collected", 3)
        report.count("collected", 2)

        assert report.counts["collected"] == 5

    def test_count_per_genre(self) -> None:
        report = RunReport()
        report.count("notified", 2, genre="economy")
        report.count("notified", 1, genre="economy")
        report.count("notified", 4, genre="society")

        assert report.genre_counts["notified"] == {"economy": 3, "society": 4}
        assert "notified" not in report.counts


class TestRunReportSummary:
    def test_summary_contains_counts_and_issue_totals(self) -> None:
        report = RunReport()
        report.count("feeds_ok", 10)
        report.count("feeds_failed", 1)
        report.count("collected", 120)
        report.count("deduplicated", 100)
        report.count("scored", 30)
        report.count("notified", 5, genre="it-security")
        report.count("notified", 0, genre="economy")
        report.warn("collect", "w")
        report.error("score", "e")

        summary = report.summary()

        for expected in (
            "feeds_ok=10",
            "feeds_failed=1",
            "collected=120",
            "deduplicated=100",
            "scored=30",
            "notified[it-security]=5",
            "notified[economy]=0",
            "warnings=1",
            "errors=1",
            "exit_code=1",
        ):
            assert expected in summary


class TestSecretMaskingFilter:
    @pytest.fixture
    def logger_and_stream(self) -> Iterator[tuple[logging.Logger, io.StringIO]]:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler.addFilter(SecretMaskingFilter([API_KEY, WEBHOOK]))
        logger = logging.getLogger("briefbot.test.masking")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        logger.addHandler(handler)
        yield logger, stream
        logger.removeHandler(handler)

    def test_masks_secrets_in_message(
        self, logger_and_stream: tuple[logging.Logger, io.StringIO]
    ) -> None:
        logger, stream = logger_and_stream
        logger.info("key=%s url=%s", API_KEY, WEBHOOK)

        output = stream.getvalue()
        assert API_KEY not in output
        assert WEBHOOK not in output
        assert output.strip() == f"key={MASK} url={MASK}"

    def test_masks_unknown_discord_webhook_urls(
        self, logger_and_stream: tuple[logging.Logger, io.StringIO]
    ) -> None:
        logger, stream = logger_and_stream
        other = "https://discordapp.com/api/webhooks/987/other-token"
        logger.warning("post failed: %s", other)

        output = stream.getvalue()
        assert "other-token" not in output
        assert MASK in output

    def test_masks_secrets_in_exception_text(
        self, logger_and_stream: tuple[logging.Logger, io.StringIO]
    ) -> None:
        logger, stream = logger_and_stream
        try:
            raise RuntimeError(f"request to {WEBHOOK} failed")
        except RuntimeError:
            logger.exception("notify failed")

        output = stream.getvalue()
        assert WEBHOOK not in output
        assert "RuntimeError" in output

    def test_ignores_empty_secrets(self) -> None:
        masking = SecretMaskingFilter(["", API_KEY])

        assert masking.mask("plain text") == "plain text"


class TestCollectSecrets:
    def test_collects_api_key_and_webhook_values(self) -> None:
        env = {
            "GEMINI_API_KEY": API_KEY,
            "DISCORD_WEBHOOK_IT_SECURITY": WEBHOOK,
            "DISCORD_WEBHOOK_ECONOMY": "",
            "HOME": "/home/user",
        }

        assert sorted(collect_secrets(env)) == sorted([API_KEY, WEBHOOK])


class TestInstallSecretMasking:
    def test_adds_filter_to_root_handlers(self) -> None:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(message)s"))
        root = logging.getLogger()
        root.addHandler(handler)
        child = logging.getLogger("briefbot.test.install")
        child.setLevel(logging.INFO)
        try:
            install_secret_masking([API_KEY])
            child.info("using %s", API_KEY)
        finally:
            root.removeHandler(handler)

        assert API_KEY not in stream.getvalue()
        assert MASK in stream.getvalue()
