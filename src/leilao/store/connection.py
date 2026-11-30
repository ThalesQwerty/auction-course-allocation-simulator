"""Como se abre o banco de um experimento."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

__all__ = [
    "APPLICATION_ID",
    "SCHEMA_VERSION",
    "BankHeader",
    "open_store",
    "owner_token",
    "read_header",
    "recognized_bank",
    "schema_version",
    "store",
    "transaction",
]

SCHEMA_VERSION = 9
"""Mora no cabeçalho do arquivo, nos bytes 60 a 63, e o SQLite não o interpreta."""

APPLICATION_ID = int.from_bytes(b"LEIL", "big")
"""O mágico dos bytes 68 a 71: é o que diz que o `.db` é nosso, sem abrir."""

HEADER_BYTES = 100
MAGIC = b"SQLite format 3\x00"

REBUILT: frozenset[int] = frozenset({1})
"""As versões cuja subida **recria tabela**, e por isso precisam da chave
estrangeira desligada. Só a 1, que é anterior ao experimento ter perdido a
identidade. Da 2 em diante nenhuma recria tabela: são `ADD COLUMN`, menos a 8,
que é o `RENAME TO` de `comparacao` para `experimento` e também não copia dado.
Nenhuma chave estrangeira aponta para ela, então o `RENAME TO` não propaga."""

_V2_COMPARACAO = """
CREATE TABLE comparacao_nova (
  unica          INTEGER NOT NULL PRIMARY KEY DEFAULT 1 CHECK (unica = 1),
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

_V2_SIMULACAO = """
CREATE TABLE simulacao_nova (
  id             INTEGER PRIMARY KEY,
  braco          TEXT    NOT NULL,
  seed           INTEGER NOT NULL,
  estado         TEXT    NOT NULL
    CHECK (estado IN ('pendente','rodando','concluida','falhou','estourou')),
  dono           TEXT,
  tentativas     INTEGER NOT NULL DEFAULT 0,
  iniciada_em    TEXT,
  terminada_em   TEXT,
  duracao_ms     INTEGER,
  periodos       INTEGER,
  erro           TEXT,
  UNIQUE (braco, seed)
)
"""

_V2_TURMA = """
CREATE TABLE turma_nova (
  turma            TEXT    NOT NULL,
  disciplina       TEXT    NOT NULL,
  carga            INTEGER NOT NULL,
  horario          TEXT    NOT NULL,
  periodo_da_grade INTEGER,
  optativa         INTEGER NOT NULL,
  entrada          INTEGER NOT NULL,
  vagas            INTEGER NOT NULL,
  PRIMARY KEY (turma)
)
"""

MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: (
        _V2_SIMULACAO,
        "INSERT INTO simulacao_nova"
        " (id, braco, seed, estado, dono, tentativas, iniciada_em,"
        "  terminada_em, duracao_ms, periodos, erro)"
        " SELECT id, braco, seed, estado, dono, tentativas, iniciada_em,"
        "        terminada_em, duracao_ms, periodos, erro FROM simulacao",
        "DROP TABLE simulacao",
        "ALTER TABLE simulacao_nova RENAME TO simulacao",
        "CREATE INDEX ix_simulacao_fila ON simulacao(estado)",
        _V2_TURMA,
        "INSERT INTO turma_nova"
        " (turma, disciplina, carga, horario, periodo_da_grade,"
        "  optativa, entrada, vagas)"
        " SELECT turma, disciplina, carga, horario, periodo_da_grade,"
        "        optativa, entrada, vagas FROM turma",
        "DROP TABLE turma",
        "ALTER TABLE turma_nova RENAME TO turma",
        _V2_COMPARACAO,
        "INSERT INTO comparacao_nova"
        " (unica, rotulo, criada_em, iniciada_em, terminada_em, duracao_ms,"
        "  estado, cenario, seeds, bracos, coorte_medida, rodadas_teto, erro)"
        " SELECT 1, rotulo, criada_em, iniciada_em, terminada_em, duracao_ms,"
        "        estado, cenario, seeds, bracos, coorte_medida, rodadas_teto,"
        "        erro FROM comparacao ORDER BY id LIMIT 1",
        "DROP TABLE comparacao",
        "ALTER TABLE comparacao_nova RENAME TO comparacao",
    ),
    2: (
        "ALTER TABLE comparacao ADD COLUMN etapas_total INTEGER",
        "ALTER TABLE simulacao ADD COLUMN etapas INTEGER NOT NULL DEFAULT 0",
    ),
    3: ("ALTER TABLE aluno ADD COLUMN nome TEXT",),
    4: (
        "CREATE VIEW simulacao_valida AS"
        " SELECT * FROM simulacao m"
        "  WHERE m.estado = 'concluida'"
        "    AND NOT EXISTS ("
        "      SELECT 1 FROM simulacao o"
        "       WHERE o.seed = m.seed AND o.estado IN ('falhou', 'estourou'))",
    ),
    5: (
        "ALTER TABLE aluno_periodo ADD COLUMN disciplinas_elegiveis INTEGER",
        "ALTER TABLE aluno_periodo ADD COLUMN disciplinas_pedidas INTEGER",
        "CREATE INDEX ix_solicitacao_turma ON solicitacao(simulacao_id, turma)",
        "CREATE INDEX ix_turma_disciplina ON turma(disciplina)",
    ),
    6: (
        "ALTER TABLE comparacao ADD COLUMN fila_em TEXT",
        "ALTER TABLE comparacao ADD COLUMN trecho_em TEXT",
        "ALTER TABLE comparacao ADD COLUMN codigo_hash TEXT",
        f"PRAGMA application_id = {APPLICATION_ID}",
    ),
    7: ("ALTER TABLE comparacao ADD COLUMN workers INTEGER",),
    8: ("ALTER TABLE comparacao RENAME TO experimento",),
}
"""O que leva um banco da versão da chave para a seguinte. A 1 é a única que
recria tabela: ali o experimento deixou de ter identidade, e as três tabelas que
a referenciavam perderam a coluna. O experimento antigo fica sem teto de passos,
e a tela cai na contagem de simulações. O banco subido à 5 mantém o `CHECK` sem
`estourou`: refazer a tabela arrastaria seis tabelas filhas, e experimento antigo
não tem teto de tempo no cenário, então nunca produz o estado. Na 6 os dois
contadores da intensidade de demanda nascem nulos, e ficam: não se recalculam
fora de uma execução. Na 8 a tabela do experimento passa a se chamar
`experimento`, e é a leitura que aceita os dois nomes: a listagem abre em
`mode=ro` e não migra."""

