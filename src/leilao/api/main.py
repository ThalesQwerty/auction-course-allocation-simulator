"""Ponte FastAPI entre o motor Python e a interface web."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from ..config import DEFAULT_WORKERS, MAX_WORKERS
from ..playground import PlaygroundClass, PlaygroundStudent, run_playground
from ..store import discussion
from . import comparisons
from .scheduler import scheduler
from .schemas import (
    CompareRequest,
    PlaygroundClosingOut,
    PlaygroundGradeOut,
    PlaygroundRequest,
    PlaygroundResponse,
    PlaygroundRoundOut,
    PlaygroundRoundStudentOut,
)

app = FastAPI(
    title="Leilão por Créditos — API",
    description="Ponte entre o motor de simulação (Python) e a interface de configuração/simulação (TypeScript).",
    version="0.1.0",
)

POLLED = re.compile(r"^/experimentos/[^/]+$")


class QuietPolling(logging.Filter):
    """Tira do access log a consulta de acompanhamento.

    A tela a repete a cada segundo enquanto um experimento roda, e uma linha
    por segundo afogaria no terminal o progresso que o motor imprime. As outras
    requisições continuam aparecendo, inclusive as que falham.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 3:
            return True
        return not (args[1] == "GET" and POLLED.match(str(args[2])))


logging.getLogger("uvicorn.access").addFilter(QuietPolling())

app.add_middleware(GZipMiddleware, minimum_size=1024)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str | int]:
    """Vivo, e quantos workers esta máquina admite: é o teto do formulário."""
    return {
        "status": "ok",
        "workers_max": MAX_WORKERS,
        "workers_padrao": DEFAULT_WORKERS,
    }


@app.get("/experimentos")
def comparison_list() -> list[dict]:
    """Todos os experimentos, da mais recente para a mais antiga."""
    return comparisons.listing()


