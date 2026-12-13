"""analyzer.digest（Gemini 第 2 段: グループ化と要約）のテスト（タスク 7.3）。"""

import json
import re
from typing import Any

from briefbot.analyzer import DigestResponse, digest
from briefbot.llm import FakeLlmClient, LlmError
from briefbot.models import ScoredArticle
from briefbot.report import RunReport
from tests.analysis_helpers import GENRES, context, scored

GENRE = GENRES[0]  # it-security


def _group(
    rep: str, members: list[str] | None = None, title: str = "日本語タイトル", summary: str = "要約"
) -> dict[str, Any]:
    return {
        "representative_id": rep,
        "member_ids": members if members is not None else [rep],
        "title_ja": title,
        "summary": summary,
    }


def _respond(*groups: dict[str, Any]) -> dict[str, Any]:
    return {"groups": list(groups)}


def _candidates() -> list[ScoredArticle]:
    return [
        scored("a1", importance=5, minutes=10, feed_name="JVN"),
        scored("a2", importance=4, minutes=20, feed_name="ITmedia"),
        scored("a3", importance=4, minutes=30, feed_name="InfoQ"),
    ]


def _articles_in_prompt(prompt: str) -> list[dict[str, Any]]:
    match = re.search(r"<articles>\s*(.*?)\s*</articles>", prompt, re.DOTALL)
    assert match
    data: list[dict[str, Any]] = json.loads(match.group(1))
    return data


class TestDigestRequest:
    def test_no_call_when_no_candidates(self) -> None:
        llm = FakeLlmClient([])

        assert digest(GENRE, [], context(), llm, RunReport()) == []
        assert llm.prompts == []

    def test_sends_candidates_without_url(self) -> None:
        llm = FakeLlmClient([_respond()])
        candidates = _candidates()

        digest(GENRE, candidates, context(), llm, RunReport())

        prompt = llm.prompts[0]
        assert llm.schemas == [DigestResponse]
        assert _articles_in_prompt(prompt)[0] == {
            "id": "a1",
            "title": candidates[0].article.title,
            "summary": candidates[0].article.summary,
            "feed": "JVN",
            "importance": 5,
        }
        assert "https://" not in prompt

    def test_prompt_instructs_grounded_japanese_summary(self) -> None:
        llm = FakeLlmClient([_respond()])

        digest(GENRE, _candidates(), context(summary_max_chars=180), llm, RunReport())

        prompt = llm.prompts[0]
        assert GENRE.name in prompt
        assert "180 文字以内" in prompt
        assert "日本語" in prompt
        assert "英語" in prompt
        assert "推測" in prompt and "外部知識" in prompt
        assert "同じ出来事" in prompt
        assert "representative_id" in prompt


class TestDigestPostProcess:
    def test_attaches_metadata_from_representative_article(self) -> None:
        candidates = _candidates()
        llm = FakeLlmClient([_respond(_group("a2", ["a2", "a3"], "見出し", "要約本文"))])

        [item] = digest(GENRE, candidates, context(), llm, RunReport())

        rep = candidates[1].article
        assert item.genre == "it-security"
        assert item.title == "見出し"
        assert item.summary == "要約本文"
        assert item.url == rep.url
        assert item.source_name == "ITmedia"
        assert item.published_at == rep.published_at
        assert item.importance == 4
        assert item.related_count == 2

    def test_representative_is_counted_even_if_missing_from_members(self) -> None:
        llm = FakeLlmClient([_respond(_group("a1", ["a2"]))])

        [item] = digest(GENRE, _candidates(), context(), llm, RunReport())

        assert item.related_count == 2

    def test_keeps_response_order(self) -> None:
        llm = FakeLlmClient([_respond(_group("a3"), _group("a1"), _group("a2"))])

        items = digest(GENRE, _candidates(), context(), llm, RunReport())

        assert [i.url.split("/")[-1].split("?")[0] for i in items] == ["a3", "a1", "a2"]

    def test_discards_group_with_unknown_representative(self) -> None:
        llm = FakeLlmClient([_respond(_group("a99", ["a99", "a1"]), _group("a2"))])
        report = RunReport()

        items = digest(GENRE, _candidates(), context(), llm, report)

        assert [i.source_name for i in items] == ["ITmedia"]
        assert any("a99" in w.message for w in report.warnings)
        assert report.errors == []

    def test_ignores_unknown_member_ids(self) -> None:
        llm = FakeLlmClient([_respond(_group("a1", ["a1", "a77", "a2"]))])

        [item] = digest(GENRE, _candidates(), context(), llm, RunReport())

        assert item.related_count == 2

    def test_article_in_multiple_groups_belongs_to_first_only(self) -> None:
        llm = FakeLlmClient([_respond(_group("a1", ["a1", "a2"]), _group("a3", ["a3", "a2"]))])

        items = digest(GENRE, _candidates(), context(), llm, RunReport())

        assert [i.related_count for i in items] == [2, 1]

    def test_discards_group_whose_representative_is_already_used(self) -> None:
        llm = FakeLlmClient([_respond(_group("a1", ["a1", "a2"]), _group("a2", ["a2", "a3"]))])

        items = digest(GENRE, _candidates(), context(), llm, RunReport())

        assert len(items) == 1
        assert items[0].source_name == "JVN"

    def test_discards_empty_summary(self) -> None:
        llm = FakeLlmClient(
            [_respond(_group("a1", summary=""), _group("a2", summary="   "), _group("a3"))]
        )

        items = digest(GENRE, _candidates(), context(), llm, RunReport())

        assert [i.source_name for i in items] == ["InfoQ"]

    def test_truncates_long_summary(self) -> None:
        llm = FakeLlmClient([_respond(_group("a1", summary="あ" * 250))])

        [item] = digest(GENRE, _candidates(), context(summary_max_chars=200), llm, RunReport())

        assert len(item.summary) == 200
        assert item.summary.endswith("…")

    def test_strips_whitespace(self) -> None:
        llm = FakeLlmClient([_respond(_group("a1", title=" 見出し\n", summary="\n要約 "))])

        [item] = digest(GENRE, _candidates(), context(), llm, RunReport())

        assert (item.title, item.summary) == ("見出し", "要約")

    def test_falls_back_to_original_title_when_title_empty(self) -> None:
        candidates = _candidates()
        llm = FakeLlmClient([_respond(_group("a1", title=""))])

        [item] = digest(GENRE, candidates, context(), llm, RunReport())

        assert item.title == candidates[0].article.title


class TestDigestFailure:
    def test_failure_records_error_and_returns_empty(self) -> None:
        llm = FakeLlmClient([LlmError("HTTP 500")])
        report = RunReport()

        assert digest(GENRE, _candidates(), context(), llm, report) == []
        assert len(report.errors) == 1
        assert report.errors[0].stage == "digest"
        assert "it-security" in report.errors[0].message
        assert report.exit_code == 1

    def test_schema_mismatch_records_error(self) -> None:
        llm = FakeLlmClient([{"groups": [{"representative_id": "a1"}]}])
        report = RunReport()

        assert digest(GENRE, _candidates(), context(), llm, report) == []
        assert report.exit_code == 1
