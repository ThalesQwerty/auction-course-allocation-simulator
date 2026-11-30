"""A fila, o lock, o snapshot de código e a triagem dos arquivos."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from leilao.store.connection import (
    APPLICATION_ID,
    SCHEMA_VERSION,
    open_store,
    read_header,
    reading,
    recognized_bank,
    schema_version,
    store,
)
from leilao.store.lifecycle import (
    enqueue_comparison,
    label_comparison,
    pause_comparison,
    resume_comparison,
    stamp_code,
)
from leilao.store.queries import comparison_head, experiment_table
from leilao.store.lock import BankLock, nobody_running, owner_pid
from leilao.store.snapshot import code_hash, take_snapshot
from test_store import start


@pytest.fixture
def bank(tmp_path):
    return tmp_path / "comparacao.db"


# --- o lock ---------------------------------------------------------------


def test_only_one_runner_holds_the_bank(bank):
    """É o lock que prova que ninguém está vivo. Pid sozinho mente por reuso."""
    primeiro = BankLock(bank)
    assert primeiro.acquire()
    assert not nobody_running(bank)
    assert not BankLock(bank).acquire(), "dois donos ao mesmo tempo"

    primeiro.release()
    assert nobody_running(bank)
    segundo = BankLock(bank)
    assert segundo.acquire()
    segundo.release()


def test_the_lock_names_the_process_that_holds_it(bank):
    """O pid mora fora do byte travado: é por ele que se mata o adotado."""
    import os

    with BankLock(bank):
        assert owner_pid(bank) == os.getpid()


# --- o snapshot -----------------------------------------------------------


def test_the_snapshot_is_a_pool_by_content(tmp_path):
    """Mesmo código, mesma pasta: comparações do mesmo código não se duplicam."""
    digest, folder = take_snapshot(tmp_path)
    assert digest == code_hash()
    assert (folder / "leilao" / "config.py").is_file()
    assert (folder / ".pronto").is_file()

    de_novo, mesma = take_snapshot(tmp_path)
    assert (de_novo, mesma) == (digest, folder)
    assert [p.name for p in (tmp_path / ".codigo").iterdir()] == [digest]


def test_the_snapshot_hash_follows_the_content(tmp_path):
    copia = tmp_path / "leilao"
    copia.mkdir()
    (copia / "a.py").write_text("x = 1\n", encoding="utf-8")
    antes = code_hash(copia)
    (copia / "a.py").write_text("x = 2\n", encoding="utf-8")
    assert code_hash(copia) != antes


# --- a triagem por cabeçalho ---------------------------------------------


def test_our_bank_is_recognized_by_the_header_without_opening(bank):
    with store(bank):
        pass
    cabecalho = read_header(bank)
    assert cabecalho.ours and cabecalho.application_id == APPLICATION_ID
    assert cabecalho.user_version == SCHEMA_VERSION
    assert recognized_bank(bank)


def test_a_stranger_file_is_not_a_bank(tmp_path):
    vazio = tmp_path / "vazio.db"
    vazio.write_bytes(b"")
    texto = tmp_path / "texto.db"
    texto.write_text("não sou um banco", encoding="utf-8")
    estranho = tmp_path / "estranho.db"
    sqlite3.connect(estranho).execute("CREATE TABLE outra (x INTEGER)")

    assert not recognized_bank(vazio)
    assert not recognized_bank(texto)
    assert not recognized_bank(estranho), "sqlite sem o nosso mágico e sem versão"
    assert not read_header(tmp_path / "não existe.db").sqlite


def test_a_legacy_bank_passes_by_its_version(bank):
    """O banco anterior ao carimbo entra pela versão plausível."""
    with store(bank) as connection:
        connection.execute("PRAGMA application_id = 0")
    cabecalho = read_header(bank)
    assert not cabecalho.ours
    assert cabecalho.legacy and cabecalho.readable


# --- a fila ---------------------------------------------------------------


def test_queuing_is_a_derived_state(bank):
    """Enfileirada é `pendente` com `fila_em`, e não palavra nova no CHECK."""
    with store(bank) as connection:
        start(connection, seeds=1, arms=("ranking_greedy",))
        criada = connection.execute(
            "SELECT estado, fila_em FROM experimento"
        ).fetchone()
        assert (criada["estado"], criada["fila_em"]) == ("pendente", None)

        enqueue_comparison(connection)
        enfileirada = connection.execute(
            "SELECT estado, fila_em FROM experimento"
        ).fetchone()
        assert enfileirada["estado"] == "pendente"
        assert enfileirada["fila_em"] is not None

        resume_comparison(connection)
        rodando = connection.execute(
            "SELECT estado, fila_em, trecho_em FROM experimento"
        ).fetchone()
        assert rodando["estado"] == "rodando"
        assert rodando["fila_em"] is None, "sai da fila ao começar"
        assert rodando["trecho_em"] is not None

        pause_comparison(connection)
        assert (
            connection.execute("SELECT fila_em FROM experimento").fetchone()["fila_em"]
            is None
        ), "a pausa tira da fila"


def test_the_code_hash_is_pinned_once(bank):
    with store(bank) as connection:
        start(connection, seeds=1, arms=("ranking_greedy",))
        stamp_code(connection, digest="aaaa")
        stamp_code(connection, digest="bbbb")
        assert (
            connection.execute(
                "SELECT codigo_hash FROM experimento"
            ).fetchone()["codigo_hash"]
            == "aaaa"
        ), "a retomada roda o código pinado, não o de agora"


def test_the_label_is_written_and_read_back(bank):
    with store(bank) as connection:
        start(connection, seeds=1, arms=("ranking_greedy",))
        label_comparison(connection, label="calibragem 3")
        assert (
            connection.execute("SELECT rotulo FROM experimento").fetchone()["rotulo"]
            == "calibragem 3"
        )


# --- a migração 1 → 2 -----------------------------------------------------

_V1_COMPARACAO = """
CREATE TABLE comparacao (
  id             INTEGER PRIMARY KEY,
  rotulo         TEXT,
  criada_em      TEXT    NOT NULL,
  iniciada_em    TEXT,
  terminada_em   TEXT,
  duracao_ms     INTEGER,
  estado         TEXT    NOT NULL
    CHECK (estado IN ('pendente','rodando','pausada','concluida','falhou')),
  cenario        TEXT    NOT NULL,
  seeds          INTEGER NOT NULL,
  bracos         TEXT    NOT NULL,
  coorte_medida  INTEGER,
  rodadas_teto   INTEGER NOT NULL,
  erro           TEXT
)
"""

_V1_SIMULACAO = """
CREATE TABLE simulacao (
  id             INTEGER PRIMARY KEY,
  comparacao_id  INTEGER NOT NULL REFERENCES comparacao(id) ON DELETE CASCADE,
  braco          TEXT    NOT NULL,
  seed           INTEGER NOT NULL,
  estado         TEXT    NOT NULL
    CHECK (estado IN ('pendente','rodando','concluida','falhou')),
  dono           TEXT,
  tentativas     INTEGER NOT NULL DEFAULT 0,
  iniciada_em    TEXT,
  terminada_em   TEXT,
  duracao_ms     INTEGER,
  periodos       INTEGER,
  erro           TEXT,
  UNIQUE (comparacao_id, braco, seed)
)
"""

_V1_TURMA = """
CREATE TABLE turma (
  comparacao_id    INTEGER NOT NULL REFERENCES comparacao(id) ON DELETE CASCADE,
  turma            TEXT    NOT NULL,
  disciplina       TEXT    NOT NULL,
  carga            INTEGER NOT NULL,
  horario          TEXT    NOT NULL,
  periodo_da_grade INTEGER,
  optativa         INTEGER NOT NULL,
  entrada          INTEGER NOT NULL,
  vagas            INTEGER NOT NULL,
  PRIMARY KEY (comparacao_id, turma)
)
"""


def test_a_bank_from_before_the_comparison_lost_its_identity_is_recovered(bank):
    """A 1 é a única migração que recria tabela: ali a comparação tinha `id` e
    `simulacao` e `turma` o carregavam. O que havia dentro atravessa inteiro."""
    _COMPARACAO = (
        "rotulo, criada_em, iniciada_em, terminada_em, duracao_ms, estado,"
        " cenario, seeds, bracos, coorte_medida, rodadas_teto, erro"
    )
    _SIMULACAO = (
        "id, braco, seed, estado, dono, tentativas, iniciada_em,"
        " terminada_em, duracao_ms, periodos, erro"
    )
    _TURMA = (
        "turma, disciplina, carga, horario, periodo_da_grade,"
        " optativa, entrada, vagas"
    )

    with store(bank) as connection:
        start(connection, seeds=2, arms=("ranking_greedy", "credits_return"))
        turmas = connection.execute("SELECT COUNT(*) FROM turma").fetchone()[0]

        # na v1 a tabela ainda se chamava comparacao
        connection.execute("ALTER TABLE experimento RENAME TO comparacao")

        # o que as migrações 2 a 7 acrescentaram não existe num banco v1
        connection.execute("ALTER TABLE comparacao DROP COLUMN workers")
        connection.execute("ALTER TABLE comparacao DROP COLUMN etapas_total")
        connection.execute("ALTER TABLE comparacao DROP COLUMN fila_em")
        connection.execute("ALTER TABLE comparacao DROP COLUMN trecho_em")
        connection.execute("ALTER TABLE comparacao DROP COLUMN codigo_hash")
        connection.execute("ALTER TABLE simulacao DROP COLUMN etapas")
        connection.execute("ALTER TABLE aluno DROP COLUMN nome")
        connection.execute("DROP VIEW simulacao_valida")
        connection.execute("DROP INDEX ix_solicitacao_turma")
        connection.execute("DROP INDEX ix_turma_disciplina")
        connection.execute(
            "ALTER TABLE aluno_periodo DROP COLUMN disciplinas_elegiveis"
        )
        connection.execute(
            "ALTER TABLE aluno_periodo DROP COLUMN disciplinas_pedidas"
        )

        # e as três tabelas voltam a carregar a identidade da comparação
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("PRAGMA legacy_alter_table = ON")
        for tabela, criar, colunas, chave in (
            ("comparacao", _V1_COMPARACAO, _COMPARACAO, "id"),
            ("simulacao", _V1_SIMULACAO, _SIMULACAO, "comparacao_id"),
            ("turma", _V1_TURMA, _TURMA, "comparacao_id"),
        ):
            connection.execute(f"ALTER TABLE {tabela} RENAME TO {tabela}_velha")
            connection.execute(criar)
            connection.execute(
                f"INSERT INTO {tabela} ({chave}, {colunas})"
                f" SELECT 1, {colunas} FROM {tabela}_velha"
            )
            connection.execute(f"DROP TABLE {tabela}_velha")
        connection.execute("DROP INDEX IF EXISTS ix_simulacao_fila")
        connection.execute(
            "CREATE INDEX ix_simulacao_fila ON simulacao(comparacao_id, estado)"
        )
        connection.execute("PRAGMA application_id = 0")
        connection.execute("PRAGMA user_version = 1")

    with store(bank, create=False) as connection:
        assert schema_version(connection) == SCHEMA_VERSION
        comparacao = connection.execute(
            "SELECT unica, seeds, bracos, fila_em FROM experimento"
        ).fetchone()
        assert comparacao["unica"] == 1
        assert comparacao["seeds"] == 2
        assert comparacao["fila_em"] is None
        assert connection.execute("SELECT COUNT(*) FROM simulacao").fetchone()[0] == 4
        assert connection.execute("SELECT COUNT(*) FROM turma").fetchone()[0] == turmas
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        colunas = {
            linha[1] for linha in connection.execute("PRAGMA table_info(simulacao)")
        }
        assert "comparacao_id" not in colunas
    assert read_header(bank).ours, "a subida carimba o mágico"


def test_a_bank_from_an_unknown_version_is_refused(bank):
    with store(bank) as connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 5}")
    with pytest.raises(ValueError, match="esquema versão"):
        open_store(bank, create=False)


ARVORE = """
import subprocess
import sys
import time

