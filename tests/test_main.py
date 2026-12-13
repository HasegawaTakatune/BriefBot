"""CLI エントリーポイント（`python -m briefbot`）のテスト（タスク 9.2）。"""

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from briefbot import __main__ as cli
from briefbot.pipeline import RunOptions
from briefbot.report import EXIT_CONFIG_ERROR, EXIT_ERROR, EXIT_OK, RunReport, SecretMaskingFilter


class FakeRun:
    def __init__(self, report: RunReport | None = None, exc: BaseException | None = None) -> None:
        self.report = report or RunReport()
        self.exc = exc
        self.options: list[RunOptions] = []

    def __call__(self, options: RunOptions, **_: Any) -> RunReport:
        self.options.append(options)
        if self.exc is not None:
            raise self.exc
        return self.report


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch) -> FakeRun:
    fake = FakeRun()
    monkeypatch.setattr(cli, "run", fake)
    monkeypatch.setattr(cli, "configure_logging", lambda level: None)
    return fake


class TestParseArgs:
    def test_defaults(self) -> None:
        args = cli.parse_args([])

        assert args.dry_run is False
        assert args.config_dir == Path("config")
        assert args.window_hours is None
        assert args.log_level == "INFO"

    def test_all_options(self) -> None:
        args = cli.parse_args(
            [
                "--dry-run",
                "--config-dir",
                "my/config",
                "--window-hours",
                "6",
                "--log-level",
                "DEBUG",
            ]
        )

        assert args.dry_run is True
        assert args.config_dir == Path("my/config")
        assert args.window_hours == 6
        assert args.log_level == "DEBUG"

    def test_log_level_is_case_insensitive(self) -> None:
        assert cli.parse_args(["--log-level", "warning"]).log_level == "WARNING"

    @pytest.mark.parametrize("value", ["0", "-1", "abc"])
    def test_rejects_invalid_window_hours(self, value: str) -> None:
        with pytest.raises(SystemExit) as exc_info:
            cli.parse_args(["--window-hours", value])

        assert exc_info.value.code == 2

    def test_rejects_unknown_log_level(self) -> None:
        with pytest.raises(SystemExit):
            cli.parse_args(["--log-level", "LOUD"])


class TestMain:
    def test_passes_options_to_pipeline(self, fake_run: FakeRun) -> None:
        code = cli.main(["--dry-run", "--config-dir", "conf", "--window-hours", "3"])

        assert code == EXIT_OK
        assert fake_run.options == [
            RunOptions(config_dir=Path("conf"), dry_run=True, window_hours=3)
        ]

    def test_returns_report_exit_code(self, fake_run: FakeRun) -> None:
        fake_run.report.error("score", "boom")

        assert cli.main([]) == EXIT_ERROR

    def test_returns_config_error_exit_code(self, fake_run: FakeRun) -> None:
        fake_run.report.config_error("bad")

        assert cli.main([]) == EXIT_CONFIG_ERROR

    def test_unexpected_exception_exits_1(
        self, fake_run: FakeRun, caplog: pytest.LogCaptureFixture
    ) -> None:
        fake_run.exc = RuntimeError("unexpected")

        with caplog.at_level(logging.ERROR):
            assert cli.main([]) == EXIT_ERROR

        assert "unexpected" in caplog.text

    def test_loads_dotenv_from_current_directory(
        self, fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 元の状態（未設定）をテスト後に復元させるため、一度 setenv してから消す
        monkeypatch.setenv("BRIEFBOT_TEST_DOTENV", "x")
        monkeypatch.delenv("BRIEFBOT_TEST_DOTENV")
        monkeypatch.setenv("BRIEFBOT_TEST_KEEP", "from-env")
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".env").write_text(
            "BRIEFBOT_TEST_DOTENV=from-dotenv\nBRIEFBOT_TEST_KEEP=from-dotenv\n", encoding="utf-8"
        )

        cli.main([])

        assert os.environ["BRIEFBOT_TEST_DOTENV"] == "from-dotenv"
        # 既に設定されている環境変数（GitHub Secrets など）は上書きしない
        assert os.environ["BRIEFBOT_TEST_KEEP"] == "from-env"


def test_configure_logging_installs_secret_masking(monkeypatch: pytest.MonkeyPatch) -> None:
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-key")
    try:
        cli.configure_logging("DEBUG")

        assert root.level == logging.DEBUG
        handler = root.handlers[-1]
        masking = [f for f in handler.filters if isinstance(f, SecretMaskingFilter)]
        assert masking
        assert masking[0].mask("key=super-secret-key") == "key=***"
    finally:
        for handler in root.handlers[:]:
            if handler not in saved_handlers:
                root.removeHandler(handler)
        root.setLevel(saved_level)


def test_module_help_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "briefbot", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--dry-run" in result.stdout
