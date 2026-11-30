"""Duas disciplinas de um mesmo nível nunca ofertam nos mesmos horários.

hor(X) = {Q ∈ Q | X ∩ Q ≠ ∅}, e hor(X) ≠ hor(Y) para X ≠ Y de mesmo nível.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence


def coincident_schedule_sets(
    *,
    disciplines: Sequence[str],
    classes: Mapping[str, Sequence[str]],
    schedule: Mapping[str, str],
) -> tuple[tuple[str, ...], ...]:
    """Os grupos do nível que coincidem em hor(X), na ordem da grade."""
    by_set: dict[frozenset[str], list[str]] = {}
    for discipline in disciplines:
        key = frozenset(schedule[name] for name in classes[discipline])
        by_set.setdefault(key, []).append(discipline)
    return tuple(tuple(names) for names in by_set.values() if len(names) > 1)
