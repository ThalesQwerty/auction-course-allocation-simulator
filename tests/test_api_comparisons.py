"""As rotas das comparações: um banco por comparação, endereçadas pelo nome."""
from __future__ import annotations

import json
import logging
import sys

import pytest
from fastapi.testclient import TestClient

from leilao.api.main import app
from test_api import COMPARE_SCENARIO


@pytest.fixture(autouse=True)
def banks(tmp_path, monkeypatch):
    monkeypatch.setenv("LEILAO_RESULTS_DIR", str(tmp_path / "resultados"))
    return tmp_path / "resultados"


@pytest.fixture
def client():
    return TestClient(app)


def create(client, runs: int = 2, **overrides):
    response = client.post(
        "/experimentos", json={**COMPARE_SCENARIO, "runs": runs, **overrides}
    )
    assert response.status_code == 201, response.text[:400]
    return response.json()


def rodar(nome: str):
    """Roda o banco neste processo, que é o que o escalonador faria num filho.

    A rota `rodar` só enfileira: quem lança o processo é o escalonador, e ele
    não cabe num teste de rota.
    """
    from leilao.api.comparisons import bank_path
    from leilao.api.schemas import CompareRequest
    from leilao.api.service import build_config
    from leilao.store import queries, run_into_store, store

    bank = bank_path(nome)
    with store(bank, create=False) as connection:
        head = queries.comparison_head(connection)
        config = build_config(CompareRequest(**json.loads(head.cenario)))
        return run_into_store(connection, config=config, bank=bank)


def test_the_polling_route_is_the_only_one_the_access_log_drops():
    """A tela repete essa consulta a cada 5 s, e uma linha por consulta afogaria
    no terminal o progresso que o motor imprime."""
    from leilao.api.main import QuietPolling

    filtro = QuietPolling()

    def linha(metodo: str, caminho: str) -> logging.LogRecord:
        return logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            '%s - "%s %s HTTP/%s" %d',
            ("127.0.0.1:1", metodo, caminho, "1.1", 200),
            None,
        )

    assert not filtro.filter(linha("GET", "/experimentos/experimento-1"))
    assert filtro.filter(linha("GET", "/experimentos/experimento-1/series"))
    assert filtro.filter(linha("GET", "/experimentos"))
    assert filtro.filter(linha("POST", "/experimentos/experimento-1"))
    assert filtro.filter(linha("DELETE", "/experimentos/experimento-1"))


def test_creating_lays_the_queue_without_running_anything(client):
    criada = create(client)
    assert criada["estado"] == "pendente"
    assert criada["pendentes"] == 4
    assert criada["concluidas"] == 0
    assert criada["iniciada_em"] is None
    assert {s["estado"] for s in criada["simulacoes"]} == {"pendente"}


def test_each_comparison_gets_its_own_file(client, banks):
    """Apagar é `unlink` e arquivar é guardar um arquivo."""
    primeira = create(client, runs=1)
    segunda = create(client, runs=2)
    assert primeira["nome"] != segunda["nome"]

    lista = client.get("/experimentos").json()
    assert {row["nome"] for row in lista} == {primeira["nome"], segunda["nome"]}
    assert len(list(banks.glob("experimento-*.db"))) == 2, "um arquivo por experimento"


def test_running_only_enqueues(client):
    """`rodar` não roda: põe na fila, e o escalonador lança um processo por vez."""
    nome = create(client)["nome"]
    assert client.post(f"/experimentos/{nome}/rodar").status_code == 202

    enfileirada = client.get(f"/experimentos/{nome}").json()
    assert enfileirada["estado"] == "pendente"
    assert enfileirada["fila_em"] is not None


def test_running_empties_the_queue(client):
    nome = create(client)["nome"]
    rodar(nome)

    estado = client.get(f"/experimentos/{nome}").json()
    assert estado["estado"] == "concluida"
    assert (estado["concluidas"], estado["falhas"]) == (4, 0)
    assert estado["duracao_ms"] > 0
    assert all(s["periodos_gravados"] > 0 for s in estado["simulacoes"])


