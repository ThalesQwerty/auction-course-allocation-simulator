"""O ciclo de vida de um experimento e das simulações dela."""
from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from ..config import DEFAULT_WORKERS, SimulationConfig
from ..steps import total_steps
from .connection import transaction

__all__ = [
    "Claim",
    "Progress",
    "claim_simulation",
    "create_comparison",
    "discard_running",
    "enqueue_comparison",
    "extend_comparison",
    "fail_comparison",
    "fail_simulation",
    "finish_comparison",
    "finish_simulation",
    "label_comparison",
    "pause_comparison",
    "progress_of",
    "requeue_stale",
    "resume_comparison",
    "retry_failed",
    "set_workers",
    "stamp_code",
    "timeout_simulation",
]

_CLOSE_STRETCH = (
    " duracao_ms = COALESCE(duracao_ms, 0) + CAST("
    "   COALESCE((julianday(?) - julianday(trecho_em)) * 86400000, 0) AS INTEGER),"
    " trecho_em = NULL"
)
"""Soma o trecho corrido ao relógio e fecha o trecho. Sem isso o tempo entre a
retomada e a pausa se perde, e só o último trecho conta."""

DETAIL_TABLES = (
    "solicitacao",
    "aluno_periodo",
    "turma_periodo",
    "rodada",
    "periodo",
    "aluno",
)
"""As tabelas que uma simulação enche. O `ON DELETE CASCADE` as limparia, mas
apagá-las na mão deixa a limpeza funcionar mesmo sem `foreign_keys = ON`."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def now_precise() -> str:
    """O mesmo instante com milissegundos, para o relógio do trecho.

    O segundo inteiro bastaria para carimbar, mas não para medir: um
    experimento pequeno fecha em menos de um segundo e marcaria zero.
    """
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class Claim:
    """Uma simulação que este processo pegou para rodar."""

    simulation_id: int
    arm: str
    seed: int
    attempt: int


@dataclass(frozen=True)
class Progress:
    """Quantas simulações do experimento estão em cada estado."""

    pendente: int = 0
    rodando: int = 0
    concluida: int = 0
    falhou: int = 0
    estourou: int = 0

    @property
    def total(self) -> int:
        return (
            self.pendente
            + self.rodando
            + self.concluida
            + self.falhou
            + self.estourou
        )

    @property
    def done(self) -> bool:
        """A fila esvaziou: nada pendente nem rodando."""
        return self.pendente == 0 and self.rodando == 0


def create_comparison(
    connection: sqlite3.Connection,
    *,
    config: SimulationConfig,
    scenario: str,
    seeds: int,
    arms: Sequence[str],
    label: str | None = None,
    workers: int = DEFAULT_WORKERS,
) -> None:
    """Cria o experimento `pendente`, a oferta e a fila de simulações.

    Não roda nada: separar criar de rodar é o que torna pausa e retomada
    endereçáveis. `scenario` é o pedido inteiro já serializado, de modo que o
    banco não conhece os tipos da API.
    """
    if seeds <= 0:
        raise ValueError("um experimento precisa de ao menos uma seed")
    if not arms:
        raise ValueError("um experimento precisa de ao menos um braço")

    with transaction(connection):
        connection.execute(
            "INSERT INTO experimento"
            " (rotulo, criada_em, estado, cenario, seeds, bracos,"
            "  coorte_medida, rodadas_teto, etapas_total, workers)"
            " VALUES (?, ?, 'pendente', ?, ?, ?, ?, ?, ?, ?)",
            (
                label,
                now(),
                scenario,
                seeds,
                ",".join(arms),
                config.measured_cohort,
                config.rounds,
                total_steps(config, seeds=seeds, arms=len(arms)),
                workers,
            ),
        )
        connection.executemany(
            "INSERT INTO turma"
            " (turma, disciplina, carga, horario,"
            "  periodo_da_grade, optativa, entrada, vagas)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            _classes(config),
        )
        connection.executemany(
            "INSERT INTO simulacao (braco, seed, estado)"
            " VALUES (?, ?, 'pendente')",
            [
                (arm, seed)
                for arm in arms
                for seed in range(config.first_seed, config.first_seed + seeds)
            ],
        )


def _classes(config: SimulationConfig) -> list[tuple]:
    """A oferta expandida em turmas, que o cenário já sabe sem simular."""
    discipline_of = config.discipline_by_class()
    hours = config.hours_by_class()
    seats = config.seats_by_class()
    schedule = config.schedule_by_class()
    curriculum = config.curriculum_periods()
    by_name = {d.name: d for d in config.disciplines}
    return [
        (
            name,
            discipline,
            hours[name],
            schedule[name],
            None if by_name[discipline].elective else curriculum.get(discipline),
            int(by_name[discipline].elective),
            int(by_name[discipline].entry),
            seats[name],
        )
        for name, discipline in discipline_of.items()
    ]


def extend_comparison(
    connection: sqlite3.Connection,
    *,
    more: int,
    workers: int,
    scenario: str,
    steps_total: int | None,
) -> int:
    """Acrescenta `more` seeds à fila, continuando a contagem de onde ela parou.

    O cenário é o mesmo e o código também: `codigo_hash` já está pinado desde o
    primeiro `rodar`, de modo que as seeds novas correm o código com que as
    antigas correram. Devolve quantas simulações entraram na fila.
    """
    if more <= 0:
        raise ValueError("estender pede ao menos uma seed")
    head = connection.execute("SELECT seeds, bracos FROM experimento").fetchone()
    last = connection.execute("SELECT MAX(seed) AS ultima FROM simulacao").fetchone()
    if head is None or last["ultima"] is None:
        raise ValueError("não há experimento com fila para continuar")
    arms = str(head["bracos"]).split(",")
    seeds = range(int(last["ultima"]) + 1, int(last["ultima"]) + 1 + more)

    with transaction(connection):
        connection.executemany(
            "INSERT INTO simulacao (braco, seed, estado) VALUES (?, ?, 'pendente')",
            [(arm, seed) for arm in arms for seed in seeds],
        )
        connection.execute(
            "UPDATE experimento"
            " SET seeds = ?, cenario = ?, etapas_total = ?, workers = ?",
            (int(head["seeds"]) + more, scenario, steps_total, workers),
        )
    return len(arms) * more


def claim_simulation(
    connection: sqlite3.Connection,
    *,
    owner: str,
    only_seeds: Sequence[int] | None = None,
) -> Claim | None:
    """Pega a próxima simulação `pendente`, ou `None` se a fila esvaziou.

    A tomada é uma transação só, para dois processos não pegarem a mesma.
    `only_seeds` é a pausa pedida: continua reivindicando só o que fecha as
    seeds em voo, para o experimento não parar com uma seed medida de um lado só.
    """
    filtro, parametros = "", ()
    if only_seeds is not None:
        if not only_seeds:
            return None
        marcas = ",".join("?" * len(only_seeds))
        filtro = f" AND seed IN ({marcas})"
        parametros = tuple(int(seed) for seed in only_seeds)
    with transaction(connection):
        row = connection.execute(
            "SELECT id, braco, seed, tentativas FROM simulacao"
            " WHERE estado = 'pendente'"
            f"{filtro}"
            " ORDER BY seed, braco LIMIT 1",
            parametros,
        ).fetchone()
        if row is None:
            return None
        connection.execute(
            "UPDATE simulacao"
            " SET estado = 'rodando', dono = ?, iniciada_em = ?, terminada_em = NULL,"
            "     duracao_ms = NULL, etapas = 0, erro = NULL"
            " WHERE id = ?",
            (owner, now(), row["id"]),
        )
    return Claim(
        simulation_id=int(row["id"]),
        arm=row["braco"],
        seed=int(row["seed"]),
        attempt=int(row["tentativas"]) + 1,
    )


def requeue_stale(
    connection: sqlite3.Connection, *, owner: str
) -> int:
    """Devolve à fila o que ficou `rodando` sob outro dono, e diz quantas.

    `rodando` num processo que não é este é a interrupção: ninguém está vivo
    para escrever "interrompida", então é o dono morto que a denuncia. As linhas
    dessas simulações estão parciais e vão embora; `tentativas` guarda que
    aquela seed já foi interrompida antes.
    """
    with transaction(connection):
        rows = connection.execute(
            "SELECT id FROM simulacao"
            " WHERE estado = 'rodando' AND (dono IS NULL OR dono <> ?)",
            (owner,),
        ).fetchall()
        if not rows:
            return 0
        stale = [(int(row["id"]),) for row in rows]
        for table in DETAIL_TABLES:
            connection.executemany(
                f"DELETE FROM {table} WHERE simulacao_id = ?", stale
            )
        connection.executemany(
            "UPDATE simulacao"
            " SET estado = 'pendente', dono = NULL, iniciada_em = NULL,"
            "     terminada_em = NULL, duracao_ms = NULL, etapas = 0,"
            "     tentativas = tentativas + 1"
            " WHERE id = ?",
            stale,
        )
    return len(stale)


def finish_simulation(
    connection: sqlite3.Connection,
    *,
    simulation_id: int,
    periods: int,
    duration_ms: int,
    steps: int | None = None,
) -> None:
    """Fecha a simulação. `steps` é o teto dela, para o andamento bater em 100%:
    a simulação que parou antes do teto de rodadas deu menos passos do que a
    conta previa, e o que faltou entra aqui de uma vez."""
    with transaction(connection):
        connection.execute(
            "UPDATE simulacao"
            " SET estado = 'concluida', dono = NULL, terminada_em = ?,"
            "     duracao_ms = ?, periodos = ?,"
            "     etapas = COALESCE(?, etapas)"
            " WHERE id = ?",
            (now(), duration_ms, periods, steps, simulation_id),
        )


def fail_simulation(
    connection: sqlite3.Connection,
    *,
    simulation_id: int,
    error: str,
    duration_ms: int | None = None,
) -> None:
    """Marca a falha e **mantém** as linhas parciais, que servem de autópsia.

    A retomada não tenta de novo: uma exceção determinística se repetiria igual
    na mesma seed, e tentar viraria laço. Quem refaz é o `retry_failed`, pedido
    de fora depois de a autópsia dizer que a falha foi da máquina.
    """
    _stop(connection, simulation_id, "falhou", error, duration_ms)


def timeout_simulation(
    connection: sqlite3.Connection,
    *,
    simulation_id: int,
    error: str,
    duration_ms: int | None = None,
) -> None:
    """Marca o tempo esgotado, que não é falha: a instância era resolvível.

    A retomada também não tenta de novo, e a seed sai do resultado nos dois
    braços — quem a tira é a view `simulacao_valida`, na leitura. O
    `retry_failed` a devolve à fila junto com as falhas.
    """
    _stop(connection, simulation_id, "estourou", error, duration_ms)


def _stop(
    connection: sqlite3.Connection,
    simulation_id: int,
    state: str,
    error: str,
    duration_ms: int | None,
) -> None:
    with transaction(connection):
        connection.execute(
            "UPDATE simulacao"
            " SET estado = ?, dono = NULL, terminada_em = ?,"
            "     duracao_ms = ?, erro = ?"
            " WHERE id = ?",
            (state, now(), duration_ms, error, simulation_id),
        )


def progress_of(connection: sqlite3.Connection) -> Progress:
    rows = connection.execute(
        "SELECT estado, COUNT(*) AS quantas FROM simulacao GROUP BY estado"
    ).fetchall()
    return Progress(**{row["estado"]: int(row["quantas"]) for row in rows})


def enqueue_comparison(connection: sqlite3.Connection) -> None:
    """Põe o experimento no fim da fila. Não roda: quem lança é o escalonador.

    Enfileirada não é palavra nova no `CHECK` de `estado`: é `pendente` com
    `fila_em` preenchido. `ALTER TABLE` não altera `CHECK`, e pôr a palavra lá
    custaria recriar a tabela em todo banco existente.
    """
    with transaction(connection):
        connection.execute(
            "UPDATE experimento SET estado = 'pendente', fila_em = ?, erro = NULL",
            (now(),),
        )


def resume_comparison(connection: sqlite3.Connection) -> None:
    """Põe o experimento a rodar. Carimba o início uma vez e abre o trecho."""
    momento = now()
    with transaction(connection):
        connection.execute(
            "UPDATE experimento"
            " SET estado = 'rodando', erro = NULL, fila_em = NULL,"
            "     iniciada_em = COALESCE(iniciada_em, ?), trecho_em = ?",
            (momento, now_precise()),
        )


def pause_comparison(connection: sqlite3.Connection) -> None:
    """Pede a pausa e fecha o trecho corrido. A fila anda na hora."""
    with transaction(connection):
        connection.execute(
            "UPDATE experimento SET estado = 'pausada', fila_em = NULL,"
            + _CLOSE_STRETCH,
            (now_precise(),),
        )


def discard_running(connection: sqlite3.Connection) -> int:
    """Descarta o que estava em voo e devolve à fila. Diz quantas simulações.

    É o que a interrupção deixa para trás: o processo morreu com simulações
    `rodando`, e as linhas delas estão pela metade. O braço daquela seed que já
    fechou continua `concluida`; a retomada refaz só a descartada.
    """
    with transaction(connection):
        rows = connection.execute(
            "SELECT id FROM simulacao WHERE estado = 'rodando'"
        ).fetchall()
        if not rows:
            return 0
        em_voo = [(int(row["id"]),) for row in rows]
        for table in DETAIL_TABLES:
            connection.executemany(
                f"DELETE FROM {table} WHERE simulacao_id = ?", em_voo
            )
        connection.executemany(
            "UPDATE simulacao"
            " SET estado = 'pendente', dono = NULL, iniciada_em = NULL,"
            "     terminada_em = NULL, duracao_ms = NULL, etapas = 0,"
            "     tentativas = tentativas + 1"
            " WHERE id = ?",
            em_voo,
        )
    return len(em_voo)


def retry_failed(connection: sqlite3.Connection) -> int:
    """Devolve à fila o que falhou ou estourou, e diz quantas simulações.

    A retomada não refaz nada disso sozinha, e por boa razão: uma exceção
    determinística se repetiria igual e o laço nunca fecharia. Falta de memória
    e teto de tempo, porém, dependem da máquina e não da seed, e por isso quem
    decide refazer é quem está olhando. As linhas parciais da autópsia vão
    embora aqui, e `tentativas` guarda que aquela seed já foi tentada antes.
    """
    with transaction(connection):
        rows = connection.execute(
            "SELECT id FROM simulacao WHERE estado IN ('falhou', 'estourou')"
        ).fetchall()
        if not rows:
            return 0
        again = [(int(row["id"]),) for row in rows]
        for table in DETAIL_TABLES:
            connection.executemany(
                f"DELETE FROM {table} WHERE simulacao_id = ?", again
            )
        connection.executemany(
            "UPDATE simulacao"
            " SET estado = 'pendente', dono = NULL, iniciada_em = NULL,"
            "     terminada_em = NULL, duracao_ms = NULL, periodos = NULL,"
            "     etapas = 0, erro = NULL, tentativas = tentativas + 1"
            " WHERE id = ?",
            again,
        )
    return len(again)


def set_workers(
    connection: sqlite3.Connection, *, workers: int, scenario: str
) -> None:
    """Quantas simulações em paralelo, da próxima execução em diante.

    Vai junto no cenário gravado, que é de onde a tela relê o pedido: deixar os
    dois divergindo faria o formulário reabrir com um número que não rodou.
    """
    if workers < 1:
        raise ValueError("é preciso ao menos uma simulação em paralelo")
    with transaction(connection):
        connection.execute(
            "UPDATE experimento SET workers = ?, cenario = ?", (workers, scenario)
        )


def label_comparison(connection: sqlite3.Connection, *, label: str | None) -> None:
    with transaction(connection):
        connection.execute("UPDATE experimento SET rotulo = ?", (label,))


def stamp_code(connection: sqlite3.Connection, *, digest: str) -> None:
    """Qual snapshot de código rodou. Fica pinado da primeira execução em diante."""
    with transaction(connection):
        connection.execute(
            "UPDATE experimento SET codigo_hash = COALESCE(codigo_hash, ?)",
            (digest,),
        )


def finish_comparison(connection: sqlite3.Connection) -> None:
    """Fecha o experimento, somando o trecho ao que já havia corrido antes."""
    with transaction(connection):
        connection.execute(
            "UPDATE experimento"
            " SET estado = 'concluida', terminada_em = ?, fila_em = NULL,"
            + _CLOSE_STRETCH,
            (now(), now_precise()),
        )


def fail_comparison(
    connection: sqlite3.Connection, *, error: str
) -> None:
    """O próprio laço quebrou, que é diferente de uma simulação ter falhado."""
    with transaction(connection):
        connection.execute(
            "UPDATE experimento SET estado = 'falhou', erro = ?, fila_em = NULL,"
            + _CLOSE_STRETCH,
            (error, now_precise()),
        )
