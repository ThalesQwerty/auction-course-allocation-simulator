"""Rodar uma comparação dentro do banco, de ponta a ponta."""
from __future__ import annotations

import json

import pytest

from disciplines import disciplines_from_predecessors
from profiles import single_axis
from leilao.config import SimulationConfig
from leilao.steps import total_steps
from leilao.store import (
    create_comparison,
    open_store,
    pause_comparison,
    progress_of,
    run_into_store,
)

GRADE = disciplines_from_predecessors(
    ("D1", 12, 60),
    ("D2", 12, 60),
    ("D3", 12, 60, ("D1",)),
    ("D4", 12, 60, ("D2",)),
)

WORKLOAD = 180

ARMS = ("ranking_greedy", "credits_return")


def make_config(**overrides) -> SimulationConfig:
    base = dict(
        disciplines=GRADE,
        periods=7,
        measured_cohorts=1,
        max_residence=4,
        students_per_entry_class=3,
        rounds=2,
        max_hours=WORKLOAD,
        elective_hours=0,
        **single_axis(WORKLOAD),
        seed=1,
    )
    return SimulationConfig(**{**base, **overrides})


@pytest.fixture
def ready(tmp_path):
    """Um banco com uma comparação de 2 seeds × 2 braços, nada rodado."""
    config = make_config()
    bank = tmp_path / "leilao.db"
    connection = open_store(bank)
    comparison = create_comparison(
        connection,
        config=config,
        scenario=json.dumps({"runs": 2}),
        seeds=2,
        arms=ARMS,
    )
    yield connection, comparison, config, bank
    connection.close()


def test_the_steps_given_add_up_to_the_ceiling_computed_at_creation(ready):
    """O andamento fecha em 100%: o teto sai da criação e a execução o alcança,
    ainda que períodos tenham fechado antes do teto de rodadas."""
    connection, _, config, bank = ready

    teto = connection.execute("SELECT etapas_total FROM experimento").fetchone()
    assert teto["etapas_total"] == total_steps(config, seeds=2, arms=len(ARMS))

    run_into_store(connection, config=config, bank=bank)

    dadas = connection.execute("SELECT SUM(etapas) AS etapas FROM simulacao").fetchone()
    assert dadas["etapas"] == teto["etapas_total"]


def test_running_empties_the_queue_and_closes_the_comparison(ready):
    connection, comparison, config, bank = ready

    vistas = []
    andamento = run_into_store(
        connection,
        config=config,
        bank=bank,
        on_done=lambda claim, _: vistas.append((claim.arm, claim.seed)),
    )

    assert andamento.concluida == 4
    assert andamento.falhou == 0
    assert andamento.done
    assert sorted(vistas) == [(arm, seed) for arm in sorted(ARMS) for seed in (1, 2)]

    linha = connection.execute(
        "SELECT estado, terminada_em, duracao_ms FROM experimento"
    ).fetchone()
    assert linha["estado"] == "concluida"
    assert linha["terminada_em"] is not None
    assert linha["duracao_ms"] > 0

    for simulacao in connection.execute(
        "SELECT * FROM simulacao"
    ):
        assert simulacao["estado"] == "concluida"
        assert simulacao["dono"] is None
        assert simulacao["periodos"] == config.periods
        assert simulacao["duracao_ms"] >= 0


