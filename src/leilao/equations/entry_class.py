"""A turma de entrada de um calouro."""
from __future__ import annotations

from collections.abc import Mapping, Sequence


def entry_block(*, ordinal: int, cohort: int, classes: int) -> int:
    """O bloco da coorte a que o ordinal pertence."""
    if classes <= 0:
        raise ValueError("uma disciplina de entrada precisa de pelo menos uma turma")
    if cohort <= 0:
        return 0
    return min(max(ordinal * classes // cohort, 0), classes - 1)


def entry_class(*, ordinal: int, cohort: int, classes: Sequence[str]) -> str:
    if not classes:
        raise ValueError("uma disciplina de entrada precisa de pelo menos uma turma")
    return classes[entry_block(ordinal=ordinal, cohort=cohort, classes=len(classes))]


def entry_class_load(*, cohort: int, classes: Sequence[str]) -> dict[str, int]:
    """Quantos calouros cada turma recebe — a contagem dos blocos."""
    load = {name: 0 for name in classes}
    for ordinal in range(max(cohort, 0)):
        load[entry_class(ordinal=ordinal, cohort=cohort, classes=classes)] += 1
    return load


def clashing_entry_block(
    *,
    disciplines: Sequence[str],
    classes: Mapping[str, Sequence[str]],
    schedule: Mapping[str, str],
) -> int | None:
    """O primeiro bloco cujo pacote garantido choca consigo mesmo, se houver."""
    blocks = max((len(classes[name]) for name in disciplines), default=0)
    for block in range(blocks):
        taken: set[str] = set()
        for discipline in disciplines:
            names = classes[discipline]
            slot = schedule[names[min(block, len(names) - 1)]]
            if slot in taken:
                return block
            taken.add(slot)
    return None
