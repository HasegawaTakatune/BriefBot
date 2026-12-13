"""selector.py のテスト（タスク 7.2）。"""

from datetime import timedelta

from briefbot.config import SelectionRule
from briefbot.models import DigestItem, GenreId, ScoredArticle
from briefbot.selector import CANDIDATE_MULTIPLIER, limit_digests, select_candidates
from tests.analysis_helpers import BASE_TIME, scored

RULES: dict[GenreId, SelectionRule] = {
    "it-security": SelectionRule(threshold=4, max_items=10),
    "lang-framework": SelectionRule(threshold=4, max_items=10),
    "economy": SelectionRule(threshold=4, max_items=10),
    "society": SelectionRule(threshold=4, max_items=10),
}


def _ids(items: list[ScoredArticle]) -> list[str]:
    return [s.article.id for s in items]


def _digest(title: str, importance: int, minutes: int = 0) -> DigestItem:
    return DigestItem(
        genre="it-security",
        title=title,
        summary="要約",
        importance=importance,
        url=f"https://news.example.com/{title}",
        source_name="ニュース",
        published_at=BASE_TIME + timedelta(minutes=minutes),
        related_count=1,
        member_urls=[f"https://news.example.com/{title}"],
    )


class TestSelectCandidates:
    def test_keeps_articles_at_or_above_threshold(self) -> None:
        items = [scored("a1", importance=3), scored("a2", importance=4), scored("a3", importance=5)]

        result = select_candidates(items, RULES)

        assert _ids(result["it-security"]) == ["a3", "a2"]

    def test_groups_by_genre(self) -> None:
        items = [
            scored("a1", genre="economy", importance=4),
            scored("a2", genre="society", importance=5),
            scored("a3", genre="economy", importance=5),
        ]

        result = select_candidates(items, RULES)

        assert _ids(result["economy"]) == ["a3", "a1"]
        assert _ids(result["society"]) == ["a2"]
        assert result["it-security"] == []
        assert result["lang-framework"] == []

    def test_returns_every_genre_in_rules(self) -> None:
        assert set(select_candidates([], RULES)) == set(RULES)

    def test_sorts_by_importance_then_newest_first(self) -> None:
        items = [
            scored("old4", importance=4, minutes=0),
            scored("new4", importance=4, minutes=30),
            scored("old5", importance=5, minutes=0),
            scored("new5", importance=5, minutes=60),
        ]

        result = select_candidates(items, RULES)

        assert _ids(result["it-security"]) == ["new5", "old5", "new4", "old4"]

    def test_limits_candidates_to_max_items_times_multiplier(self) -> None:
        rules = {**RULES, "it-security": SelectionRule(threshold=4, max_items=2)}
        items = [scored(f"a{i}", importance=4, minutes=i) for i in range(10)]

        result = select_candidates(items, rules)

        assert CANDIDATE_MULTIPLIER == 3
        assert _ids(result["it-security"]) == ["a9", "a8", "a7", "a6", "a5", "a4"]

    def test_applies_genre_specific_threshold(self) -> None:
        rules = {**RULES, "economy": SelectionRule(threshold=5, max_items=10)}
        items = [
            scored("e4", genre="economy", importance=4),
            scored("e5", genre="economy", importance=5),
            scored("s4", genre="society", importance=4),
        ]

        result = select_candidates(items, rules)

        assert _ids(result["economy"]) == ["e5"]
        assert _ids(result["society"]) == ["s4"]

    def test_drops_genres_without_rule(self) -> None:
        rules = {"it-security": RULES["it-security"]}
        items = [scored("a1", genre="economy", importance=5)]

        result = select_candidates(items, rules)

        assert result == {"it-security": []}


class TestLimitDigests:
    def test_sorts_by_importance_then_newest_first(self) -> None:
        items = [
            _digest("old4", 4, 0),
            _digest("new5", 5, 60),
            _digest("new4", 4, 30),
            _digest("old5", 5, 0),
        ]

        result = limit_digests(items, SelectionRule(threshold=4, max_items=10))

        assert [d.title for d in result] == ["new5", "old5", "new4", "old4"]

    def test_limits_to_max_items(self) -> None:
        items = [_digest(f"d{i}", 4, i) for i in range(12)]

        result = limit_digests(items, SelectionRule(threshold=4, max_items=8))

        assert len(result) == 8
        assert result[0].title == "d11"

    def test_empty(self) -> None:
        assert limit_digests([], SelectionRule()) == []