def test_the_rows_reproduce_what_the_engine_measured(ready):
    """O banco tem de dizer o mesmo que o motor diria: é o que torna a consulta
    substituta legítima do `summarize`."""
    from leilao.comparison import ARM_BY_KEY, arm_config
    from leilao.simulation import run_simulation

    connection, comparison, config, bank = ready
    run_into_store(connection, config=config, bank=bank)

    for arm in ARMS:
        result = run_simulation(
            arm_config(config, arm=ARM_BY_KEY[arm], seed=1), histories="medidos"
        )
        simulacao = connection.execute(
            "SELECT id FROM simulacao WHERE braco = ? AND seed = 1", (arm,),
        ).fetchone()["id"]

        esperado = {
            (point.student_id, point.period): point
            for period in result.observed
            for point in period.points
        }
        linhas = connection.execute(
            "SELECT * FROM aluno_periodo WHERE simulacao_id = ?", (simulacao,)
        ).fetchall()
        assert len(linhas) == len(esperado) > 0

        for linha in linhas:
            point = esperado[(linha["aluno"], linha["periodo"])]
            assert linha["cr"] == pytest.approx(point.grade_average)
            assert linha["satisfacao"] == pytest.approx(point.satisfaction)
            assert linha["reserva"] == pytest.approx(point.reserve)
            assert linha["progresso"] == pytest.approx(point.progress)
            assert linha["vagas"] == point.won
            if point.attendance is None:
                assert linha["aproveitamento"] is None
            else:
                assert linha["aproveitamento"] == pytest.approx(point.attendance)


def test_only_the_measured_cohort_has_a_script(ready):
    connection, comparison, config, bank = ready
    run_into_store(connection, config=config, bank=bank)

    alunos = connection.execute(
        "SELECT medido, COUNT(*) AS quantos FROM aluno"
        " WHERE simulacao_id = (SELECT MIN(id) FROM simulacao)"
        " GROUP BY medido"
    ).fetchall()
    por_flag = {linha["medido"]: linha["quantos"] for linha in alunos}
    assert por_flag[0] > 0, "a demanda de fundo tem de estar lá para a flag significar algo"
    assert por_flag[1] > 0

    fora = connection.execute(
        "SELECT COUNT(*) FROM aluno_periodo ap"
        "  JOIN aluno a ON a.simulacao_id = ap.simulacao_id AND a.aluno = ap.aluno"
        " WHERE a.medido = 0",
    ).fetchone()[0]
    assert fora == 0, "só a coorte medida tem linha de período"


def test_every_request_row_points_at_a_class_of_the_offer(ready):
    connection, comparison, config, bank = ready
    run_into_store(connection, config=config, bank=bank)

    orfas = connection.execute(
        "SELECT COUNT(*) FROM solicitacao s"
        "  JOIN simulacao m ON m.id = s.simulacao_id"
        "  LEFT JOIN turma t ON t.turma = s.turma"
        " WHERE t.turma IS NULL"
    ).fetchone()[0]
    assert orfas == 0

    assert (
        connection.execute("SELECT COUNT(*) FROM solicitacao").fetchone()[0] > 0
    )


def test_pausing_stops_at_the_boundary_and_running_again_resumes(ready):
    connection, comparison, config, bank = ready

    def pausar(claim, andamento):
        if andamento.concluida == 1:
            pause_comparison(connection)

    primeiro = run_into_store(
        connection, config=config, bank=bank, on_done=pausar
    )
    assert primeiro.concluida == 2, "a pausa fecha a seed nos dois braços"
    assert primeiro.pendente == 2
    assert not primeiro.done
    assert (
        connection.execute(
            "SELECT estado FROM experimento"
        ).fetchone()["estado"]
        == "pausada"
    )

    segundo = run_into_store(connection, config=config, bank=bank)
    assert segundo.done
    assert segundo.concluida == 4


def test_an_interrupted_simulation_is_redone_without_duplicating_rows(ready):
    """A retomada apaga as linhas parciais antes de refazer, senão a chave
    primária recusaria o INSERT da segunda tentativa."""
    connection, comparison, config, bank = ready

    def derrubar(claim, andamento):
        if andamento.concluida == 1:
            connection.execute(
                "UPDATE simulacao SET estado = 'rodando', dono = 'outro-processo'"
                " WHERE id = ?",
                (claim.simulation_id,),
            )
            pause_comparison(connection)

    run_into_store(
        connection, config=config, bank=bank, on_done=derrubar
    )
    andamento = run_into_store(connection, config=config, bank=bank)

    assert andamento.done
    assert andamento.concluida == 4
    assert (
        connection.execute(
            "SELECT MAX(tentativas) FROM simulacao"
        ).fetchone()[0]
        == 1
    )
    duplicadas = connection.execute(
        "SELECT COUNT(*) FROM ("
        "  SELECT simulacao_id, aluno, periodo FROM aluno_periodo"
        "   GROUP BY simulacao_id, aluno, periodo HAVING COUNT(*) > 1)"
    ).fetchone()[0]
    assert duplicadas == 0


