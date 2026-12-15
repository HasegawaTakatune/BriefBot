"""実行レポート（集計・警告・エラー・終了コード）とログの秘密情報マスク。"""

import logging
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final

from briefbot.models import GenreId

logger = logging.getLogger(__name__)

EXIT_OK: Final = 0
EXIT_ERROR: Final = 1
EXIT_CONFIG_ERROR: Final = 2

MASK: Final = "***"

SECRET_ENV_NAMES: Final = ("GEMINI_API_KEY",)
SECRET_ENV_PREFIXES: Final = ("DISCORD_WEBHOOK_",)

_DISCORD_WEBHOOK_RE: Final = re.compile(
    r"https?://(?:[\w-]+\.)?discord(?:app)?\.com/api/webhooks/\S+", re.IGNORECASE
)


@dataclass(frozen=True)
class Issue:
    """警告またはエラーの 1 件。"""

    stage: str
    message: str


@dataclass
class RunReport:
    """1 回の実行の集計と、警告・エラーの記録。

    - 警告（warn）は終了コードに影響しない
    - エラー（error）が 1 件以上あれば終了コード 1
    - 設定エラー（config_error）があれば終了コード 2
    """

    warnings: list[Issue] = field(default_factory=list)
    errors: list[Issue] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    genre_counts: dict[str, dict[GenreId, int]] = field(default_factory=dict)
    has_config_error: bool = False
    incomplete_genres: set[GenreId] = field(default_factory=set)
    """Gemini 分析の失敗で、記事の一部または全部を処理できなかった可能性があるジャンル（R8.9）。"""

    def mark_incomplete(self, genre: GenreId) -> None:
        """処理できなかった記事があるジャンルを記録する（見出しに注記を付けるため。R8.9）。"""
        self.incomplete_genres.add(genre)

    def warn(self, stage: str, message: str) -> None:
        self.warnings.append(Issue(stage, message))
        logger.warning("[%s] %s", stage, message)

    def error(self, stage: str, message: str) -> None:
        self.errors.append(Issue(stage, message))
        logger.error("[%s] %s", stage, message)

    def config_error(self, message: str) -> None:
        """収集開始前に中止すべき設定エラー（設定ファイル不正・必須環境変数の欠落）を記録する。"""
        self.has_config_error = True
        self.error("config", message)

    def count(self, key: str, value: int, genre: GenreId | None = None) -> None:
        """集計値を加算する。`genre` を指定するとジャンル別に集計する。"""
        if genre is None:
            self.counts[key] = self.counts.get(key, 0) + value
            return
        per_genre = self.genre_counts.setdefault(key, {})
        per_genre[genre] = per_genre.get(genre, 0) + value

    @property
    def exit_code(self) -> int:
        if self.has_config_error:
            return EXIT_CONFIG_ERROR
        if self.errors:
            return EXIT_ERROR
        return EXIT_OK

    def summary(self) -> str:
        """実行サマリーを 1 行の文字列で返す。"""
        parts = [f"{key}={value}" for key, value in self.counts.items()]
        for key, per_genre in self.genre_counts.items():
            parts.extend(f"{key}[{genre}]={value}" for genre, value in per_genre.items())
        parts.append(f"warnings={len(self.warnings)}")
        parts.append(f"errors={len(self.errors)}")
        parts.append(f"exit_code={self.exit_code}")
        return "summary: " + " ".join(parts)

    def log_summary(self) -> None:
        logger.info("%s", self.summary())


class SecretMaskingFilter(logging.Filter):
    """ログレコード中の秘密情報（API キー・Webhook URL）を `***` に置き換える。

    既知の秘密値に加え、Discord Webhook URL の形をした文字列は常にマスクする。
    """

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        # 長いものから置換し、部分一致による取りこぼしを防ぐ
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def mask(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, MASK)
        return _DISCORD_WEBHOOK_RE.sub(MASK, text)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.mask(record.getMessage())
        record.args = None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self.mask(record.exc_text)
        if record.stack_info:
            record.stack_info = self.mask(record.stack_info)
        return True


def collect_secrets(env: Mapping[str, str] | None = None) -> list[str]:
    """環境変数から、ログに出してはいけない値（API キー・Webhook URL）を集める。"""
    source = os.environ if env is None else env
    return [
        value
        for name, value in source.items()
        if value and (name in SECRET_ENV_NAMES or name.startswith(SECRET_ENV_PREFIXES))
    ]


def install_secret_masking(secrets: Iterable[str] | None = None) -> SecretMaskingFilter:
    """ルートロガーの全ハンドラーにマスクフィルタを設定する。

    `secrets` を省略した場合は環境変数から収集する。ロギング設定（ハンドラー追加）の後に呼ぶこと。
    """
    masking = SecretMaskingFilter(collect_secrets() if secrets is None else secrets)
    for handler in logging.getLogger().handlers:
        handler.addFilter(masking)
    return masking