from leilao.store.lock import BankLock

papel, alvo = sys.argv[1], sys.argv[2]
if papel == "pai":
    subprocess.Popen([sys.executable, __file__, "neto", alvo])
else:
    BankLock(alvo).acquire()
time.sleep(600)
"""


def test_interromper_mata_os_descendentes(tmp_path):
    """O worker é neto do processo que a API lança, e o CBC é bisneto. O neto
    aqui é quem segura o lock, então o lock livre prova que ele morreu."""
    import os
    import subprocess
    import sys
    import time

    import leilao
    from leilao.api.scheduler import _kill_tree

    roteiro = tmp_path / "arvore.py"
    roteiro.write_text(ARVORE, encoding="utf-8")
    alvo = tmp_path / "preso.db"

    ambiente = dict(os.environ)
    ambiente["PYTHONPATH"] = str(Path(leilao.__file__).parent.parent)
    pai = subprocess.Popen(
        [sys.executable, str(roteiro), "pai", str(alvo)],
        env=ambiente,
        **({} if os.name == "nt" else {"start_new_session": True}),
    )

    def espere(condicao, prazo=15.0):
        limite = time.perf_counter() + prazo
        while time.perf_counter() < limite:
            if condicao():
                return True
            time.sleep(0.05)
        return False

    try:
        assert espere(lambda: not nobody_running(alvo)), "o neto não pegou o lock"
        assert _kill_tree(pai.pid)
        assert espere(lambda: nobody_running(alvo)), "o neto sobreviveu ao pai"
    finally:
        _kill_tree(pai.pid)
        pai.kill()
        pai.wait(timeout=10)


def test_o_numero_de_workers_sai_do_banco(bank):
    """Guardado no banco, o número sobrevive à retomada: o experimento continua
    com o paralelismo de quando começou, como o snapshot de código."""
    from leilao.api.scheduler import Scheduler

    with open_store(bank) as connection:
        start(connection, seeds=1, workers=3)
    assert Scheduler(workers=1)._workers_of(bank) == 3


def test_banco_sem_a_coluna_de_workers_cai_no_padrao(bank):
    from leilao.api.scheduler import Scheduler

    with open_store(bank) as connection:
        start(connection, seeds=1, workers=3)
        connection.execute("ALTER TABLE experimento RENAME TO comparacao")
        connection.execute("ALTER TABLE comparacao DROP COLUMN workers")
        connection.execute("PRAGMA user_version = 7")
    assert Scheduler(workers=2)._workers_of(bank) == 2


def test_a_listagem_le_banco_de_antes_do_rename(bank):
    """A listagem e o escalonador abrem em `mode=ro`, que não migra. Eles acham
    a tabela com o nome velho, e têm de ler assim mesmo."""
    with open_store(bank) as connection:
        start(connection, seeds=1, arms=("ranking_greedy",))
        connection.execute("ALTER TABLE experimento RENAME TO comparacao")
        connection.execute("PRAGMA user_version = 8")

    with reading(bank) as connection:
        assert experiment_table(connection) == "comparacao"
        cabecalho = comparison_head(connection)
    assert cabecalho is not None
    assert cabecalho.seeds == 1
    assert cabecalho.pendentes == 1

    with open_store(bank) as connection:
        assert experiment_table(connection) == "experimento"
