"""Roda um banco de comparação até a fila esvaziar.

É a porta de entrada do processo que a API lança, e também o jeito de rodar uma
comparação longa à mão. Quem cria o banco é a API; aqui só se esvazia a fila.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .api.schemas import CompareRequest
from .api.service import build_config
from .comparison import DEFAULT_WORKERS
from .store import queries, run_into_store, store
from .store.lifecycle import Claim, Progress

__all__ = ["main"]


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m leilao.cli",
        description=(
            "Roda as simulações que faltam num banco de comparação, gravando "
            "nele mesmo. Serve de começo e de retomada."
        ),
    )
    parser.add_argument(
        "--bank",
        required=True,
        type=Path,
        metavar="ARQUIVO",
        help="o .db da comparação, em resultados/",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        metavar="N",
        help=(
            f"Quantas simulações ao mesmo tempo (padrão: {DEFAULT_WORKERS}). "
            "No cenário cheio cada uma pede uns 1,3 GB (Python mais o CBC) e "
            "elas picam juntas: o teto é a memória livre, não os núcleos. "
            "1 roda em linha, sem paralelismo."
        ),
    )
    return parser.parse_args(argv)


def _minutes(since: float) -> str:
    return f"{(time.perf_counter() - since) / 60:.1f}".replace(".", ",")


def _progress(started: float):
    def report(claim: Claim, progress: Progress) -> None:
        feito = progress.concluida + progress.falhou + progress.estourou
        print(
            f"[{feito:>3}/{progress.total}] {claim.arm} seed {claim.seed}"
            f" — {_minutes(started)} min",
            flush=True,
        )

    return report


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    bank = args.bank
    if not bank.is_file():
        raise SystemExit(f"não achei o banco em {bank}")

    started = time.perf_counter()
    with store(bank, create=False) as connection:
        head = queries.comparison_head(connection)
        if head is None:
            raise SystemExit(f"{bank} não tem comparação")
        config = build_config(CompareRequest(**json.loads(head.cenario)))
        print(
            f"{bank.name}: {head.seeds} seeds × {len(head.bracos)} braços,"
            f" {args.workers} por vez",
            flush=True,
        )
        try:
            progress = run_into_store(
                connection,
                config=config,
                bank=bank,
                workers=args.workers,
                on_done=_progress(started),
            )
        except KeyboardInterrupt:
            print("\ninterrompido — o que fechou está gravado.", file=sys.stderr)
            return 130

    print(
        f"\n{_minutes(started)} min — {progress.concluida} concluídas,"
        f" {progress.pendente} na fila"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