def test_the_result_is_the_head_the_screen_opens_with(client):
    """A tela abre com o cabeçalho: dele saem o cenário, as seeds e os braços."""
    criada = create(client, runs=2)
    nome = criada["nome"]
    resultado = client.get(f"/experimentos/{nome}/resultado").json()

    assert resultado["nome"] == nome
    assert resultado["seeds"] == 2
    assert resultado["bracos"] == criada["bracos"]
    assert json.loads(resultado["cenario"])["runs"] == 2
    assert set(resultado) | {"simulacoes"} == set(criada)


def test_the_series_comes_reduced_from_the_api(client):
    """A tela não transforma: a consulta já devolve mediana e interquartil."""
    nome = create(client, runs=3)["nome"]
    rodar(nome)

    geral = client.get(f"/experimentos/{nome}/series").json()
    assert geral["axis"] == "overall"
    assert geral["groups"] == ["overall"]
    assert set(geral["arms"]) == {"ranking_greedy", "credits_return"}

    for grupos in geral["arms"].values():
        grupo = grupos[0]
        assert grupo["x"], "os períodos medidos"
        assert grupo["n"] == [3] * len(grupo["x"]), "as três seeds daquele braço"
        for faixa in grupo["values"]["satisfaction"]:
            assert faixa is None or faixa[0] <= faixa[1] <= faixa[2]
        assert any(grupo["values"]["fairness"])


def test_the_bands_are_cut_in_sql_with_the_asked_cuts(client):
    nome = create(client, runs=2)["nome"]
    rodar(nome)

    recorte = client.get(
        f"/experimentos/{nome}/series?eixo=grade_average&cortes=5,7"
    ).json()
    assert recorte["groups"] == ["0–5", "5–7", "7–10"]
    assert recorte["arms"], "cada braço com os seus grupos"

    outro = client.get(
        f"/experimentos/{nome}/series?eixo=grade_average&cortes=3.5,5,6.5,8"
    ).json()
    assert outro["groups"] == ["0–3,5", "3,5–5", "5–6,5", "6,5–8", "8–10"]


def test_the_curve_shares_its_x_between_the_arms(client):
    """As bordas saem dos quantis dos dois braços juntos: sem isso as linhas
    não se comparam ponto a ponto."""
    nome = create(client, runs=3)["nome"]
    rodar(nome)

    curva = client.get(f"/experimentos/{nome}/curva?eixo=grade_average&pontos=4").json()
    assert curva["axis"] == "grade_average"
    posicoes = {
        braco: [ponto["x"] for ponto in metricas["satisfaction"]]
        for braco, metricas in curva["arms"].items()
    }
    assert len(posicoes) == 2
    assert len(set(map(tuple, posicoes.values()))) == 1, posicoes
    for metricas in curva["arms"].values():
        assert set(metricas) == {
            "satisfaction",
            "attendance",
            "progress",
            "mean_round",
        }
        for ponto in metricas["satisfaction"]:
            assert ponto["q1"] <= ponto["median"] <= ponto["q3"]
            assert ponto["n"] >= 1


