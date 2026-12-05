"""As rotas dos experimentos.

**Um banco por experimento**, em `resultados/experimento-<carimbo>.db`
(git-ignored, pasta em `LEILAO_RESULTS_DIR`), endereçado pelo nome do arquivo.
Apagar é `unlink` e arquivar é guardar um arquivo, e por isso a tabela
`comparacao` tem uma linha só e não carrega identidade: quem identifica é o
arquivo.

Criar e rodar são separados. É o que torna pausa e retomada endereçáveis, e é o
que deixa uma execução de horas caber fora de uma requisição.

A tela não transforma dado: cada visualização é uma consulta que já devolve o
que vai ser desenhado.
"""
from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from ..config import DEFAULT_WORKERS, SimulationConfig
from ..steps import total_steps
from ..store import create_comparison, pause_comparison, store
from ..store import discussion, queries, views
from ..store.connection import reading, recognized_bank
from ..store.lock import nobody_running
from ..store.lifecycle import (
    discard_running,
    enqueue_comparison,
    extend_comparison,
    label_comparison,
    retry_failed,
    set_workers,
)
from .scheduler import scheduler
from .schemas import CompareRequest
from .service import build_config
from .storage import results_dir

__all__ = [
    "Missing",
    "Running",
    "bank_path",
    "create",
    "delete",
    "extend",
    "interrupt",
    "listing",
    "pause",
    "relabel",
    "read_boxes",
    "read_curve",
    "read_discipline_index",
    "read_discipline_trace",
    "read_result",
    "read_series",
    "read_state",
    "read_student_index",
    "read_student_trace",
    "retry",
    "run",
]

PREFIX = "experimento-"


class Running(Exception):
    """Pedido que não se atende com o experimento em curso."""


class Missing(Exception):
    """Não há experimento com esse nome."""


def bank_path(name: str) -> Path:
    """O caminho de um banco, recusando nome que escape da pasta.

    A guarda é a pasta mãe depois de resolver, e não um alfabeto de nomes: um
    arquivo com espaço ou acento é um banco como qualquer outro, e recusá-lo
    pelo nome o fazia aparecer na lista e dar 400 em todas as outras rotas.
    """
    if not name or name.startswith("."):
        raise ValueError(f"nome de experimento inválido: {name!r}")
    folder = results_dir().resolve()
    path = (folder / f"{name}.db").resolve()
    if path.parent != folder:
        raise ValueError(f"nome de experimento inválido: {name!r}")
    return path


def create(request: CompareRequest, *, label: str | None = None) -> dict:
    """Cria o banco e a fila. Não roda nada."""
    config = build_config(request)
    name = _free_name()
    with store(bank_path(name)) as connection:
        create_comparison(
            connection,
            config=config,
            scenario=request.model_dump_json(),
            seeds=request.runs,
            arms=list(request.arms),
            label=label,
            workers=request.workers,
        )
    return read_state(name)


def run(name: str) -> dict:
    """Põe no fim da fila. Quem lança o processo é o escalonador, um por vez.

    Retomar é entrar na fila de novo, e não furá-la: o `fila_em` é reescrito.
    """
    with _open(name) as connection:
        _head(connection)
        enqueue_comparison(connection)
    scheduler.wake()
    return read_state(name)


def pause(name: str) -> dict:
    """Pede a pausa. O laço termina a seed em voo nos dois braços e para.

    Não perde trabalho, e por isso não pede confirmação.
    """
    with _open(name) as connection:
        _head(connection)
        pause_comparison(connection)
    scheduler.wake()
    return read_state(name)


def interrupt(name: str) -> dict:
    """Mata o processo agora. Descarta a simulação em voo, não a seed inteira.

    O braço daquela seed que já fechou continua `concluida`, e a retomada refaz
    só a descartada. Por descartar trabalho, a tela pede confirmação.
    """
    path = bank_path(name)
    if not path.exists():
        raise Missing(name)
    scheduler.interrupt(name)
    with _open(name) as connection:
        _head(connection)
        discard_running(connection)
        pause_comparison(connection)
    scheduler.wake()
    return read_state(name)


def retry(name: str, *, workers: int | None = None) -> dict:
    """Devolve à fila o que falhou ou estourou e enfileira o experimento.

    O que concluiu fica onde está, e o snapshot de código continua pinado, de
    modo que a segunda tentativa corre o mesmo código da primeira. `workers`
    ausente mantém quantos o experimento já rodava.
    """
    with _idle(name) as connection:
        head = _head(connection)
        quantos = workers or head.workers or DEFAULT_WORKERS
        refeitas = retry_failed(connection)
        if not refeitas:
            raise ValueError(
                f"o experimento {name!r} não tem simulação falha ou estourada"
            )
        set_workers(
            connection, workers=quantos, scenario=_scenario(head, workers=quantos)
        )
        enqueue_comparison(connection)
    scheduler.wake()
    return read_state(name)


