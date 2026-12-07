"""Desperdício de vaga: quanto do que foi alocado não chegou a ser cursado."""
from __future__ import annotations


def discard_rate(*, discarded: int, allocated: int) -> float:
    if discarded < 0 or allocated < 0:
        raise ValueError("as contagens de vagas não podem ser negativas")
    if discarded > allocated:
        raise ValueError("não se pode descartar mais vagas do que se obteve")
    return discarded / allocated if allocated else 0.0
