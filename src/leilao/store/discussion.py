"""As figuras da discussão, prontas para desenhar.

Uma função por figura, cada uma uma consulta só. A tela escolhe o nome e
recebe painéis já reduzidos: rótulo, eixo e pontos. Nenhuma delas transforma
dado do lado do navegador, pela mesma regra de `views`.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable

from .views import METRICS, WEIGHTS, _aggregate, _measures, _weighted

__all__ = ["FIGURES", "figure"]

BASE = "ranking_greedy"

ROTULOS = {
    "satisfaction": "Satisfação",
    "attendance": "Aproveitamento",
    "fairness": "Equidade",
    "progress": "Progresso",
    "mean_round": "Rodada média",
    "graduation_rate": "Taxa de conclusão",
}


def _panel(titulo: str, y: str, series: list[dict]) -> dict:
    return {"titulo": titulo, "y": y, "series": series}


def _serie(rotulo: str, braco: str | None, pontos: list[tuple[float, float]]) -> dict:
    return {"rotulo": rotulo, "braco": braco, "pontos": [list(p) for p in pontos]}


def _por_braco(rows, x: str, y: str) -> dict[str, list[tuple[float, float]]]:
    saida: dict[str, list[tuple[float, float]]] = {}
    for row in rows:
        if row[y] is not None:
            saida.setdefault(row["braco"], []).append((row[x], row[y]))
    return saida


# ----------------------------------------------------------------- coorte

def cohort_difference(connection: sqlite3.Connection) -> dict:
    """A diferença pareada por posição da coorte observada.

    Mede se a janela de observação já está em regime: uma deriva ao longo das
    posições diz que o aquecimento de `j - 1` períodos não bastou.
    """
    rows = connection.execute(_aggregate("cohort", ())).fetchall()
    agrupado: dict[tuple, list[dict]] = {}
    for row in rows:
        agrupado.setdefault((row["braco"], row["seed"], row["faixa"]), []).append(
            _measures(row)
        )

    colapsado: dict[str, dict[tuple, float]] = {}
    for chave, pontos in agrupado.items():
        for metrica in METRICS:
            if metrica == "students":
                continue
            valor = _weighted(
                [p[metrica] for p in pontos],
                [p[WEIGHTS.get(metrica, "students")] for p in pontos],
            )
            if valor is not None:
                colapsado.setdefault(metrica, {})[chave] = valor

    ingressos = sorted({f for (_, _, f) in colapsado["satisfaction"]})
    paineis = []
    for metrica in ("satisfaction", "attendance", "fairness", "progress"):
        pontos = []
        for posicao, ingresso in enumerate(ingressos, start=1):
            valores = colapsado.get(metrica, {})
            base = [v for (b, _, f), v in valores.items() if b == BASE and f == ingresso]
            leilao = [
                v for (b, _, f), v in valores.items() if b != BASE and f == ingresso
            ]
            if base and leilao:
                media = sum(leilao) / len(leilao) - sum(base) / len(base)
                pontos.append((posicao, media))
        paineis.append(
            _panel(ROTULOS[metrica], "d̄", [_serie("diferença pareada", None, pontos)])
        )
    return {
        "titulo": "Diferença pareada por coorte observada",
        "x": "posição da coorte",
        "paineis": paineis,
    }


# --------------------------------------------------------------- ingresso

_INGRESSO = """
WITH ingresso AS (
  -- O CR de ingresso e o do fim do primeiro periodo, lido no inicio do
  -- segundo: no periodo de ingresso a coluna ainda vale zero.
  SELECT ap.simulacao_id, ap.aluno, ap.cr AS cr0
    FROM aluno_periodo ap
    JOIN aluno a ON a.simulacao_id = ap.simulacao_id AND a.aluno = ap.aluno
   WHERE a.medido = 1 AND ap.periodo = a.ingresso + 1
),
vida AS (
  SELECT ap.simulacao_id, ap.aluno, MAX(ap.progresso) AS progresso,
         SUM(ap.vagas) AS vagas
    FROM aluno_periodo ap
    JOIN aluno a ON a.simulacao_id = ap.simulacao_id AND a.aluno = ap.aluno
   WHERE a.medido = 1 GROUP BY ap.simulacao_id, ap.aluno
)
SELECT s.braco, CAST(i.cr0 * 4 AS INTEGER) AS faixa, AVG(i.cr0) AS x,
       AVG(a.cr_final) AS cr_final, AVG(v.progresso) AS progresso,
       AVG(a.concluiu_em IS NOT NULL) AS conclusao, AVG(v.vagas) AS vagas,
       COUNT(*) AS alunos
  FROM ingresso i
  JOIN vida v ON v.simulacao_id = i.simulacao_id AND v.aluno = i.aluno
  JOIN aluno a ON a.simulacao_id = i.simulacao_id AND a.aluno = i.aluno
  JOIN simulacao_valida s ON s.id = i.simulacao_id
 GROUP BY s.braco, faixa