def test_the_history_is_a_query_and_not_a_rerun(client):
    """O histórico sai do banco. Nada de reconstruir o cenário: um cenário
    gravado que a validação de hoje recusaria ainda assim tem o que mostrar.

    São quatro consultas estreitas, e não uma simulação inteira: o índice não
    carrega roteiro, e o roteiro não carrega os outros alunos.
    """
    nome = create(client)["nome"]
    rodar(nome)
    sufixo = "braco=ranking_greedy&seed=1"

    alunos = client.get(f"/experimentos/{nome}/traco/alunos?{sufixo}")
    assert alunos.status_code == 200, alunos.text[:400]
    indice = alunos.json()
    assert indice["braco"] == "ranking_greedy" and indice["seed"] == 1
    assert indice["alunos"] and indice["carga_obrigatoria"] > 0
    assert all(linha["nome"] for linha in indice["alunos"])
    assert all(
        linha["saida"] in ("formado", "jubilado") for linha in indice["alunos"]
    )

    oferta = client.get(f"/experimentos/{nome}/traco/disciplinas?{sufixo}").json()
    assert oferta["disciplinas"]

    aluno = indice["alunos"][0]["aluno"]
    roteiro = client.get(f"/experimentos/{nome}/traco/aluno/{aluno}?{sufixo}").json()
    assert roteiro["aluno"]["aluno"] == aluno
    assert all(periodo["solicitacoes"] for periodo in roteiro["periodos"])

    disciplina = oferta["disciplinas"][0]["disciplina"]
    historia = client.get(
        f"/experimentos/{nome}/traco/disciplina/{disciplina}?{sufixo}"
    ).json()
    assert historia["disciplina"]["disciplina"] == disciplina
    assert all(periodo["solicitacoes"] for periodo in historia["periodos"])

    vazio = client.get(f"/experimentos/{nome}/traco/alunos?braco=ranking_greedy&seed=99")
    assert vazio.status_code == 404


def test_the_boxes_come_ready_with_the_pairing(client):
    nome = create(client, runs=3)["nome"]
    rodar(nome)

    caixas = client.get(f"/experimentos/{nome}/caixas").json()
    assert caixas["baseline"] == "ranking_greedy"
    assert len(caixas["seeds"]) == 6, "uma linha por (braço, seed)"

    for braco, metricas in caixas["arms"].items():
        caixa = metricas["satisfaction"]
        assert (
            caixa["min"] <= caixa["q1"] <= caixa["median"] <= caixa["q3"] <= caixa["max"]
        )
        assert caixa["n"] == 3
        assert caixa["paired"]["comparable"] == 3
        assert 0 <= caixa["paired"]["up"] <= 3
        if braco == caixas["baseline"]:
            assert caixa["paired"]["up"] == 0, "ninguém supera a si mesmo"


def test_the_graduation_fraction_never_passes_one(client):
    """`periodo.concluiram` conta toda coorte; a fração só olha a medida."""
    nome = create(client)["nome"]
    rodar(nome)
    geral = client.get(f"/experimentos/{nome}/series").json()

    for grupos in geral["arms"].values():
        fracoes = [
            faixa[1] for faixa in grupos[0]["values"]["graduation_rate"] if faixa
        ]
        assert all(0.0 <= fracao <= 1.0 for fracao in fracoes), fracoes
        assert fracoes == sorted(fracoes), "é acumulada, então não desce"


def test_pausing_marks_the_state_and_running_again_is_the_resume(client):
    nome = create(client)["nome"]
    assert client.post(f"/experimentos/{nome}/pausar").json()["estado"] == "pausada"

    rodar(nome)
    retomada = client.get(f"/experimentos/{nome}").json()
    assert retomada["estado"] == "concluida"
    assert retomada["concluidas"] == 4


def quebrar(nome: str, *, estado: str = "falhou") -> int:
    """Marca uma simulação como perdida, que é o que a máquina faz sem avisar."""
    from leilao.api.comparisons import bank_path
    from leilao.store import store
    from leilao.store.lifecycle import fail_simulation, timeout_simulation

    with store(bank_path(nome), create=False) as connection:
        alvo = connection.execute("SELECT MIN(id) AS id FROM simulacao").fetchone()["id"]
        marcar = fail_simulation if estado == "falhou" else timeout_simulation
        marcar(connection, simulation_id=alvo, error="MemoryError", duration_ms=70_000)
    return alvo