def extend(name: str, *, seeds: int, workers: int | None = None) -> dict:
    """Acrescenta `seeds` seeds ao mesmo banco e enfileira o experimento.

    As seeds novas continuam a contagem de onde a última parou, com o mesmo
    cenário e o mesmo código, e por isso entram no resultado ao lado das
    antigas. `workers` ausente mantém quantos o experimento já rodava.
    """
    if seeds < 1:
        raise ValueError("estender pede ao menos uma seed")
    with _idle(name) as connection:
        head = _head(connection)
        quantos = workers or head.workers or DEFAULT_WORKERS
        total = head.seeds + seeds
        extend_comparison(
            connection,
            more=seeds,
            workers=quantos,
            scenario=_scenario(head, runs=total, workers=quantos),
            steps_total=total_steps(
                _config_of(connection), seeds=total, arms=len(head.bracos)
            ),
        )
        enqueue_comparison(connection)
    scheduler.wake()
    return read_state(name)


def relabel(name: str, *, label: str | None) -> dict:
    """Renomeia o experimento. O arquivo **não** muda: ele é o endereço."""
    with _open(name) as connection:
        _head(connection)
        label_comparison(connection, label=(label or None))
    return read_state(name)


def listing() -> list[dict]:
    """Todo experimento da pasta, da mais recente para a mais antiga.

    Enumerar **não escreve**: a triagem é o cabeçalho do arquivo, 100 bytes
    lidos antes de abrir, e a abertura é `mode=ro`. Abrir para escrever ligaria
    o WAL e migraria cada arquivo da pasta, inclusive os de gigabytes, só
    porque alguém carregou a tela. Quem migra é o `rodar`, um por vez.
    """
    folder = results_dir()
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob("*.db")):
        if not recognized_bank(path):
            continue
        try:
            with reading(path) as connection:
                head = queries.comparison_head(connection)
        except sqlite3.DatabaseError:
            continue
        if head is not None:
            found.append(
                {
                    "nome": path.stem,
                    "bytes": path.stat().st_size,
                    "vivo": not nobody_running(path),
                    **asdict(head),
                }
            )
    return sorted(found, key=lambda row: row["criada_em"], reverse=True)


def read_state(name: str) -> dict:
    """O cabeçalho e o estado de cada simulação: o que a tela consulta para acompanhar."""
    path = bank_path(name)
    with _open(name) as connection:
        head = _head(connection)
        return {
            "nome": name,
            "bytes": path.stat().st_size,
            "vivo": not nobody_running(path),
            **asdict(head),
            "simulacoes": [
                asdict(row) for row in queries.simulation_heads(connection)
            ],
        }


def read_result(name: str) -> dict:
    """O cenário e o cabeçalho. As visualizações têm rota própria."""
    path = bank_path(name)
    with _open(name) as connection:
        head = _head(connection)
    return {
        "nome": name,
        "bytes": path.stat().st_size,
        "vivo": not nobody_running(path),
        **asdict(head),
    }


def read_series(name: str, *, axis: str = "overall", cuts: str = "") -> dict:
    """A série por período, já recortada em faixas e reduzida entre as seeds.

    Os cortes vêm da tela de resultados a cada pedido: o banco guarda só as
    linhas cruas, e mudar um corte não exige simular de novo.
    """
    low, high, decimals = _SCALES.get(axis, (0.0, 1.0, 0))
    parsed = _cuts(cuts)
    if axis in _SCALES:
        _check_cuts(parsed, low=low, high=high)
    with _open(name) as connection:
        _head(connection)
        return views.band_series(
            connection,
            axis=axis,
            cuts=parsed,
            low=low,
            high=high,
            decimals=decimals,
        )


def read_curve(name: str, *, axis: str, bins: int = 40) -> dict:
    """A métrica sobre uma grandeza de vida inteira, em faixas de quantil."""
    with _open(name) as connection:
        _head(connection)
        return views.quantile_curve(connection, axis=axis, bins=bins)


def read_discussion(name: str, *, figure: str) -> dict:
    """Uma figura predefinida da discussao: paineis prontos para desenhar."""
    with _open(name) as connection:
        _head(connection)
        return discussion.figure(connection, name=figure)


def read_boxes(name: str, *, baseline: str = "ranking_greedy") -> dict:
    """Uma caixa por (braço, métrica) sobre as seeds: o eixo X colapsado."""
    with _open(name) as connection:
        _head(connection)
        return views.boxes(connection, baseline=baseline)


def read_student_index(name: str, *, arm: str, seed: int) -> dict:
    """O índice da coorte medida de uma simulação: uma linha por aluno.

    Quatro consultas estreitas no lugar de um traço inteiro: o histórico de um
    aluno não precisa dos outros, e baixar a simulação toda para desenhar uma
    pessoa custava dezenas de megabytes por visualização.
    """
    with _open(name) as connection:
        _head(connection)
        simulation = queries.simulation_of(connection, arm=arm, seed=seed)
        return _addressed(arm, seed, simulation) | queries.student_index(
            connection, simulation_id=simulation
        )