SCHEMA = Path(__file__).with_name("schema.sql")

BUSY_TIMEOUT_MS = 30_000
"""Quanto um escritor espera o outro: há um worker por simulação e eles brigam
pelo lock de escrita em commits de poucos milissegundos."""


class BankHeader:
    """Os 100 bytes do cabeçalho de um `.db`, lidos sem abrir o banco."""

    __slots__ = ("sqlite", "application_id", "user_version")

    def __init__(self, *, sqlite: bool, application_id: int, user_version: int):
        self.sqlite = sqlite
        self.application_id = application_id
        self.user_version = user_version

    @property
    def ours(self) -> bool:
        """Carimbado por nós: critério exato, sem depender do nome do arquivo."""
        return self.sqlite and self.application_id == APPLICATION_ID

    @property
    def legacy(self) -> bool:
        """Anterior ao carimbo: versão plausível, a conferir quando abrir."""
        return (
            self.sqlite
            and self.application_id == 0
            and 1 <= self.user_version <= SCHEMA_VERSION
        )

    @property
    def readable(self) -> bool:
        return self.ours or self.legacy

    @property
    def migratable(self) -> bool:
        """Dá para subir até a versão corrente."""
        return self.readable and 1 <= self.user_version <= SCHEMA_VERSION


def read_header(path: str | Path) -> BankHeader:
    try:
        with open(path, "rb") as arquivo:
            head = arquivo.read(HEADER_BYTES)
    except OSError:
        head = b""
    if len(head) < HEADER_BYTES or not head.startswith(MAGIC):
        return BankHeader(sqlite=False, application_id=0, user_version=0)
    return BankHeader(
        sqlite=True,
        application_id=int.from_bytes(head[68:72], "big"),
        user_version=int.from_bytes(head[60:64], "big"),
    )


def recognized_bank(path: str | Path) -> bool:
    """Se o arquivo é um banco nosso, ou um legado que ainda sabemos ler."""
    return read_header(path).readable