HAVING alunos >= :minimo
 ORDER BY s.braco, faixa
"""


def entry_grade(connection: sqlite3.Connection) -> dict:
    """O destino do aluno por faixa de CR de ingresso.

    O CR de ingresso é anterior ao mecanismo e idêntico nos dois braços, de
    modo que cada par de pontos alinhado descreve as mesmas pessoas.
    """
    rows = connection.execute(_INGRESSO, {"minimo": 200}).fetchall()
    paineis = []
    for coluna, titulo, eixo in (
        ("cr_final", "CR ao fim da permanência", "CR"),
        ("conclusao", "Taxa de conclusão", "fração"),
        ("progresso", "Progresso ao fim da permanência", "ρ"),
        ("vagas", "Vagas obtidas na permanência", "vagas"),
    ):
        series = [
            _serie(braco, braco, pontos)
            for braco, pontos in sorted(_por_braco(rows, "x", coluna).items())
        ]
        paineis.append(_panel(titulo, eixo, series))
    return {
        "titulo": "Destino do aluno por CR de ingresso",
        "x": "CR de ingresso",
        "paineis": paineis,
    }


# ----------------------------------------------------------- seletividade

_SELETIVIDADE = """
WITH faixas AS (
  SELECT simulacao_id, aluno, ancora_seletividade,
         NTILE(:faixas) OVER (PARTITION BY simulacao_id
                              ORDER BY ancora_seletividade) AS faixa
    FROM aluno WHERE medido = 1
)
SELECT s.braco, f.faixa, AVG(f.ancora_seletividade) AS x,
       AVG(ap.reserva) AS reserva, AVG(ap.satisfacao) AS satisfacao,
       AVG(ap.vagas) AS vagas,
       AVG(CAST(ap.disciplinas_pedidas AS REAL)
           / NULLIF(ap.disciplinas_elegiveis, 0)) AS intensidade
  FROM aluno_periodo ap
  JOIN faixas f ON f.simulacao_id = ap.simulacao_id AND f.aluno = ap.aluno
  JOIN simulacao_valida s ON s.id = ap.simulacao_id
 GROUP BY s.braco, f.faixa
 ORDER BY s.braco, f.faixa
"""


def selectivity(connection: sqlite3.Connection, *, bins: int = 10) -> dict:
    """A satisfação e a demanda por faixa de seletividade.

    A seletividade é sorteada na inicialização e sai da mesma semente nos dois
    braços, de modo que a faixa reúne as mesmas pessoas dos dois lados.
    """
    bins = max(2, min(int(bins), 50))
    rows = connection.execute(_SELETIVIDADE, {"faixas": bins}).fetchall()
    paineis = []
    for coluna, titulo, eixo in (
        ("satisfacao", "Satisfação", "ψ̄"),
        ("intensidade", "Intensidade de demanda", "pedidas / elegíveis"),
        ("vagas", "Vagas obtidas no período", "vagas"),
        ("reserva", "Utilidade de reserva", "s"),
    ):
        series = [
            _serie(braco, braco, pontos)
            for braco, pontos in sorted(_por_braco(rows, "x", coluna).items())
        ]
        paineis.append(_panel(titulo, eixo, series))
    return {
        "titulo": "Satisfação por faixa de seletividade",
        "x": "âncora de seletividade",
        "paineis": paineis,
    }


# -------------------------------------------------------------- economia

_ECONOMIA = """
SELECT ap.periodo - a.ingresso + 1 AS x,
       AVG(ap.creditos_inicio)  AS estoque,
       AVG(ap.creditos_retorno) AS retorno,
       AVG(ap.creditos_gasto)   AS gasto
  FROM aluno_periodo ap
  JOIN simulacao_valida s ON s.id = ap.simulacao_id
  JOIN aluno a ON a.simulacao_id = ap.simulacao_id AND a.aluno = ap.aluno
 WHERE a.medido = 1 AND s.braco <> :base
 GROUP BY x ORDER BY x
"""

_PRECO = """
SELECT tp.periodo AS x,
       SUM(tp.preco_medio * tp.preenchidas) / SUM(tp.preenchidas) AS preco
  FROM turma_periodo tp
  JOIN simulacao_valida s ON s.id = tp.simulacao_id
  JOIN periodo p ON p.simulacao_id = tp.simulacao_id AND p.periodo = tp.periodo
 WHERE s.braco <> :base AND p.medido = 1 AND tp.preenchidas > 0
 GROUP BY x ORDER BY x
