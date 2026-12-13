"""history.py（通知履歴・直近 24 時間の重複排除）のテスト（タスク 4.2）。"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from briefbot.history import HistoryEntry, NotificationHistory, NotifiedDigest
from briefbot.models import DigestItem
from briefbot.report import RunReport

NOW = datetime(2026, 12, 13, 21, 0, tzinfo=UTC)  # JST 12/14 06:00


def _entry(
    url: str,
    *,
    hours_ago: float,
    genre: str = "it-security",
    title: str = "見出し",
    summary: str = "要約",
) -> dict[str, Any]:
    return {
        "genre": genre,
        "normalized_url": url,
        "title": title,
        "summary": summary,
        "notified_at": (NOW - timedelta(hours=hours_ago)).isoformat(),
    }


def _write(path: Path, entries: list[dict[str, Any]], version: int = 1) -> None:
    path.write_text(json.dumps({"version": version, "entries": entries}), encoding="utf-8")


def _digest(
    title: str, urls: list[str], genre: str = "it-security", summary: str = "要約"
) -> DigestItem:
    return DigestItem.model_validate(
        {
            "genre": genre,
            "title": title,
            "summary": summary,
            "importance": 4,
            "url": urls[0] + "?utm_source=rss",
            "source_name": "ニュース",
            "published_at": NOW - timedelta(hours=1),
            "related_count": len(urls),
            "member_urls": urls,
        }
    )


class TestLoad:
    def test_missing_file_gives_empty_history_without_warning(self, tmp_path: Path) -> None:
        report = RunReport()

        history = NotificationHistory.load(tmp_path / "none.json", NOW, 24, report)

        assert history.entries == []
        assert report.warnings == []

    def test_drops_entries_older_than_retention(self, tmp_path: Path) -> None:
        path = tmp_path / "history.json"
        _write(
            path,
            [
                _entry("https://a.example/1", hours_ago=1),
                _entry("https://a.example/2", hours_ago=23.9),
                _entry("https://a.example/3", hours_ago=24),
                _entry("https://a.example/4", hours_ago=30),
            ],
        )

        history = NotificationHistory.load(path, NOW, 24, RunReport())

        assert [e.normalized_url for e in history.entries] == [
            "https://a.example/1",
            "https://a.example/2",
        ]

    def test_respects_retention_hours(self, tmp_path: Path) -> None:
        path = tmp_path / "history.json"
        _write(path, [_entry("https://a.example/1", hours_ago=30)])

        history = NotificationHistory.load(path, NOW, 36, RunReport())

        assert len(history.entries) == 1

    @pytest.mark.parametrize(
        "content",
        [
            "{not json",
            "[]",
            '{"version": 99, "entries": []}',
            '{"version": 1, "entries": [{"genre": "sports"}]}',
            "",
        ],
    )
    def test_broken_file_gives_empty_history_with_warning(
        self, tmp_path: Path, content: str
    ) -> None:
        path = tmp_path / "history.json"
        path.write_text(content, encoding="utf-8")
        report = RunReport()

        history = NotificationHistory.load(path, NOW, 24, report)

        assert history.entries == []
        assert len(report.warnings) == 1
        assert report.warnings[0].stage == "history"
        assert report.errors == []

    def test_counts_loaded_entries(self, tmp_path: Path) -> None:
        path = tmp_path / "history.json"
        _write(path, [_entry("https://a.example/1", hours_ago=1)])
        report = RunReport()

        NotificationHistory.load(path, NOW, 24, report)

        assert report.counts["history_entries"] == 1


class TestLookup:
    def test_is_notified(self) -> None:
        history = NotificationHistory(
            [HistoryEntry.model_validate(_entry("https://a.example/1", hours_ago=1))]
        )

        assert history.is_notified("https://a.example/1")
        assert not history.is_notified("https://a.example/2")

    def test_recent_digests_filters_by_genre_and_merges_same_notification(self) -> None:
        history = NotificationHistory(
            [
                HistoryEntry.model_validate(e)
                for e in [
                    _entry("https://a.example/1", hours_ago=10, title="A", summary="a"),
                    _entry("https://b.example/1", hours_ago=10, title="A", summary="a"),
                    _entry("https://c.example/1", hours_ago=2, title="B", summary="b"),
                    _entry("https://d.example/1", hours_ago=2, title="X", genre="economy"),
                ]
            ]
        )

        assert history.recent_digests("it-security") == [
            NotifiedDigest(title="A", summary="a"),
            NotifiedDigest(title="B", summary="b"),
        ]
        assert history.recent_digests("society") == []


class TestRecordAndSave:
    def test_records_every_member_url(self) -> None:
        history = NotificationHistory()

        history.record([_digest("A", ["https://a.example/1", "https://b.example/2"])], NOW)

        assert history.is_notified("https://a.example/1")
        assert history.is_notified("https://b.example/2")
        assert [e.notified_at for e in history.entries] == [NOW, NOW]
        assert {(e.title, e.summary, e.genre) for e in history.entries} == {
            ("A", "要約", "it-security")
        }

    def test_record_ignores_duplicate_urls(self) -> None:
        history = NotificationHistory()

        history.record([_digest("A", ["https://a.example/1", "https://a.example/1"])], NOW)

        assert len(history.entries) == 1

    def test_counts_recorded_entries(self) -> None:
        history = NotificationHistory()
        report = RunReport()

        history.record([_digest("A", ["https://a.example/1"])], NOW, report)

        assert report.counts["history_recorded"] == 1

    def test_save_and_load_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "nested" / "history.json"
        history = NotificationHistory(
            [HistoryEntry.model_validate(_entry("https://old.example/1", hours_ago=5))]
        )
        history.record([_digest("新しい見出し", ["https://new.example/1"])], NOW)

        history.save(path)
        loaded = NotificationHistory.load(path, NOW, 24, RunReport())

        assert loaded.entries == history.entries
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["version"] == 1
        assert "新しい見出し" in path.read_text(encoding="utf-8")  # 日本語をそのまま保存

    def test_save_does_not_leave_temporary_files(self, tmp_path: Path) -> None:
        path = tmp_path / "history.json"

        NotificationHistory().save(path)

        assert [p.name for p in tmp_path.iterdir()] == ["history.json"]