def test_the_offer_of_each_period_is_recorded(ready):
    """A turma por período é o ambiente que a demanda de fundo produziu."""
    connection, comparison, config, bank = ready
    run_into_store(connection, config=config, bank=bank)

    linhas = connection.execute(
        "SELECT tp.*, m.braco FROM turma_periodo tp"
        "  JOIN simulacao m ON m.id = tp.simulacao_id"
    ).fetchall()
    assert linhas

    for linha in linhas:
        assert linha["concedidas"] <= linha["preenchidas"] <= linha["vagas"]
        assert linha["aprovacoes"] <= linha["preenchidas"]
        assert linha["exclusoes"] <= linha["preenchidas"]
        if linha["braco"] == "ranking_greedy":
            assert linha["preco_medio"] is None, "sem moeda não há preço"

    orfas = connection.execute(
        "SELECT COUNT(*) FROM turma_periodo tp"
        "  JOIN simulacao m ON m.id = tp.simulacao_id"
        "  LEFT JOIN turma t ON t.turma = tp.turma"
        " WHERE t.turma IS NULL"
    ).fetchone()[0]
    assert orfas == 0


def test_handing_each_period_over_means_nothing_is_accumulated():
    """É o ganho que a escrita incremental compra: o que crescia era a lista de
    relatórios e o histórico de todo aluno, e os dois param de existir."""
    from leilao.simulation import run_simulation

    config = make_config()
    guardados = []
    enxuto = run_simulation(
        config, histories="medidos", on_period=guardados.append
    )

    assert enxuto.periods == [], "o relatório de período não fica"
    assert enxuto.histories == [], "o histórico não fica"
    assert len(guardados) == config.periods, "cada período foi entregue uma vez"
    assert enxuto.students, "o resumo por aluno continua saindo"

    cheio = run_simulation(config, histories="medidos")
    assert [s.grade_average for s in cheio.students] == [
        s.grade_average for s in enxuto.students
    ], "entregar o período não muda o que a simulação faz"