"""


def credit_economy(connection: sqlite3.Connection) -> dict:
    """O balanço de créditos do aluno e o preço da vaga, só no braço do leilão."""
    orcamento = connection.execute(_ECONOMIA, {"base": BASE}).fetchall()
    precos = connection.execute(_PRECO, {"base": BASE}).fetchall()
    return {
        "titulo": "A economia de créditos sob o leilão",
        "x": "idade do aluno",
        "paineis": [
            _panel(
                "Orçamento do aluno",
                "créditos",
                [
                    _serie(rotulo, None, [(r["x"], r[coluna]) for r in orcamento])
                    for coluna, rotulo in (
                        ("estoque", "estoque inicial"),
                        ("retorno", "retorno"),
                        ("gasto", "gasto"),
                    )
                ],
            ),
            _panel(
                "Preço médio da vaga (por período letivo)",
                "π",
                [_serie("preço", None, [(r["x"], r["preco"]) for r in precos])],
            ),
        ],
    }


# ---------------------------------------------------------------- vagas

_VAGAS = """
SELECT s.braco, ap.periodo - a.ingresso + 1 AS x,
       AVG(ap.vagas) AS vagas, AVG(ap.cr) AS cr,
       AVG(CAST(ap.disciplinas_pedidas AS REAL)
           / NULLIF(ap.disciplinas_elegiveis, 0)) AS intensidade
  FROM aluno_periodo ap
  JOIN simulacao_valida s ON s.id = ap.simulacao_id
  JOIN aluno a ON a.simulacao_id = ap.simulacao_id AND a.aluno = ap.aluno
 WHERE a.medido = 1
 GROUP BY s.braco, x ORDER BY s.braco, x
"""


def acquisition(connection: sqlite3.Connection) -> dict:
    """A trajetória de aquisição de vagas ao longo da idade do aluno."""
    rows = connection.execute(_VAGAS).fetchall()
    paineis = []
    for coluna, titulo, eixo in (
        ("vagas", "Vagas obtidas no período", "vagas"),
        ("cr", "CR médio", "CR"),
        ("intensidade", "Intensidade de demanda", "pedidas / elegíveis"),
    ):
        series = [
            _serie(braco, braco, pontos)
            for braco, pontos in sorted(_por_braco(rows, "x", coluna).items())
        ]
        paineis.append(_panel(titulo, eixo, series))
    return {
        "titulo": "Trajetória de aquisição de vagas",
        "x": "idade do aluno",
        "paineis": paineis,
    }


# ----------------------------------------------------------------- carga

_CARGA = """
SELECT s.braco, CAST(a.carga_aprovada / 10 AS INTEGER) * 10 AS x,
       COUNT(*) AS alunos
  FROM aluno a
  JOIN simulacao_valida s ON s.id = a.simulacao_id
 WHERE a.medido = 1
 GROUP BY s.braco, x ORDER BY s.braco, x
"""


def approved_load(connection: sqlite3.Connection) -> dict:
    """A distribuição da carga aprovada ao fim da permanência.

    É onde o déficit de conclusão aparece como forma, e não como média: o
    leilão concentra a coorte e a linha de base a espalha.
    """
    rows = connection.execute(_CARGA).fetchall()
    totais: dict[str, int] = {}
    for row in rows:
        totais[row["braco"]] = totais.get(row["braco"], 0) + row["alunos"]
    series: dict[str, list[tuple[float, float]]] = {}
    for row in rows:
        series.setdefault(row["braco"], []).append(
            (row["x"], row["alunos"] / totais[row["braco"]])
        )
    return {
        "titulo": "Carga aprovada ao fim da permanência",
        "x": "carga aprovada (h)",
        "paineis": [
            _panel(
                "Fração da coorte",
                "fração",
                [_serie(braco, braco, pontos) for braco, pontos in sorted(series.items())],
            )
        ],
    }


FIGURES: dict[str, Callable[[sqlite3.Connection], dict]] = {
    "coorte": cohort_difference,
    "ingresso": entry_grade,
    "seletividade": selectivity,
    "creditos": credit_economy,
    "aquisicao": acquisition,
    "carga": approved_load,
}
"""As figuras que a tela pode pedir pelo nome."""


def figure(connection: sqlite3.Connection, *, name: str) -> dict:
    if name not in FIGURES:
        raise ValueError(f"figura desconhecida: {name!r}")
    return {"figura": name, **FIGURES[name](connection)}
