"""通知履歴（直近 24 時間）の読み込み・照合・記録・保存。

実行をまたいだ重複排除に使う。GitHub Actions ではキャッシュで実行間に受け渡す。
"""

import logging
import os
import tempfile
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from briefbot.models import DigestItem, GenreId
from briefbot.report import RunReport

logger = logging.getLogger(__name__)

STAGE: Final = "history"
HISTORY_VERSION: Final = 1


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HistoryEntry(_Model):
    """通知した記事 1 件（代表記事・グループ所属記事の正規化 URL ごと）。"""

    genre: GenreId
    normalized_url: str
    title: str
    """通知した見出し。"""
    summary: str
    """通知した要約。"""
    notified_at: AwareDatetime


class NotifiedDigest(_Model):
    """通知済みの出来事（第 2 段で同じ出来事かを照合するための見出しと要約）。"""

    title: str
    summary: str


class _HistoryFile(_Model):
    version: Literal[1]
    entries: list[HistoryEntry]


class NotificationHistory:
    """直近の通知履歴。"""

    def __init__(self, entries: Iterable[HistoryEntry] = ()) -> None:
        self._entries: list[HistoryEntry] = list(entries)
        self._urls: set[str] = {e.normalized_url for e in self._entries}

    @property
    def entries(self) -> list[HistoryEntry]:
        return list(self._entries)

    @classmethod
    def load(
        cls, path: Path, now: datetime, retention_hours: int, report: RunReport
    ) -> "NotificationHistory":
        """履歴ファイルを読み込み、通知から `retention_hours` 時間を過ぎた項目を捨てる（R4.3）。

        ファイルがなければ空の履歴（初回・キャッシュ消失）。読み込めない・形式が違う場合は警告して
        空の履歴とする（R4.6）。
        """
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            logger.info("通知履歴 %s がないため、履歴なしで処理します", path)
            report.count("history_entries", 0)
            return cls()
        except OSError as exc:
            report.warn(STAGE, f"通知履歴 {path} を読み込めないため、履歴なしで処理します: {exc}")
            return cls()
        try:
            data = _HistoryFile.model_validate_json(text)
        except ValidationError as exc:
            report.warn(
                STAGE,
                f"通知履歴 {path} の形式が不正なため、履歴なしで処理します"
                f"（{exc.error_count()} 件の問題: {exc.errors()[0]['msg']}）",
            )
            return cls()

        threshold = now - timedelta(hours=retention_hours)
        entries = [e for e in data.entries if e.notified_at > threshold]
        report.count("history_entries", len(entries))
        logger.info(
            "通知履歴: %d 件を読み込み（%d 時間を過ぎた %d 件を破棄）",
            len(entries),
            retention_hours,
            len(data.entries) - len(entries),
        )
        return cls(entries)

    def is_notified(self, normalized_url: str) -> bool:
        """正規化 URL が通知済みか（R4.4）。"""
        return normalized_url in self._urls

    def recent_digests(self, genre: GenreId) -> list[NotifiedDigest]:
        """ジャンルの通知済みの出来事（同じ通知の URL 違いは 1 件にまとめる、古い順）。"""
        seen: dict[tuple[str, str], NotifiedDigest] = {}
        for entry in sorted(self._entries, key=lambda e: e.notified_at):
            if entry.genre == genre:
                seen.setdefault(
                    (entry.title, entry.summary),
                    NotifiedDigest(title=entry.title, summary=entry.summary),
                )
        return list(seen.values())

    def record(
        self, items: Iterable[DigestItem], notified_at: datetime, report: RunReport | None = None
    ) -> None:
        """通知した項目の、代表記事とグループ所属記事の正規化 URL をすべて記録する（R4.7）。"""
        recorded = 0
        for item in items:
            for url in item.member_urls:
                if url in self._urls:
                    continue
                self._entries.append(
                    HistoryEntry(
                        genre=item.genre,
                        normalized_url=url,
                        title=item.title,
                        summary=item.summary,
                        notified_at=notified_at,
                    )
                )
                self._urls.add(url)
                recorded += 1
        if report is not None:
            report.count("history_recorded", recorded)

    def save(self, path: Path) -> None:
        """履歴を JSON で保存する。一時ファイルに書いてから置き換え、壊れたファイルを残さない。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        data = _HistoryFile(version=HISTORY_VERSION, entries=self._entries)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                tmp.write(data.model_dump_json(indent=1))
                tmp.write("\n")
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        logger.info("通知履歴を保存しました: %s（%d 件）", path, len(self._entries))
