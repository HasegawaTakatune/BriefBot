"""CLI エントリーポイント（`python -m briefbot`）。

python -m briefbot [--dry-run] [--config-dir config] [--window-hours N] [--log-level INFO]
"""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from dotenv import find_dotenv, load_dotenv

from briefbot.pipeline import RunOptions, run
from briefbot.report import EXIT_ERROR, install_secret_masking

logger = logging.getLogger("briefbot")

LOG_LEVELS: Final = ("DEBUG", "INFO", "WARNING", "ERROR")
LOG_FORMAT: Final = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"整数を指定してください: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"1 以上の整数を指定してください: {value}")
    return number


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m briefbot",
        description="RSS でニュースを収集し、Gemini で要約して Discord へ通知する",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discord に投稿せず、投稿予定の内容を標準出力に表示する（通知履歴も更新しない）",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=Path("config"),
        help="設定ファイルのディレクトリ（既定: config）",
    )
    parser.add_argument(
        "--window-hours",
        type=_positive_int,
        default=None,
        help="収集ウィンドウ（直近 N 時間）。省略時は settings.yaml の window_hours",
    )
    parser.add_argument(
        "--log-level",
        type=str.upper,
        choices=LOG_LEVELS,
        default="INFO",
        help="ログレベル（既定: INFO）",
    )
    return parser.parse_args(argv)


def configure_logging(level: str) -> None:
    """ログを標準エラー出力に出す（標準出力はドライランの出力に使う）。秘密情報はマスクする。"""
    logging.basicConfig(level=level, format=LOG_FORMAT, stream=sys.stderr, force=True)
    # SDK・HTTP クライアントの詳細ログ（リクエスト URL を含む）は抑える
    for name in ("httpx", "httpcore", "google_genai"):
        logging.getLogger(name).setLevel(max(logging.WARNING, logging.getLevelName(level)))
    install_secret_masking()


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    # ローカル用。既に設定されている環境変数（GitHub Secrets など）は上書きしない
    load_dotenv(find_dotenv(usecwd=True), override=False)
    configure_logging(args.log_level)
    options = RunOptions(
        config_dir=args.config_dir, dry_run=args.dry_run, window_hours=args.window_hours
    )
    try:
        report = run(options)
    except Exception:
        logger.exception("予期しないエラーで終了しました")
        return EXIT_ERROR
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
