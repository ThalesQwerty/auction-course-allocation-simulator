"""Preço de mercado de cada bem, uniforme para quem o obteve.

π_x^(r) = 1, se sobraram unidades do bem; caso contrário, o maior lance recusado
limitado pelo menor lance aceito, com piso 1.
"""
from __future__ import annotations

FLOOR = 1


def market_prices(
    *,
    good_ids: list[str],
    quantities: dict[str, int],
    bids: dict[tuple[str, str], int],
    allocation: dict[tuple[str, str], int],
) -> dict[str, int]:
    highest_rejected: dict[str, int] = {}
    lowest_accepted: dict[str, int] = {}
    taken: dict[str, int] = {}
    for (agent_id, good_id), credits in bids.items():
        if allocation.get((agent_id, good_id)):
            taken[good_id] = taken.get(good_id, 0) + 1
            if good_id not in lowest_accepted or credits < lowest_accepted[good_id]:
                lowest_accepted[good_id] = credits
        else:
            highest_rejected[good_id] = max(
                highest_rejected.get(good_id, 0), credits
            )

    prices: dict[str, int] = {}
    for good_id in good_ids:
        accepted = lowest_accepted.get(good_id)
        if accepted is None or taken[good_id] < quantities.get(good_id, 0):
            prices[good_id] = FLOOR
        else:
            prices[good_id] = max(
                FLOOR, min(highest_rejected.get(good_id, 0), accepted)
            )
    return prices
