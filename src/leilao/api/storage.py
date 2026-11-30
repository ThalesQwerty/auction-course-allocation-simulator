"""Onde moram os bancos dos experimentos."""
from __future__ import annotations

import os
from pathlib import Path

__all__ = ["results_dir"]


def results_dir() -> Path:
    return Path(os.environ.get("LEILAO_RESULTS_DIR", "resultados"))