def test_the_demand_band_follows_the_student_lifetime_mean(tmp_path):
    """A faixa da intensidade de demanda não é a do período: é a média dos
    períodos do aluno, e por isso ele não troca de faixa ao longo da série."""
    from leilao.store.views import band_series

    config = make_config(
        selectivity_mean=0.7, selectivity_fluctuation=0.3, students_per_entry_class=6
    )
    bank = tmp_path / "uma.db"
    connection = open_store(bank)
    create_comparison(
        connection,
        config=config,
        scenario=json.dumps({"runs": 1}),
        seeds=1,
        arms=ARMS,
    )
    run_into_store(connection, config=config, bank=bank)

    medias = {
        (linha["simulacao_id"], linha["aluno"]): linha["media"]
        for linha in connection.execute(
            "SELECT simulacao_id, aluno,"
            "       AVG(CAST(disciplinas_pedidas AS REAL) / disciplinas_elegiveis)"
            "         AS media"
            "  FROM aluno_periodo WHERE disciplinas_elegiveis > 0"
            "  GROUP BY simulacao_id, aluno"
        )
    }
    cortes = (round(sorted(medias.values())[len(medias) // 2], 2),)
    serie = band_series(
        connection, axis="demand", cuts=cortes, low=0.0, high=1.0, decimals=2
    )
    nomes = serie["groups"]

    primeiro = connection.execute(
        "SELECT MIN(periodo) FROM periodo WHERE medido = 1"
    ).fetchone()[0]
    esperado: dict[tuple[str, str, int], int] = {}
    for linha in connection.execute(
        "SELECT m.braco, ap.simulacao_id, ap.aluno, ap.periodo"
        "  FROM aluno_periodo ap JOIN simulacao m ON m.id = ap.simulacao_id"
    ):
        media = medias[(linha["simulacao_id"], linha["aluno"])]
        faixa = nomes[sum(1 for corte in cortes if media >= corte)]
        chave = (linha["braco"], faixa, linha["periodo"] - primeiro + 1)
        esperado[chave] = esperado.get(chave, 0) + 1

    assert len({faixa for _, faixa, _ in esperado}) > 1, (
        "o cenário tem de povoar mais de uma faixa, senão nada se afere"
    )
    atravessa = connection.execute(
        "SELECT COUNT(*) FROM ("
        "  SELECT simulacao_id, aluno FROM aluno_periodo"
        "   WHERE disciplinas_elegiveis > 0"
        "   GROUP BY simulacao_id, aluno"
        "  HAVING MIN(CAST(disciplinas_pedidas AS REAL) / disciplinas_elegiveis) < ?"
        "     AND MAX(CAST(disciplinas_pedidas AS REAL) / disciplinas_elegiveis) >= ?)",
        (cortes[0], cortes[0]),
    ).fetchone()[0]
    assert atravessa, "o corte por período tem de mover alguém, senão dá no mesmo"

    for braco, grupos in serie["arms"].items():
        for grupo in grupos:
            for periodo, quartis in zip(grupo["x"], grupo["values"]["students"]):
                # A faixa sobrevive ao último matriculado dela: o concluinte
                # continua no progresso, e ali não há aluno a contar.
                assert quartis[1] == esperado.get((braco, grupo["group"], periodo), 0)
    connection.close()


def test_the_progress_also_measures_the_observed_who_graduated(ready):
    """O progresso corre sobre os observados matriculados e sobre os observados
    que já concluíram, que entram com 1. O jubilado fica de fora, e não muda
    nada: ele sai na última idade medida.
    """
    import numpy as np

    from leilao.store.views import band_series

    connection, _, config, bank = ready
    run_into_store(connection, config=config, bank=bank)

    ativos: dict[tuple, list[float]] = {}
    for linha in connection.execute(
        "SELECT m.braco, m.seed, ap.periodo - a.ingresso + 1 AS idade, ap.progresso"
        "  FROM aluno_periodo ap"
        "  JOIN simulacao m ON m.id = ap.simulacao_id"
        "  JOIN aluno a ON a.simulacao_id = ap.simulacao_id AND a.aluno = ap.aluno"
    ):
        ativos.setdefault(
            (linha["braco"], linha["seed"], linha["idade"]), []
        ).append(linha["progresso"])

    concluintes: dict[tuple, list[int]] = {}
    for linha in connection.execute(
        "SELECT m.braco, m.seed, a.concluiu_em - a.ingresso + 1 AS idade"
        "  FROM aluno a JOIN simulacao m ON m.id = a.simulacao_id"
        " WHERE a.medido = 1 AND a.concluiu_em IS NOT NULL"
    ):
        concluintes.setdefault((linha["braco"], linha["seed"]), []).append(
            linha["idade"]
        )

    fim = max(idade for _, _, idade in ativos)
    assert any(
        idade < fim for idades in concluintes.values() for idade in idades
    ), "ninguém concluiu antes do fim, e aí a regra não se exerce"

    serie = band_series(connection)
    for braco, grupos in serie["arms"].items():
        (grupo,) = grupos
        for idade, quartis in zip(grupo["x"], grupo["values"]["progress"]):
            por_seed = []
            for seed in (1, 2):
                formados = [
                    1.0
                    for quando in concluintes.get((braco, seed), ())
                    if quando < idade
                ]
                presentes = ativos[(braco, seed, idade)]
                assert len(presentes) + len(formados) == config.students_per_period
                por_seed.append(float(np.mean(presentes + formados)))
            assert quartis[1] == pytest.approx(
                round(float(np.percentile(por_seed, 50)), 4)
            )


def test_a_cut_belongs_to_the_band_it_opens():
    """Com cortes 5 e 7, um CR exatamente 7 está em "7–10": a comparação é
    estrita à esquerda, e o corte abre a faixa de cima."""
    import sqlite3

    from leilao.store.views import _band_names, _band_sql

    sql = _band_sql("grade_average", (5.0, 7.0))
    memoria = sqlite3.connect(":memory:")
    for cr, faixa in ((4.9, 0), (5.0, 1), (6.9, 1), (7.0, 2)):
        lida = memoria.execute(
            f"SELECT {sql} FROM (SELECT :v AS cr) AS base",
            {"v": cr, "c0": 5.0, "c1": 7.0},
        ).fetchone()[0]
        assert lida == faixa, cr
    assert _band_names((5.0, 7.0), 0.0, 10.0, 1) == ["0–5", "5–7", "7–10"]
    memoria.close()


def test_the_sql_bands_match_a_reference_built_from_the_raw_rows(tmp_path):
    """A faixa é conta da tela de resultados, feita em SQL sobre as linhas
    cruas que o motor gravou. Esta é a referência independente: refaz, em
    Python e linha a linha, cada grandeza de cada faixa de CR em cada idade, e
    a consulta tem de bater com ela. Inclui a rodada média, que é média por
    vaga concedida e por isso pondera cada linha pelas vagas que o aluno
    obteve naquele período, e o progresso, que conta também o observado que já
    concluiu, na faixa do CR final dele.
    """
    from collections import defaultdict

    from leilao.store.views import band_series

    config = make_config(students_per_entry_class=6)
    bank = tmp_path / "faixas.db"
    connection = open_store(bank)
    create_comparison(
        connection,
        config=config,
        scenario=json.dumps({"runs": 1}),
        seeds=1,
        arms=ARMS,
    )
    run_into_store(connection, config=config, bank=bank)

    linhas = connection.execute(
        "SELECT m.braco, ap.periodo - a.ingresso + 1 AS idade, ap.cr,"
        "       ap.satisfacao, ap.aproveitamento, ap.progresso,"
        "       ap.rodada_media, ap.vagas"
        "  FROM aluno_periodo ap"
        "  JOIN simulacao m ON m.id = ap.simulacao_id"
        "  JOIN aluno a ON a.simulacao_id = ap.simulacao_id AND a.aluno = ap.aluno"
    ).fetchall()
    crs = sorted(linha["cr"] for linha in linhas)
    # Os tercis nao servem de corte direto: o CR do periodo de ingresso vale 0 em
    # toda linha de idade 1, e quando essa massa passa de um terco o tercil cai
    # sobre o minimo e a primeira faixa nasce vazia. Os cortes saem dos valores
    # distintos, que e o que garante as tres faixas povoadas.
    distintos = sorted({round(cr, 1) for cr in crs})
    assert len(distintos) >= 3, "o cenario tem de espalhar o CR"
    cortes = (distintos[1], distintos[1 + len(distintos) // 2])
    assert cortes[0] < cortes[1], "o cenário tem de espalhar o CR"

    def faixa(cr: float) -> int:
        return sum(1 for corte in cortes if cr >= corte)

    grupos: dict[tuple[str, int, int], list] = defaultdict(list)
    for linha in linhas:
        grupos[(linha["braco"], faixa(linha["cr"]), linha["idade"])].append(linha)

    limite = {
        linha["braco"]: linha["idade"]
        for linha in connection.execute(
            "SELECT m.braco,"
            "       MAX(COALESCE(a.concluiu_em, a.jubilou_em, fim.periodo)"
            "           - a.ingresso + 1) AS idade"
            "  FROM aluno a"
            "  JOIN simulacao m ON m.id = a.simulacao_id"
            "  JOIN (SELECT simulacao_id, MAX(periodo) AS periodo"
            "          FROM periodo GROUP BY simulacao_id) fim"
            "    ON fim.simulacao_id = a.simulacao_id"
            " WHERE a.medido = 1 GROUP BY m.braco"
        )
    }
    formados: dict[tuple[str, int, int], int] = defaultdict(int)
    for linha in connection.execute(
        "SELECT m.braco, a.cr_final, a.concluiu_em - a.ingresso + 1 AS idade"
        "  FROM aluno a JOIN simulacao m ON m.id = a.simulacao_id"
        " WHERE a.medido = 1 AND a.concluiu_em IS NOT NULL"
    ):
        for idade in range(linha["idade"] + 1, limite[linha["braco"]] + 1):
            formados[(linha["braco"], faixa(linha["cr_final"]), idade)] += 1

    def referencia(chave) -> dict:
        grupo = grupos.get(chave, [])
        n = len(grupo)
        satisfacoes = [linha["satisfacao"] for linha in grupo]
        soma, quadrados = sum(satisfacoes), sum(v * v for v in satisfacoes)
        frequencias = [
            linha["aproveitamento"]
            for linha in grupo
            if linha["aproveitamento"] is not None
        ]
        pesadas = [
            (linha["rodada_media"], linha["vagas"])
            for linha in grupo
            if linha["rodada_media"] is not None
        ]
        vagas = sum(peso for _, peso in pesadas)
        concluidos = formados.get(chave, 0)
        return {
            "students": float(n),
            "satisfaction": soma / n if n else None,
            "fairness": (
                (min(1.0, soma**2 / (n * quadrados)) if quadrados else 0.0)
                if n
                else None
            ),
            "attendance": (
                sum(frequencias) / len(frequencias) if frequencias else None
            ),
            "mean_round": (
                sum(rodada * peso for rodada, peso in pesadas) / vagas
                if vagas
                else None
            ),
            "progress": (
                sum(linha["progresso"] for linha in grupo) + concluidos
            )
            / (n + concluidos),
        }

    serie = band_series(
        connection, axis="grade_average", cuts=cortes, low=0.0, high=10.0, decimals=1
    )
    nomes = serie["groups"]
    assert len(nomes) == 3

    esperadas = set(grupos) | set(formados)
    vistas = set()
    for braco, por_faixa in serie["arms"].items():
        for grupo in por_faixa:
            indice = nomes.index(grupo["group"])
            for posicao, idade in enumerate(grupo["x"]):
                chave = (braco, indice, idade)
                vistas.add(chave)
                esperado = referencia(chave)
                for metrica, valor in esperado.items():
                    quartis = grupo["values"][metrica][posicao]
                    if valor is None:
                        assert quartis is None, (chave, metrica)
                        continue
                    assert quartis[0] == quartis[1] == quartis[2], "uma seed só"
                    assert quartis[1] == pytest.approx(valor, abs=6e-5), (
                        chave,
                        metrica,
                    )

    assert vistas == esperadas, "nenhuma faixa sobra nem falta"
    assert len({indice for _, indice, _ in vistas}) == 3, "as três faixas povoadas"
    assert any(
        referencia(chave)["mean_round"] is not None
        and any(
            linha["vagas"] > 1 and linha["rodada_media"] is not None
            for linha in grupos.get(chave, [])
        )
        for chave in vistas
    ), "alguém ganhou mais de uma vaga, senão o peso não se exerce"
    connection.close()


def test_the_indexes_and_the_histories_come_from_the_bank(ready):
    """As quatro consultas são leitura, não simulação.

    O que o banco não tem fica declarado aqui: só a coorte medida tem roteiro,
    e dela só a turma que ela moveu — a elegível e não pedida não virou linha.
    Por isso o histórico corta o período sem solicitação em vez de desenhá-lo
    vazio.
    """
    from leilao.store.queries import (
        SemSimulacao,
        discipline_index,
        discipline_trace,
        simulation_of,
        student_index,
        student_trace,
    )

    connection, _, config, bank = ready
    run_into_store(connection, config=config, bank=bank)

    simulacao = simulation_of(connection, arm=ARMS[0], seed=1)
    with pytest.raises(SemSimulacao):
        simulation_of(connection, arm=ARMS[0], seed=99)

    medida = {
        linha["aluno"]
        for linha in connection.execute(
            "SELECT aluno FROM aluno WHERE simulacao_id = ? AND medido = 1",
            (simulacao,),
        )
    }
    indice = student_index(connection, simulation_id=simulacao)
    assert {linha["aluno"] for linha in indice["alunos"]} == medida
    assert indice["carga_obrigatoria"] == sum(
        d.hours for d in config.disciplines if not d.elective
    )
    assert all(linha["nome"] for linha in indice["alunos"])
    assert all(
        linha["saida"] in ("formado", "jubilado") for linha in indice["alunos"]
    ), "o horizonte só acaba quando o último da coorte sai: não há 'em curso'"
    assert all(
        linha["intensidade"] is None or 0.0 <= linha["intensidade"] <= 1.0
        for linha in indice["alunos"]
    )

    oferta = discipline_index(connection, simulation_id=simulacao)
    assert [linha["disciplina"] for linha in oferta["disciplinas"]] == [
        d.name for d in config.disciplines
    ]
    assert sum(linha["turmas"] for linha in oferta["disciplinas"]) == len(
        config.seats_by_class()
    )

    aluno = sorted(medida)[0]
    roteiro = student_trace(connection, simulation_id=simulacao, student=aluno)
    assert roteiro["aluno"]["aluno"] == aluno
    assert roteiro["periodos"], "o aluno medido pediu algo em algum período"
    assert all(periodo["solicitacoes"] for periodo in roteiro["periodos"]), (
        "período sem solicitação não vira card"
    )
    linhas = sum(len(periodo["solicitacoes"]) for periodo in roteiro["periodos"])
    assert linhas == connection.execute(
        "SELECT COUNT(*) FROM solicitacao WHERE simulacao_id = ? AND aluno = ?",
        (simulacao, aluno),
    ).fetchone()[0]

    disciplina = config.disciplines[0].name
    historia = discipline_trace(
        connection, simulation_id=simulacao, discipline=disciplina
    )
    assert historia["disciplina"]["disciplina"] == disciplina
    assert historia["turmas"], "a disciplina traz as turmas dela"
    assert historia["periodos"]
    for periodo in historia["periodos"]:
        assert periodo["solicitacoes"], "período sem solicitação não vira card"
        assert periodo["turmas"]
        assert periodo["resumo"]["vagas"] == sum(
            turma["vagas"] for turma in periodo["turmas"]
        )


def test_a_timed_out_allocation_marks_the_simulation_and_the_queue_goes_on(
    ready, monkeypatch
):
    """O ponto do teto é a simulação travada não segurar a fila: ela fica com
    estado próprio, a fila continua, e a seed sai do resultado nos dois braços.
    """
    from leilao import auction
    from leilao.wdp_solver import AllocationTimeout

    connection, _, config, bank = ready

    def estoura(problem, **kwargs):
        raise AllocationTimeout("alocação não resolvida em 900 s")

    monkeypatch.setattr(auction, "solve_wdp", estoura)

    andamento = run_into_store(connection, config=config, bank=bank)

    assert andamento.estourou == 2
    assert andamento.concluida == 2
    assert andamento.falhou == 0
    assert andamento.done

    estados = {
        (row["braco"], row["seed"]): row["estado"]
        for row in connection.execute("SELECT braco, seed, estado FROM simulacao")
    }
    assert estados[("credits_return", 1)] == "estourou"
    assert estados[("credits_return", 2)] == "estourou"
    assert estados[("ranking_greedy", 1)] == "concluida"

    erro = connection.execute(
        "SELECT erro FROM simulacao WHERE braco = 'credits_return' AND seed = 1"
    ).fetchone()
    assert "900 s" in erro["erro"]

    assert connection.execute("SELECT estado FROM experimento").fetchone()[
        "estado"
    ] == "concluida"
    assert connection.execute(
        "SELECT COUNT(*) AS quantas FROM simulacao_valida"
    ).fetchone()["quantas"] == 0