def test_refazer_devolve_a_falha_a_fila_e_deixa_o_resto(client):
    """O que concluiu fica; só a perdida volta, e o experimento entra na fila."""
    nome = create(client, runs=2)["nome"]
    rodar(nome)
    alvo = quebrar(nome)

    resposta = client.post(f"/experimentos/{nome}/refazer")
    assert resposta.status_code == 202, resposta.text[:400]

    estado = resposta.json()
    assert (estado["estado"], estado["fila_em"] is not None) == ("pendente", True)
    por_id = {s["id"]: s for s in estado["simulacoes"]}
    assert por_id[alvo]["estado"] == "pendente"
    assert (por_id[alvo]["erro"], por_id[alvo]["tentativas"]) == (None, 1)
    assert sum(s["estado"] == "concluida" for s in estado["simulacoes"]) == 3

    rodar(nome)
    refeita = client.get(f"/experimentos/{nome}").json()
    assert (refeita["concluidas"], refeita["falhas"]) == (4, 0)


def test_refazer_leva_o_estouro_junto_e_troca_os_workers(client):
    nome = create(client, runs=1, workers=2)["nome"]
    rodar(nome)
    quebrar(nome, estado="estourou")

    estado = client.post(f"/experimentos/{nome}/refazer?workers=1").json()
    assert estado["workers"] == 1
    assert json.loads(estado["cenario"])["workers"] == 1
    assert estado["pendentes"] == 1


def test_refazer_sem_falha_nenhuma_e_recusado(client):
    """Senão o botão reenfileiraria um experimento inteiro sem dizer o que faz."""
    nome = create(client, runs=1)["nome"]
    rodar(nome)
    assert client.post(f"/experimentos/{nome}/refazer").status_code == 400


def test_estender_acrescenta_seeds_no_mesmo_banco(client):
    """As seeds novas continuam a contagem e entram na fila do mesmo arquivo."""
    nome = create(client, runs=2)["nome"]
    rodar(nome)

    resposta = client.post(f"/experimentos/{nome}/estender?seeds=2&workers=1")
    assert resposta.status_code == 202, resposta.text[:400]

    estado = resposta.json()
    assert estado["seeds"] == 4
    assert json.loads(estado["cenario"])["runs"] == 4
    assert (estado["estado"], estado["fila_em"] is not None) == ("pendente", True)
    assert sorted({s["seed"] for s in estado["simulacoes"]}) == [1, 2, 3, 4]
    assert estado["pendentes"] == 4 and estado["concluidas"] == 4

    rodar(nome)
    inteira = client.get(f"/experimentos/{nome}").json()
    assert (inteira["concluidas"], inteira["falhas"]) == (8, 0)
    assert inteira["etapas"] == inteira["etapas_total"]


def test_estender_por_nada_e_recusado(client):
    nome = create(client, runs=1)["nome"]
    assert client.post(f"/experimentos/{nome}/estender?seeds=0").status_code == 400


def test_mexer_na_fila_em_voo_e_recusado(client):
    """O laço vivo reivindica; acrescentar linha debaixo dele seria corrida."""
    from leilao.api.comparisons import bank_path
    from leilao.store.lock import BankLock

    nome = create(client, runs=1)["nome"]
    rodar(nome)
    quebrar(nome)

    with BankLock(bank_path(nome)):
        assert client.post(f"/experimentos/{nome}/refazer").status_code == 409
        assert client.post(f"/experimentos/{nome}/estender?seeds=1").status_code == 409


def test_deleting_takes_the_file_and_everything_in_it(client, banks):
    from leilao.api import comparisons
    from leilao.store import store

    nome = create(client, runs=1)["nome"]
    rodar(nome)

    tabelas = ("turma", "simulacao", "aluno", "periodo", "rodada",
               "aluno_periodo", "solicitacao", "turma_periodo")
    with store(comparisons.bank_path(nome), create=False) as connection:
        antes = {
            t: connection.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in tabelas
        }
    assert all(quantas > 0 for quantas in antes.values()), antes

    assert client.delete(f"/experimentos/{nome}").status_code == 204
    assert not comparisons.bank_path(nome).exists(), "o arquivo inteiro foi embora"
    assert client.get("/experimentos").json() == []
    assert client.delete(f"/experimentos/{nome}").status_code == 404


