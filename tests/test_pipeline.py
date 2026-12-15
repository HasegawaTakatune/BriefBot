"""pipeline.run（パイプライン統合）のテスト（タスク 9.1）。

フィクスチャのフィード（respx）+ FakeLlmClient + DryRunNotifier / 記録用 Notifier で全体を実行する。
"""

import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import respx
from pydantic import BaseModel

from briefbot.analyzer import DigestResponse, ScoreResponse
from briefbot.config import GenreConfig
from briefbot.history import NotificationHistory
from briefbot.llm import FakeLlmClient, GeminiClient, LlmError
from briefbot.models import DigestItem
from briefbot.notifier import DryRunNotifier
from briefbot.pipeline import RunOptions, report_model_usage, run, run_async
from briefbot.report import EXIT_CONFIG_ERROR, EXIT_ERROR, EXIT_OK, RunReport
from tests.conftest import BASE_GENRES, BASE_SETTINGS, ConfigWriter

FIXTURES = Path(__file__).parent / "fixtures" / "feeds"
JST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 13, 6, 0, tzinfo=JST)
ENV = {"GEMINI_API_KEY": "dummy-key"}
HISTORY_PATH = ".briefbot/history.json"

RSS_URL = "https://news.example.com/rss"
ATOM_URL = "https://atom.example.com/feed"
RDF_URL = "https://rdf.example.jp/rdf"

FEEDS = {
    "feeds": [
        {"name": "RSS", "url": RSS_URL, "genre": "it-security"},
        {"name": "Atom", "url": ATOM_URL, "genre": "auto"},
        {"name": "RDF", "url": RDF_URL, "genre": "it-security"},
    ]
}
SETTINGS = {**BASE_SETTINGS, "history": {"path": HISTORY_PATH, "retention_hours": 24}}


@pytest.fixture(autouse=True)
def _chdir_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 通知履歴のパスはカレントディレクトリからの相対パス。リポジトリに書き出さないようにする
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def config_dir(write_config: ConfigWriter) -> Path:
    return write_config(settings=SETTINGS, feeds=FEEDS, topics={"topics": []})


