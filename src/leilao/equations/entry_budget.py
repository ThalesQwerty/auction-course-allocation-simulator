"""C_a^(t,1) = |M_cal| · c_gar: a dotação do primeiro período cobre as vagas
garantidas e nada mais, cada uma ao lance mínimo.
"""
from __future__ import annotations

GUARANTEED_BID = 1
"""c_{a,x}^(t,1) da vaga garantida. Como π ≥ 1, o consumo dela é o próprio lance."""


def entry_budget(*, entry_count: int) -> int:
    return entry_count * GUARANTEED_BID