def read_discipline_index(name: str, *, arm: str, seed: int) -> dict:
    """O índice da oferta de uma simulação: uma linha por disciplina."""
    with _open(name) as connection:
        _head(connection)
        simulation = queries.simulation_of(connection, arm=arm, seed=seed)
        return _addressed(arm, seed, simulation) | queries.discipline_index(
            connection, simulation_id=simulation
        )


def read_student_trace(name: str, student: str, *, arm: str, seed: int) -> dict:
    """O histórico de um aluno, sem os períodos em que ele não pediu nada."""
    with _open(name) as connection:
        _head(connection)
        return queries.student_trace(
            connection,
            simulation_id=queries.simulation_of(connection, arm=arm, seed=seed),
            student=student,
        )


def read_discipline_trace(name: str, discipline: str, *, arm: str, seed: int) -> dict:
    """O histórico de uma disciplina: o período, as turmas e quem pediu."""
    with _open(name) as connection:
        _head(connection)
        return queries.discipline_trace(
            connection,
            simulation_id=queries.simulation_of(connection, arm=arm, seed=seed),
            discipline=discipline,
        )


def _addressed(arm: str, seed: int, simulation: int) -> dict:
    """Quem é a simulação que o índice descreve."""
    return {"braco": arm, "seed": seed, "simulacao": simulation}


def delete(name: str) -> None:
    """Apaga o arquivo. Não abre o banco: o arquivo **é** o experimento.

    Depois que o experimento termina ninguém segura o arquivo, e o `unlink` passa.
    Com ela em curso o laço segura, o sistema recusa, e isso vira 409. No Linux,
    que deixa apagar arquivo aberto, o laço seguiria escrevendo num inode já
    sem nome e o trabalho se perderia em silêncio — lá a garantia é a pausa.
    """
    path = bank_path(name)
    if not path.exists():
        raise Missing(name)
    if not recognized_bank(path):
        raise Missing(name)
    for extra in (
        path,
        *(path.with_name(path.name + s) for s in ("-wal", "-shm", ".lock")),
    ):
        try:
            extra.unlink()
        except FileNotFoundError:
            pass
        except OSError as erro:
            raise Running(
                f"o experimento {name!r} está em uso: pause antes de apagar ({erro})"
            ) from erro


_SCALES = {"grade_average": (0.0, 10.0, 1), "demand": (0.0, 1.0, 2)}
"""O domínio e a casa decimal com que o rótulo da faixa se escreve."""

MAX_BANDS = 6
MAX_CUTS = MAX_BANDS - 1


def _open(name: str):
    path = bank_path(name)
    if not path.exists():
        raise Missing(name)
    return store(path, create=False)


def _idle(name: str):
    """Abre o banco que ninguém está rodando: mexer na fila em voo é corrida."""
    path = bank_path(name)
    if not path.exists():
        raise Missing(name)
    if not nobody_running(path):
        raise Running(f"o experimento {name!r} está rodando: pause antes")
    return store(path, create=False)


def _scenario(head, **changes) -> str:
    """O cenário gravado com campos trocados. É dele que a tela relê o pedido."""
    return json.dumps(
        {**json.loads(head.cenario), **changes}, ensure_ascii=False
    )


def _cuts(raw: str) -> tuple[float, ...]:
    if not raw.strip():
        return ()
    try:
        return tuple(float(part) for part in raw.split(",") if part.strip())
    except ValueError as erro:
        raise ValueError(f"cortes inválidos: {raw!r}") from erro


def _check_cuts(cuts: tuple[float, ...], *, low: float, high: float) -> None:
    """Os cortes de um eixo: distintos, dentro do domínio, e no teto."""
    if len(cuts) > MAX_CUTS:
        raise ValueError(
            f"os cortes são no máximo {MAX_CUTS}, que abrem {MAX_BANDS} faixas"
        )
    if len(set(cuts)) != len(cuts):
        raise ValueError("há cortes repetidos")
    for cut in cuts:
        if not math.isfinite(cut) or not low < cut < high:
            raise ValueError(
                f"os cortes devem ficar entre {low:g} e {high:g}, "
                f"exclusive: {cut:g} está fora"
            )


def _head(connection):
    head = queries.comparison_head(connection)
    if head is None:
        raise Missing("o banco não tem experimento")
    return head


def _config_of(connection) -> SimulationConfig:
    return build_config(CompareRequest(**json.loads(_head(connection).cenario)))


def _free_name() -> str:
    """O primeiro nome livre. Dois experimentos no mesmo segundo acontecem."""
    moment = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    candidate, index = f"{PREFIX}{moment}", 2
    while bank_path(candidate).exists():
        candidate = f"{PREFIX}{moment}-{index}"
        index += 1
    return candidate