def _xml(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _mock_fixture_feeds(router: respx.MockRouter) -> dict[str, respx.Route]:
    return {
        "rss": router.get(RSS_URL).respond(200, content=_xml("rss2.xml")),
        "atom": router.get(ATOM_URL).respond(200, content=_xml("atom.xml")),
        "rdf": router.get(RDF_URL).respond(200, content=_xml("rdf.xml")),
    }


def _rss(items: list[tuple[str, str]], published: str = "Sun, 13 Dec 2026 05:30:00 +0900") -> bytes:
    body = "".join(
        f"<item><title>{title}</title><link>{link}</link>"
        f"<description>{title} の本文概要</description><pubDate>{published}</pubDate></item>"
        for title, link in items
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>t</title>'
        f"<link>https://example.com/</link><description>d</description>{body}</channel></rss>"
    ).encode()


# --- Gemini のフェイク ----------------------------------------------------------------------


def _block(prompt: str, tag: str) -> list[dict[str, Any]]:
    match = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", prompt, re.DOTALL)
    assert match is not None, f"<{tag}> がプロンプトにありません"
    data: list[dict[str, Any]] = json.loads(match.group(1))
    return data


def responder(prompt: str, schema: type[BaseModel]) -> dict[str, Any]:
    """入力記事に応じて応答する Gemini のフェイク。

    - score: 全記事を lang-framework・重要度 4・根拠十分と判定（固定ジャンルフィードは設定ジャンル）
    - digest: 1 記事 1 グループ。通知済みの出来事に同じ見出しがあれば already_notified=true
    """
    articles = _block(prompt, "articles")
    if schema is ScoreResponse:
        return {
            "results": [
                {"id": a["id"], "genre": "lang-framework", "importance": 4, "sufficient": True}
                for a in articles
            ]
        }
    assert schema is DigestResponse
    notified_titles = {n["title"] for n in _block(prompt, "notified")}
    groups = []
    for a in articles:
        title = f"見出し:{a['title']}"
        groups.append(
            {
                "representative_id": a["id"],
                "member_ids": [a["id"]],
                "title_ja": title,
                "summary": f"要約:{a['title']}",
                "already_notified": title in notified_titles,
            }
        )
    return {"groups": groups}


def fake_llm(calls: int = 20) -> FakeLlmClient:
    return FakeLlmClient([responder] * calls)


class RecordingNotifier:
    """投稿内容を記録し、指定したジャンルだけ失敗を返す Notifier。"""

    def __init__(self, fail: frozenset[str] = frozenset()) -> None:
        self.sent: dict[str, list[DigestItem]] = {}
        self.called: list[str] = []
        self.incomplete: set[str] = set()
        self.fail = fail

    async def send(
        self,
        genre: GenreConfig,
        items: list[DigestItem],
        run_at: datetime,
        *,
        incomplete: bool = False,
    ) -> bool:
        assert run_at.utcoffset() == timedelta(hours=9)  # settings.timezone（Asia/Tokyo）
        self.called.append(genre.id)
        if incomplete:
            self.incomplete.add(genre.id)
        if items:
            self.sent[genre.id] = list(items)
        return genre.id not in self.fail


def _titles(items: list[DigestItem]) -> list[str]:
    return [i.title for i in items]


# --- 設定エラー・必須環境変数 ---------------------------------------------------------------


class TestConfigErrors:
    @respx.mock
    def test_invalid_config_exits_2_before_collecting(self, write_config: ConfigWriter) -> None:
        routes = _mock_fixture_feeds(respx.mock)
        bad_feeds = {"feeds": [{"name": "X", "url": "not-a-url", "genre": "it-security"}]}
        config_dir = write_config(settings=SETTINGS, feeds=bad_feeds, topics={"topics": []})

        report = run(RunOptions(config_dir=config_dir), env=ENV, llm=fake_llm(), now=NOW)

        assert report.exit_code == EXIT_CONFIG_ERROR
        assert "feeds.yaml" in report.errors[0].message
        assert all(r.call_count == 0 for r in routes.values())

    @respx.mock
    def test_missing_config_dir_exits_2(self, tmp_path: Path) -> None:
        report = run(RunOptions(config_dir=tmp_path / "none"), env=ENV, llm=fake_llm(), now=NOW)

        assert report.exit_code == EXIT_CONFIG_ERROR

    @pytest.mark.parametrize("env", [{}, {"GEMINI_API_KEY": "  "}])
    @respx.mock
    def test_missing_gemini_api_key_exits_2_before_collecting(
        self, config_dir: Path, env: dict[str, str]
    ) -> None:
        routes = _mock_fixture_feeds(respx.mock)

        report = run(RunOptions(config_dir=config_dir, dry_run=True), env=env, now=NOW)

        assert report.exit_code == EXIT_CONFIG_ERROR
        assert "GEMINI_API_KEY" in report.errors[0].message
        assert all(r.call_count == 0 for r in routes.values())

    @respx.mock
    def test_unknown_timezone_exits_2(self, write_config: ConfigWriter) -> None:
        routes = _mock_fixture_feeds(respx.mock)
        config_dir = write_config(
            settings={**SETTINGS, "timezone": "Mars/Olympus"}, feeds=FEEDS, topics={"topics": []}
        )

        report = run(RunOptions(config_dir=config_dir), env=ENV, llm=fake_llm(), now=NOW)

        assert report.exit_code == EXIT_CONFIG_ERROR
        assert "Mars/Olympus" in report.errors[0].message
        assert all(r.call_count == 0 for r in routes.values())


# --- 統合テスト -----------------------------------------------------------------------------


class TestDryRun:
    @respx.mock
    def test_outputs_digest_and_counts(self, config_dir: Path, tmp_path: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        out = io.StringIO()
        llm = fake_llm()

        report = run(
            RunOptions(config_dir=config_dir, dry_run=True),
            env=ENV,
            llm=llm,
            notifier=DryRunNotifier(out),
            now=NOW,
        )

        assert report.exit_code == EXIT_OK
        assert report.errors == []
        text = out.getvalue()
        assert "[ドライラン] IT・ITエンジニア・脆弱性（it-security）" in text
        assert "[ドライラン] 言語・フレームワーク（lang-framework）" in text
        assert "📰 2026-12-13 06:00 のニュース（3 件）" in text
        assert "見出し:新しい脆弱性が公開" in text
        assert "https://news.example.com/articles/1?utm_source=rss" in text
        assert "見出し:Framework 2.0 released" in text
        # 通知対象 0 件のジャンルも見出し（0 件）だけ出力する（R8.8）
        assert (
            "[ドライラン] 経済（economy）=====\n"
            "--- メッセージ 1/1 ---\n"
            "📰 2026-12-13 06:00 のニュース（0 件）"
        ) in text

        assert report.counts["feeds_ok"] == 3
        assert report.counts["feeds_failed"] == 0
        assert report.counts["articles_collected"] == 5
        assert report.counts["articles_deduped"] == 5
        assert report.counts["history_url_excluded"] == 0
        assert report.counts["score_passed"] == 5  # 二重に数えない
        assert report.genre_counts["notified"] == {
            "it-security": 3,
            "lang-framework": 2,
            "economy": 0,
            "society": 0,
        }
        # score 1 回（5 件 ≤ batch_size）+ 候補のあるジャンルの digest 2 回
        assert [s.__name__ for s in llm.schemas] == [
            "ScoreResponse",
            "DigestResponse",
            "DigestResponse",
        ]
        # ドライランでは通知履歴を保存しない
        assert not (tmp_path / HISTORY_PATH).exists()

    @respx.mock
    def test_does_not_update_existing_history(self, config_dir: Path, tmp_path: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        path = tmp_path / HISTORY_PATH
        path.parent.mkdir(parents=True)
        original = json.dumps({"version": 1, "entries": []})
        path.write_text(original, encoding="utf-8")

        report = run(
            RunOptions(config_dir=config_dir, dry_run=True),
            env=ENV,
            llm=fake_llm(),
            notifier=DryRunNotifier(io.StringIO()),
            now=NOW,
        )

        assert report.exit_code == EXIT_OK
        assert path.read_text(encoding="utf-8") == original
        assert "history_recorded" not in report.counts

    @respx.mock
    def test_uses_dry_run_notifier_by_default(
        self, config_dir: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _mock_fixture_feeds(respx.mock)
        webhook = respx.post(url__startswith="https://discord.com/").respond(204)

        report = run(
            RunOptions(config_dir=config_dir, dry_run=True),
            env={**ENV, "DISCORD_WEBHOOK_IT_SECURITY": "https://discord.com/api/webhooks/1/x"},
            llm=fake_llm(),
            now=NOW,
        )

        assert report.exit_code == EXIT_OK
        assert "見出し:新しい脆弱性が公開" in capsys.readouterr().out
        assert webhook.call_count == 0


class TestPipeline:
    @respx.mock
    def test_posts_to_discord_and_saves_history(self, config_dir: Path, tmp_path: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        webhook = respx.post("https://discord.com/api/webhooks/1/it").respond(204)
        env = {**ENV, "DISCORD_WEBHOOK_IT_SECURITY": "https://discord.com/api/webhooks/1/it"}

        report = run(RunOptions(config_dir=config_dir), env=env, llm=fake_llm(), now=NOW)

        # lang-framework は Webhook 未設定のため警告してスキップ（エラーにはしない）
        assert report.exit_code == EXIT_OK
        assert webhook.call_count == 1
        assert any("DISCORD_WEBHOOK_LANG_FRAMEWORK" in w.message for w in report.warnings)
        assert report.genre_counts["notified"]["it-security"] == 3
        assert report.genre_counts["notified"]["lang-framework"] == 0

        history = NotificationHistory.load(tmp_path / HISTORY_PATH, NOW, 24, RunReport())
        assert history.is_notified("https://news.example.com/articles/1")
        assert not history.is_notified("https://atom.example.com/releases/2.0")

    @respx.mock
    def test_dedups_same_url_within_run(self, write_config: ConfigWriter) -> None:
        feeds = {
            "feeds": [
                {"name": "A", "url": "https://a.example.com/rss", "genre": "it-security"},
                {"name": "B", "url": "https://b.example.com/rss", "genre": "auto"},
            ]
        }
        config_dir = write_config(settings=SETTINGS, feeds=feeds, topics={"topics": []})
        respx.get("https://a.example.com/rss").respond(
            200, content=_rss([("同じ記事", "https://x.example.com/p/1")])
        )
        respx.get("https://b.example.com/rss").respond(
            200, content=_rss([("同じ記事", "https://x.example.com/p/1/?utm_source=b")])
        )
        notifier = RecordingNotifier()

        report = run(
            RunOptions(config_dir=config_dir), env=ENV, llm=fake_llm(), notifier=notifier, now=NOW
        )

        assert report.counts["articles_collected"] == 2
        assert report.counts["articles_deduped"] == 1
        assert _titles(notifier.sent["it-security"]) == ["見出し:同じ記事"]
        # 通知対象 0 件のジャンルにも send を呼ぶ（見出しだけ投稿して停止と区別する。R8.8）
        assert notifier.called == ["it-security", "lang-framework", "economy", "society"]
        assert report.genre_counts["notified"]["lang-framework"] == 0

    @respx.mock
    def test_second_run_skips_notified_url_and_same_event(
        self, config_dir: Path, tmp_path: Path
    ) -> None:
        # 1 回目: フィクスチャの 5 件を通知
        routes = _mock_fixture_feeds(respx.mock)
        first = RecordingNotifier()
        report1 = run(
            RunOptions(config_dir=config_dir), env=ENV, llm=fake_llm(), notifier=first, now=NOW
        )
        assert report1.exit_code == EXIT_OK
        # 重要度の降順 → 公開日時の降順
        assert _titles(first.sent["it-security"]) == [
            "見出し:ウィンドウ終了ちょうどの記事",
            "見出し:新しい脆弱性が公開",
            "見出し:JVNVU#1: 製品 X に脆弱性",
        ]
        assert report1.counts["history_recorded"] == 5
        assert (tmp_path / HISTORY_PATH).exists()

        # 2 回目（1 時間後）: 同じ URL の記事 + 別 URL で同じ出来事の記事 + 新しい出来事の記事
        routes["rss"].respond(
            200,
            content=_xml("rss2.xml").replace(
                b"<item>",
                (
                    "<item><title>新しい脆弱性が公開</title>"
                    "<link>https://other.example.com/same-event</link>"
                    "<description>別の配信元</description>"
                    "<pubDate>Sun, 13 Dec 2026 06:30:00 +0900</pubDate></item>"
                    "<item><title>新しい出来事</title>"
                    "<link>https://news.example.com/articles/new</link>"
                    "<description>新しい出来事の本文</description>"
                    "<pubDate>Sun, 13 Dec 2026 06:40:00 +0900</pubDate></item><item>"
                ).encode(),
                1,
            ),
        )
        second = RecordingNotifier()
        llm2 = fake_llm()
        report2 = run(
            RunOptions(config_dir=config_dir),
            env=ENV,
            llm=llm2,
            notifier=second,
            now=NOW + timedelta(hours=1),
        )

        assert report2.exit_code == EXIT_OK
        # 通知済み URL（5 件）は Gemini に渡す前に除外
        assert report2.counts["articles_collected"] == 7
        assert report2.counts["history_url_excluded"] == 5
        assert report2.counts["score_passed"] == 2
        # 同じ出来事は digest で除外され、新しい出来事だけ通知
        assert report2.genre_counts["digest_already_notified"] == {"it-security": 1}
        assert _titles(second.sent["it-security"]) == ["見出し:新しい出来事"]
        assert "lang-framework" not in second.sent
        # digest には直近に同ジャンルで通知済みの出来事（URL なし）を渡している
        digest_prompt = llm2.prompts[1]
        assert "見出し:新しい脆弱性が公開" in digest_prompt
        assert "news.example.com/articles/1" not in digest_prompt

        history = NotificationHistory.load(
            tmp_path / HISTORY_PATH, NOW + timedelta(hours=1), 24, RunReport()
        )
        assert history.is_notified("https://news.example.com/articles/new")
        assert not history.is_notified("https://other.example.com/same-event")

    @respx.mock
    def test_records_only_successfully_posted_genres(
        self, config_dir: Path, tmp_path: Path
    ) -> None:
        _mock_fixture_feeds(respx.mock)
        notifier = RecordingNotifier(fail=frozenset({"it-security"}))

        report = run(
            RunOptions(config_dir=config_dir), env=ENV, llm=fake_llm(), notifier=notifier, now=NOW
        )

        assert report.genre_counts["notified"]["it-security"] == 0
        assert report.genre_counts["notified"]["lang-framework"] == 2
        history = NotificationHistory.load(tmp_path / HISTORY_PATH, NOW, 24, RunReport())
        assert not history.is_notified("https://news.example.com/articles/1")
        assert history.is_notified("https://atom.example.com/releases/2.0")
        assert report.counts["history_recorded"] == 2

    @respx.mock
    def test_applies_max_items_after_digest(self, write_config: ConfigWriter) -> None:
        genres = {
            "genres": [
                {**g, "selection": {"max_items": 2}} if g["id"] == "it-security" else g
                for g in BASE_GENRES["genres"]
            ]
        }
        feeds = {
            "feeds": [{"name": "A", "url": "https://a.example.com/rss", "genre": "it-security"}]
        }
        config_dir = write_config(
            settings=SETTINGS, genres=genres, feeds=feeds, topics={"topics": []}
        )
        respx.get("https://a.example.com/rss").respond(
            200, content=_rss([(f"記事{n}", f"https://x.example.com/{n}") for n in range(5)])
        )
        notifier = RecordingNotifier()

        report = run(
            RunOptions(config_dir=config_dir), env=ENV, llm=fake_llm(), notifier=notifier, now=NOW
        )

        assert report.genre_counts["candidates"]["it-security"] == 5  # max_items × 3 以内
        assert len(notifier.sent["it-security"]) == 2
        assert report.genre_counts["notified"]["it-security"] == 2

    @respx.mock
    def test_window_hours_option_overrides_settings(self, config_dir: Path) -> None:
        _mock_fixture_feeds(respx.mock)

        report = run(
            RunOptions(config_dir=config_dir, dry_run=True, window_hours=1),
            env=ENV,
            llm=fake_llm(),
            notifier=DryRunNotifier(io.StringIO()),
            now=NOW,
        )

        # 05:00 < published <= 06:00 の記事（終了時刻ちょうどの 1 件）のみ
        assert report.counts["articles_collected"] == 1


class TestErrors:
    @respx.mock
    def test_all_feeds_failed_exits_1(self, config_dir: Path, tmp_path: Path) -> None:
        for url in (RSS_URL, ATOM_URL, RDF_URL):
            respx.get(url).respond(500)
        llm = fake_llm()

        report = run(RunOptions(config_dir=config_dir), env=ENV, llm=llm, now=NOW)

        assert report.exit_code == EXIT_ERROR
        assert any(e.stage == "collect" for e in report.errors)
        assert llm.prompts == []

    @respx.mock
    def test_score_failure_exits_1_without_notifying(self, config_dir: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        notifier = RecordingNotifier()

        report = run(
            RunOptions(config_dir=config_dir),
            env=ENV,
            # 初回と、全バッチの後の再送（R9.12）の両方で失敗する
            llm=FakeLlmClient([LlmError("boom"), LlmError("boom")]),
            notifier=notifier,
            now=NOW,
        )

        assert report.exit_code == EXIT_ERROR
        assert notifier.sent == {}
        # 総合フィードの記事を含むバッチが失敗したため、全ジャンルの見出しに注記を付ける（R8.9）
        assert notifier.incomplete == set(notifier.called)
        assert len(notifier.called) == 4

    @respx.mock
    def test_score_recovered_by_rescore_exits_0(self, config_dir: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        notifier = RecordingNotifier()

        report = run(
            RunOptions(config_dir=config_dir),
            env=ENV,
            llm=FakeLlmClient([LlmError("boom"), *[responder] * 10]),
            notifier=notifier,
            now=NOW,
        )

        assert report.exit_code == EXIT_OK
        assert report.counts["score_batches_recovered"] == 1
        assert notifier.sent
        assert notifier.incomplete == set()

    @respx.mock
    def test_digest_failure_of_one_genre_continues_others(self, config_dir: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        notifier = RecordingNotifier()

        report = run(
            RunOptions(config_dir=config_dir),
            env=ENV,
            llm=FakeLlmClient([responder, LlmError("boom"), responder]),
            notifier=notifier,
            now=NOW,
        )

        assert report.exit_code == EXIT_ERROR
        assert "it-security" not in notifier.sent
        assert len(notifier.sent["lang-framework"]) == 2
        assert notifier.incomplete == {"it-security"}

    @respx.mock
    def test_history_save_failure_exits_1(self, config_dir: Path, tmp_path: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        (tmp_path / HISTORY_PATH).mkdir(parents=True)  # ファイルの位置にディレクトリがある

        report = run(
            RunOptions(config_dir=config_dir),
            env=ENV,
            llm=fake_llm(),
            notifier=RecordingNotifier(),
            now=NOW,
        )

        assert report.exit_code == EXIT_ERROR
        assert any(e.stage == "history" for e in report.errors)

    @respx.mock
    def test_broken_history_warns_and_continues(self, config_dir: Path, tmp_path: Path) -> None:
        _mock_fixture_feeds(respx.mock)
        path = tmp_path / HISTORY_PATH
        path.parent.mkdir(parents=True)
        path.write_text("{broken", encoding="utf-8")

        report = run(
            RunOptions(config_dir=config_dir),
            env=ENV,
            llm=fake_llm(),
            notifier=RecordingNotifier(),
            now=NOW,
        )

        assert report.exit_code == EXIT_OK
        assert any(w.stage == "history" for w in report.warnings)
        assert NotificationHistory.load(path, NOW, 24, RunReport()).is_notified(
            "https://news.example.com/articles/1"
        )


async def test_run_async_can_be_awaited(config_dir: Path) -> None:
    with respx.mock:
        _mock_fixture_feeds(respx.mock)
        report = await run_async(
            RunOptions(config_dir=config_dir, dry_run=True),
            env=ENV,
            llm=fake_llm(),
            notifier=DryRunNotifier(io.StringIO()),
            now=NOW,
        )

    assert report.exit_code == EXIT_OK


def _gemini_client(calls_by_model: dict[str, int]) -> GeminiClient:
    client = GeminiClient(
        api_key="k",
        model="gemini-main",
        fallback_models=("gemini-backup",),
        client=SimpleNamespace(interactions=None),
    )
    client.calls_by_model.update(calls_by_model)
    return client


def test_report_model_usage_outputs_calls_without_warning_when_main_model_only() -> None:
    report = RunReport()

    report_model_usage(_gemini_client({"gemini-main": 3}), report)

    assert "gemini_calls[gemini-main]=3" in report.summary()
    assert report.warnings == []


def test_report_model_usage_warns_when_fallback_model_was_used() -> None:
    report = RunReport()

    report_model_usage(_gemini_client({"gemini-main": 1, "gemini-backup": 2}), report)

    assert "gemini_calls[gemini-backup]=2" in report.summary()
    assert len(report.warnings) == 1
    assert "gemini-backup" in report.warnings[0].message
    assert report.exit_code == EXIT_OK  # 警告なので終了コードには影響しない