def test_deleting_one_comparison_leaves_the_other(client):
    fica = create(client, runs=1)["nome"]
    sai = create(client, runs=1)["nome"]
    rodar(fica)
    rodar(sai)

    assert client.delete(f"/experimentos/{sai}").status_code == 204
    assert [row["nome"] for row in client.get("/experimentos").json()] == [fica]
    assert client.get(f"/experimentos/{fica}").json()["concluidas"] == 2
    assert client.get(f"/experimentos/{fica}/series").json()["arms"]


def test_deleting_a_bank_in_use_depends_on_the_system(client):
    """Apagar não abre o banco: a guarda é o sistema de arquivos.

    No Windows o `unlink` de um arquivo aberto é recusado, e isso vira 409. No
    Linux ele passa, o arquivo perde o nome e o laço segue escrevendo num inode
    órfão — lá quem protege é pausar antes.
    """
    from leilao.api import comparisons
    from leilao.store import open_store

    nome = create(client, runs=1)["nome"]
    segurando = open_store(comparisons.bank_path(nome), create=False)
    try:
        resposta = client.delete(f"/experimentos/{nome}")
        if sys.platform.startswith("win"):
            assert resposta.status_code == 409
            assert "em uso" in resposta.json()["detail"]
            assert comparisons.bank_path(nome).exists()
        else:
            assert resposta.status_code == 204
    finally:
        segurando.close()


def test_deleting_a_stale_bank_is_allowed(client):
    """Estado `rodando` sem processo vivo é interrupção, não execução: o arquivo
    não está preso e apagar é o certo."""
    from leilao.api import comparisons
    from leilao.store import claim_simulation, owner_token, store

    nome = create(client, runs=1)["nome"]
    with store(comparisons.bank_path(nome), create=False) as connection:
        claim_simulation(connection, owner=owner_token())
    assert client.get(f"/experimentos/{nome}").json()["rodando"] == 1

    assert client.delete(f"/experimentos/{nome}").status_code == 204
    assert not comparisons.bank_path(nome).exists()


def test_bad_requests_answer_clearly(client):
    nome = create(client, runs=1)["nome"]
    for rota in ("", "/resultado", "/series", "/caixas"):
        assert client.get(f"/experimentos/nao-existe{rota}").status_code == 404
    assert client.get(f"/experimentos/{nome}/series?eixo=xyz").status_code == 400
    assert (
        client.get(
            f"/experimentos/{nome}/series?eixo=grade_average&cortes=a,b"
        ).status_code
        == 400
    )
    for cortes in ("12", "0", "5,5", "1,2,4,6,8,9", "0.5,inf"):
        assert (
            client.get(
                f"/experimentos/{nome}/series?eixo=grade_average&cortes={cortes}"
            ).status_code
            == 400
        ), cortes
    assert (
        client.get(f"/experimentos/{nome}/series?eixo=demand&cortes=1.5").status_code
        == 400
    )
    assert client.get(f"/experimentos/{nome}/curva?eixo=xyz").status_code == 400
    for ruim in ("..", ".oculto", "sub%2Fdir"):
        assert client.get(f"/experimentos/{ruim}").status_code in (400, 404)


def test_o_nome_do_arquivo_e_o_numero_de_workers_vem_do_pedido(client, banks):
    criado = create(client, runs=1, workers=2)
    assert criado["nome"].startswith("experimento-")
    assert criado["workers"] == 2
    assert (banks / f"{criado['nome']}.db").is_file()


def test_rodando_sem_ninguem_vivo_e_execucao_interrompida(client):
    """A listagem não escreve, então ela não corrige o estado: ela diz que não
    há ninguém vivo, e é a tela que chama isso de interrompido."""
    from leilao.api.comparisons import bank_path
    from leilao.store.lock import BankLock

    criado = create(client, runs=1)
    assert client.get("/experimentos").json()[0]["vivo"] is False

    with BankLock(bank_path(criado["nome"])):
        assert client.get("/experimentos").json()[0]["vivo"] is True

    assert client.get(f"/experimentos/{criado['nome']}").json()["vivo"] is False