def owner_token() -> str:
    """Quem está rodando. Identifica o processo sem identificar a máquina."""
    return f"{os.getpid()}-{uuid4().hex[:8]}"


def schema_version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def open_read_only(path: str | Path) -> sqlite3.Connection:
    """Abre para ler e **nada mais**: não liga o WAL e não migra.

    É o que a listagem usa. Abrir para escrever cria o `-wal`, carimba o
    cabeçalho e dispara a migração — três escritas num arquivo que a tela só
    queria enumerar, inclusive num de gigabytes.
    """
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"não há banco em {path}")
    connection = sqlite3.connect(
        f"{path.as_uri()}?mode=ro", uri=True, isolation_level=None
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def open_store(path: str | Path, *, create: bool = True) -> sqlite3.Connection:
    """Abre o banco, aplica os pragmas e sobe o esquema se for preciso."""
    path = Path(path)
    fresh = not path.exists()
    if fresh and not create:
        raise FileNotFoundError(f"não há banco em {path}")
    if fresh:
        path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(path, isolation_level=None, timeout=BUSY_TIMEOUT_MS / 1000)
    connection.row_factory = sqlite3.Row
    # Sem `auto_vacuum`: há um banco por experimento, então nada é apagado de
    # dentro de um e não há espaço a reaver. Se um dia houver, o pragma tem de
    # vir ANTES do WAL e da primeira tabela, senão é ignorado em silêncio.
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA synchronous = FULL")
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")

    found = schema_version(connection)
    if found == 0:
        # `executescript` fecha a transação corrente, então o esquema nasce fora
        # de uma. A versão é a última coisa a entrar: tabela sem versão é criação
        # interrompida, e a próxima abertura recusa em vez de fingir que deu.
        if not _empty(connection):
            connection.close()
            raise ValueError(
                f"{path} tem tabelas mas nenhuma versão de esquema: criação interrompida"
            )
        connection.executescript(SCHEMA.read_text(encoding="utf-8"))
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        return connection
    if found != SCHEMA_VERSION:
        _upgrade(connection, found=found, path=path)
    return connection


def _upgrade(connection: sqlite3.Connection, *, found: int, path: Path) -> None:
    """Sobe de versão em versão, ou recusa o banco que não se sabe subir."""
    while found != SCHEMA_VERSION:
        statements = MIGRATIONS.get(found)
        if statements is None:
            connection.close()
            raise ValueError(
                f"{path} tem esquema versão {found}, e este código fala a {SCHEMA_VERSION}"
            )
        rebuild = found in REBUILT
        if rebuild:
            # Os dois pragmas não valem dentro de uma transação, e sem eles o
            # `DROP TABLE` dispararia a cascata e o `RENAME` reescreveria as
            # referências das tabelas filhas.
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute("PRAGMA legacy_alter_table = ON")
        try:
            with transaction(connection):
                for statement in statements:
                    connection.execute(statement)
                found += 1
                connection.execute(f"PRAGMA user_version = {found}")
        finally:
            if rebuild:
                connection.execute("PRAGMA legacy_alter_table = OFF")
                connection.execute("PRAGMA foreign_keys = ON")
        if rebuild:
            quebradas = connection.execute("PRAGMA foreign_key_check").fetchall()
            if quebradas:
                connection.close()
                raise ValueError(
                    f"{path}: a subida para {found} deixou "
                    f"{len(quebradas)} referências quebradas"
                )


@contextmanager
def store(path: str | Path, *, create: bool = True):
    """Abre e **fecha**. O `with` do próprio sqlite3 só confirma a transação, e
    deixar a conexão aberta impede apagar o arquivo no Windows."""
    connection = open_store(path, create=create)
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def reading(path: str | Path):
    """O mesmo, para a listagem: abre só para ler e fecha."""
    connection = open_read_only(path)
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def transaction(connection: sqlite3.Connection):
    """A fronteira de commit, que é o fechamento de uma rodada ou de um período.

    `IMMEDIATE` porque há transação que lê antes de escrever. Em `DEFERRED` a
    leitura fixa um snapshot, e o commit de outro escritor entre ela e a escrita
    devolve `database is locked` na hora, sem consultar o `busy_timeout`:
    snapshot velho não melhora com espera.
    """
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def _empty(connection: sqlite3.Connection) -> bool:
    found = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'"
    ).fetchone()[0]
    return found == 0
