"""Preço de mercado de cada bem, uniforme para quem o obteve.

π_x^(r) = 1, se sobraram unidades do bem; caso contrário, o maior lance recusado
limitado pelo menor lance aceito **voluntário**, com piso 1. O par forçado ocupa
a unidade e não forma preço, e o mínimo sobre conjunto vazio é +∞.
"""
from __future__ import annotations

from collections.abc import Set

FLOOR = 1


def market_prices(
    *,
    good_ids: list[str],
    quantities: dict[str, int],
    bids: dict[tuple[str, str], int],
    allocation: dict[tuple[str, str], int],
    fixed: Set[tuple[str, str]] = frozenset(),
) -> dict[str, int]:
    highest_rejected: dict[str, int] = {}
    lowest_accepted: dict[str, int] = {}
    taken: dict[str, int] = {}
    for pair, credits in bids.items():
        good_id = pair[1]
        if allocation.get(pair):
            taken[good_id] = taken.get(good_id, 0) + 1
            if pair in fixed:
                continue
            if good_id not in lowest_accepted or credits < lowest_accepted[good_id]:
                lowest_accepted[good_id] = credits
        else:
            highest_rejected[good_id] = max(
                highest_rejected.get(good_id, 0), credits
            )

    prices: dict[str, int] = {}
    for good_id in good_ids:
        if taken.get(good_id, 0) < quantities.get(good_id, 0):
            prices[good_id] = FLOOR
            continue
        accepted = lowest_accepted.get(good_id)
        rejected = highest_rejected.get(good_id, 0)
        prices[good_id] = max(
            FLOOR, rejected if accepted is None else min(rejected, accepted)
        )
    return prices
