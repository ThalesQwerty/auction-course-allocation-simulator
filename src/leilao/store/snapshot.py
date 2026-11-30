"""A cópia do código que um experimento rodou.

Uma execução longa é pausada, retomada e pausada de novo, e entre uma e outra o
código muda. Sem fixar, o mesmo experimento sai de dois códigos, o que atinge
"dois mecanismos, um cenário" e não fica registrado em lugar nenhum. O snapshot
é um pool por conteúdo: experimentos do mesmo código dividem a mesma pasta, e o
hash é a procedência.
"""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

__all__ = ["POOL", "code_hash", "snapshot_path", "take_snapshot"]

POOL = ".codigo"
"""A pasta do pool, dentro da pasta de resultados."""

PACKAGE = Path(__file__).resolve().parent.parent
"""A raiz do pacote `leilao`, que é o que se copia."""

HASH_LENGTH = 16


def _sources(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def code_hash(root: Path | None = None) -> str:
    """O hash do conteúdo de todo `.py` do pacote, caminho a caminho."""
    root = root or PACKAGE
    digest = hashlib.sha256()
    for source in _sources(root):
        digest.update(source.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(source.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()[:HASH_LENGTH]


def snapshot_path(results_dir: Path, digest: str) -> Path:
    """Onde mora o snapshot: a pasta que vai no `PYTHONPATH` do filho."""
    return Path(results_dir) / POOL / digest


def take_snapshot(results_dir: Path, root: Path | None = None) -> tuple[str, Path]:
    """Garante o snapshot do código corrente e devolve `(hash, pasta)`.

    Não apaga nada: são centenas de KB por código distinto, contra megabytes de
    banco, e apagar um snapshot que algum banco ainda referencia tiraria a
    procedência de um experimento concluído.
    """
    root = root or PACKAGE
    digest = code_hash(root)
    destination = snapshot_path(results_dir, digest)
    marker = destination / ".pronto"
    if marker.exists():
        return digest, destination

    staging = destination.with_name(f"{digest}.parcial")
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    package = staging / root.name
    for source in _sources(root):
        target = package / source.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    marker_staging = staging / ".pronto"
    marker_staging.write_text(digest, encoding="utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        staging.rename(destination)
    except OSError:
        # Outro processo chegou primeiro: o conteúdo é o mesmo, pelo hash.
        shutil.rmtree(staging, ignore_errors=True)
    return digest, destination