@app.post("/experimentos", status_code=201)
def comparison_create(req: CompareRequest, rotulo: str | None = None) -> dict:
    """Cria o experimento e a fila de simulações. **Não roda nada.**"""
    try:
        return comparisons.create(req, label=rotulo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/experimentos/{name}")
def comparison_state(name: str) -> dict:
    """Cabeçalho, estado de cada simulação e progresso. Serve para acompanhar."""
    return _bank(comparisons.read_state, name)


@app.get("/experimentos/{name}/resultado")
def comparison_result(name: str) -> dict:
    """O cenário e o cabeçalho. As visualizações têm rota própria."""
    return _bank(comparisons.read_result, name)


@app.get("/experimentos/{name}/series")
def comparison_series(
    name: str, eixo: str = "overall", cortes: str = ""
) -> dict:
    """A série por período, recortada em faixas e reduzida entre as seeds.

    O SQL agrupa e tira a média sobre os milhões de linhas de `aluno_periodo`;
    o Python só dobra as seeds em mediana e interquartil, porque o SQLite não
    tem `PERCENTILE` e ali já são poucas linhas.
    """
    return _bank(comparisons.read_series, name, axis=eixo, cuts=cortes)


@app.get("/experimentos/{name}/curva")
def comparison_curve(name: str, eixo: str, pontos: int = 40) -> dict:
    """A métrica sobre CR final ou intensidade de demanda, por quantil."""
    return _bank(comparisons.read_curve, name, axis=eixo, bins=pontos)


@app.get("/experimentos/{name}/caixas")
def comparison_boxes(name: str, base: str = "ranking_greedy") -> dict:
    """Uma caixa por (braço, métrica) sobre as seeds: o eixo X colapsado."""
    return _bank(comparisons.read_boxes, name, baseline=base)


@app.get("/experimentos/{name}/discussao")
def comparison_discussion(name: str, figura: str) -> dict:
    """Uma das figuras da discussao, pelo nome: a consulta ja vem reduzida."""
    return _bank(comparisons.read_discussion, name, figure=figura)


@app.get("/figuras")
def discussion_figures() -> list[str]:
    """Os nomes de figura que a rota de discussao aceita."""
    return list(discussion.FIGURES)


@app.get("/experimentos/{name}/traco/alunos")
def comparison_student_index(name: str, braco: str, seed: int = 1) -> dict:
    """O índice da coorte medida: uma linha por aluno, pronta para a tabela."""
    return _bank(comparisons.read_student_index, name, arm=braco, seed=seed)


@app.get("/experimentos/{name}/traco/disciplinas")
def comparison_discipline_index(name: str, braco: str, seed: int = 1) -> dict:
    """O índice da oferta: uma linha por disciplina, não por turma."""
    return _bank(comparisons.read_discipline_index, name, arm=braco, seed=seed)


@app.get("/experimentos/{name}/traco/aluno/{student}")
def comparison_student_trace(
    name: str, student: str, braco: str, seed: int = 1
) -> dict:
    """O histórico de um aluno, sem os períodos em que ele não pediu nada."""
    return _bank(
        comparisons.read_student_trace, name, student, arm=braco, seed=seed
    )


@app.get("/experimentos/{name}/traco/disciplina/{discipline}")
def comparison_discipline_trace(
    name: str, discipline: str, braco: str, seed: int = 1
) -> dict:
    """O histórico de uma disciplina: o período, as turmas e quem pediu."""
    return _bank(
        comparisons.read_discipline_trace, name, discipline, arm=braco, seed=seed
    )


@app.post("/experimentos/{name}/rodar", status_code=202)
def comparison_run(name: str) -> dict:
    """Põe na fila. O escalonador lança um experimento por vez, na ordem dela."""
    return _bank(comparisons.run, name)


@app.post("/experimentos/{name}/pausar")
def comparison_pause(name: str) -> dict:
    """Pede a pausa. O laço termina a seed em voo nos dois braços e para."""
    return _bank(comparisons.pause, name)


@app.post("/experimentos/{name}/interromper")
def comparison_interrupt(name: str) -> dict:
    """Mata o processo agora, descartando a simulação em voo."""
    return _bank(comparisons.interrupt, name)


@app.post("/experimentos/{name}/refazer", status_code=202)
def comparison_retry(name: str, workers: int | None = None) -> dict:
    """Devolve à fila o que falhou ou estourou e põe o experimento na fila."""
    return _bank(comparisons.retry, name, workers=workers)


@app.post("/experimentos/{name}/estender", status_code=202)
def comparison_extend(name: str, seeds: int, workers: int | None = None) -> dict:
    """Acrescenta seeds ao mesmo banco, a partir da última, e põe na fila."""
    return _bank(comparisons.extend, name, seeds=seeds, workers=workers)


@app.patch("/experimentos/{name}")
def comparison_relabel(name: str, rotulo: str | None = None) -> dict:
    """Troca o rótulo. O arquivo continua sendo o endereço do experimento."""
    return _bank(comparisons.relabel, name, label=rotulo)


@app.delete("/experimentos/{name}", status_code=204)
def comparison_delete(name: str) -> Response:
    """Apaga o experimento e, em cascata, as oito tabelas de detalhe."""
    _bank(comparisons.delete, name)
    return Response(status_code=204)


def _bank(action, *args, **kwargs):
    """Traduz o que as funções de banco levantam para o que o HTTP diz."""
    try:
        return action(*args, **kwargs)
    except comparisons.Running as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except comparisons.Missing as exc:
        raise HTTPException(
            status_code=404, detail=f"não há experimento {exc}"
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="não há banco de experimentos") from exc


@app.post("/playground", response_model=PlaygroundResponse)
def playground(req: PlaygroundRequest) -> PlaygroundResponse:
    try:
        result = run_playground(
            mechanism=req.mechanism,
            rounds=req.rounds,
            seed=req.seed,
            mode_grade=req.mode_grade,
            zero_rate=req.zero_rate,
            max_rate=req.max_rate,
            classes=[
                PlaygroundClass(c.name, c.seats, c.hours, c.discipline)
                for c in req.classes
            ],
            students=[
                PlaygroundStudent(
                    s.id,
                    s.credits,
                    s.cr,
                    s.max_hours,
                    s.utilities,
                    tuple(s.eligible),
                    availability=s.availability,
                    selectivity=s.selectivity,
                )
                for s in req.students
            ],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"falha no playground: {exc}") from exc

    return PlaygroundResponse(
        rounds=[
            PlaygroundRoundOut(
                number=round_.number,
                prices=round_.prices,
                students=[
                    PlaygroundRoundStudentOut(
                        id=student.id,
                        bids=student.bids,
                        utilities=student.utilities,
                        won=list(student.won),
                        remaining_hours=student.remaining_hours,
                        remaining_credits=student.remaining_credits,
                    )
                    for student in round_.students
                ],
            )
            for round_ in result.rounds
        ],
        closing=[
            PlaygroundClosingOut(
                student_id=row.student_id,
                load=row.load,
                retained=list(row.retained),
                discarded=list(row.discarded),
            )
            for row in result.closing
        ],
        grades=[
            PlaygroundGradeOut(
                student_id=grade.student_id,
                name=grade.name,
                grade=grade.grade,
            )
            for grade in result.grades
        ],
    )


@app.on_event("startup")
def _start_scheduler() -> None:
    """Reconcilia o que ficou de uma queda e abre a fila."""
    scheduler.reconcile()
    scheduler.start()


@app.on_event("shutdown")
def _stop_scheduler() -> None:
    """Para de lançar. O processo em curso segue vivo, e é retomável."""
    scheduler.stop()


def main() -> None:
    """Entry point do comando `dev` (ver pyproject.toml)."""
    uvicorn.run("leilao.api.main:app", host="127.0.0.1", port=8000, reload=True)
