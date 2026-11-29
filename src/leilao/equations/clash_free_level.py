"""Existe uma combinação de turmas sem choque de horário num nível da grade.

É um sistema de representantes distintos entre as disciplinas do nível e os
horários: pelo teorema de Hall, existe se e só se todo subconjunto de
disciplinas cobre ao menos tantos horários quanto o seu tamanho. No caso geral
é um emparelhamento bipartido.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching


def has_clash_free_combination(
    *,
    disciplines: Sequence[str],
    classes: Mapping[str, Sequence[str]],
    schedule: Mapping[str, str],
) -> bool:
    if len(disciplines) <= 1:
        return True

    slots = sorted({schedule[name] for d in disciplines for name in classes[d]})
    if len(slots) < len(disciplines):
        return False

    column = {slot: index for index, slot in enumerate(slots)}
    rows: list[int] = []
    cols: list[int] = []
    for row, discipline in enumerate(disciplines):
        for name in classes[discipline]:
            rows.append(row)
            cols.append(column[schedule[name]])

    graph = csr_matrix(
        (np.ones(len(rows), dtype=np.int8), (rows, cols)),
        shape=(len(disciplines), len(slots)),
    )
    matched = maximum_bipartite_matching(graph, perm_type="column")
    return bool((matched >= 0).all())
