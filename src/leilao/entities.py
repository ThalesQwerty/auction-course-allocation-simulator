"""As entidades do problema central."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Agent:
    id: str
    capacity: float

    def __post_init__(self) -> None:
        if self.capacity < 0:
            raise ValueError(f"agente {self.id!r}: capacidade deve ser >= 0")


@dataclass(frozen=True)
class Good:
    id: str
    quantity: int
    weight: float

    def __post_init__(self) -> None:
        if self.quantity < 0:
            raise ValueError(f"bem {self.id!r}: unidades devem ser >= 0")
        if self.weight <= 0:
            raise ValueError(f"bem {self.id!r}: peso deve ser > 0")


@dataclass(frozen=True)
class Demand:
    """Um par demandado. `fixed` é a alocação imposta antes do resolvedor."""

    agent_id: str
    good_id: str
    preference: float
    tiebreak: float = 0.0
    fixed: bool = False

    def __post_init__(self) -> None:
        if self.preference < 0:
            raise ValueError(
                f"demanda ({self.agent_id!r}, {self.good_id!r}): "
                "a preferência deve ser >= 0"
            )
        if self.tiebreak < 0:
            raise ValueError(
                f"demanda ({self.agent_id!r}, {self.good_id!r}): "
                "o desempate deve ser >= 0"
            )


@dataclass(frozen=True)
class MutualExclusion:
    goods: frozenset[str]

    def __post_init__(self) -> None:
        if len(self.goods) < 2:
            raise ValueError("um clique de exclusão mútua precisa de ao menos 2 bens")


@dataclass
class Problem:
    agents: list[Agent]
    goods: list[Good]
    demands: list[Demand]
    exclusions: list[MutualExclusion] = field(default_factory=list)

    def __post_init__(self) -> None:
        agent_ids = {a.id for a in self.agents}
        good_ids = {g.id for g in self.goods}
        if len(agent_ids) != len(self.agents):
            raise ValueError("agentes repetidos em Problem.agents")
        if len(good_ids) != len(self.goods):
            raise ValueError("bens repetidos em Problem.goods")
        seen: set[tuple[str, str]] = set()
        for d in self.demands:
            if d.agent_id not in agent_ids:
                raise ValueError(f"demanda cita um agente desconhecido: {d.agent_id!r}")
            if d.good_id not in good_ids:
                raise ValueError(f"demanda cita um bem desconhecido: {d.good_id!r}")
            key = (d.agent_id, d.good_id)
            if key in seen:
                raise ValueError(f"demanda repetida para o par {key}")
            seen.add(key)
        for excl in self.exclusions:
            unknown = excl.goods - good_ids
            if unknown:
                raise ValueError(f"exclusão mútua cita bens desconhecidos: {unknown}")

    def agent_ids(self) -> list[str]:
        return [a.id for a in self.agents]

    def good_ids(self) -> list[str]:
        return [g.id for g in self.goods]


Allocation = dict[tuple[str, str], int]
