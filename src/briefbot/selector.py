"""重要度の閾値と件数の上限による、通知対象の選定。"""

from collections.abc import Mapping
from typing import Final

from briefbot.config import SelectionRule
from briefbot.models import DigestItem, GenreId, ScoredArticle

CANDIDATE_MULTIPLIER: Final = 3
"""第 2 段（要約）に渡す候補数の上限を `max_items` の何倍にするか。"""


def _scored_key(item: ScoredArticle) -> tuple[int, float]:
    return (-item.importance, -item.article.published_at.timestamp())


def _digest_key(item: DigestItem) -> tuple[int, float]:
    return (-item.importance, -item.published_at.timestamp())


def select_candidates(
    scored: list[ScoredArticle], rules: Mapping[GenreId, SelectionRule]
) -> dict[GenreId, list[ScoredArticle]]:
    """ジャンルごとに、重要度が閾値以上の記事を第 2 段の候補として選ぶ（R7.1, R7.3）。

    - 重要度の降順 → 公開日時の降順に並べ、`max_items × CANDIDATE_MULTIPLIER` 件までに絞る
    - `rules` にあるすべてのジャンルをキーに含める（候補がなければ空リスト）
    - `rules` にないジャンルの記事は対象外
    """
    candidates: dict[GenreId, list[ScoredArticle]] = {}
    for genre, rule in rules.items():
        items = [s for s in scored if s.genre == genre and s.importance >= rule.threshold]
        items.sort(key=_scored_key)
        candidates[genre] = items[: rule.max_items * CANDIDATE_MULTIPLIER]
    return candidates


def limit_digests(items: list[DigestItem], rule: SelectionRule) -> list[DigestItem]:
    """代表記事の重要度の降順 → 公開日時の降順で、最大 `max_items` 件に絞る（R7.2）。"""
    return sorted(items, key=_digest_key)[: rule.max_items]
