"""Um escalonador só: nunca há dois experimentos rodando ao mesmo tempo.

A execução sai do processo da API e vira um processo próprio, lançado com
`Popen`. No Windows o filho não morre com o pai, então sobrevive ao `--reload`;
continua morrendo no `Ctrl+C` do `make dev`, que derruba o console inteiro.

A ordem da fila mora em cada banco, na coluna `fila_em`, e não num índice
central: o arquivo continua sendo o experimento, e não aparece uma segunda fonte
de verdade sobre quem está rodando.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

from ..config import DEFAULT_WORKERS
from ..store import queries
from ..store.connection import reading, recognized_bank, store
from ..store.lifecycle import (
    discard_running,
    fail_comparison,
    pause_comparison,
    stamp_code,
)
from ..store.lock import BankLock, owner_pid
from ..store.snapshot import snapshot_path, take_snapshot
from .storage import results_dir

__all__ = ["Scheduler", "scheduler"]

TICK = 1.0
"""Quanto o laço dorme quando não há nada a fazer."""


class Scheduler:
    """A thread que lança um processo por vez, na ordem de `fila_em`."""

    def __init__(self, *, workers: int = DEFAULT_WORKERS):
        self.workers = workers
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._process: subprocess.Popen | None = None
        self._name: str | None = None

    # -- ciclo de vida ----------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="escalonador", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        """Avisa que a fila mudou, para não esperar o tique."""
        self._wake.set()

    # -- o que a API pergunta ---------------------------------------------

    def running(self) -> str | None:
        """Qual experimento está rodando agora, por processo nosso ou de antes."""
        if self._process is not None and self._process.poll() is None:
            return self._name
        for path in _banks():
            if not _free(path):
                return path.stem
        return None

    def interrupt(self, name: str) -> bool:
        """Mata o processo do experimento. Descarta o que estava em voo."""
        morto = False
        if self._name == name and self._process is not None:
            if self._process.poll() is None:
                morto = _kill_tree(self._process.pid)
                try:
                    self._process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self._process.kill()
        else:
            morto = _kill_by_lock(_bank(name))
        self._settle(name)
        self.wake()
        return morto

    def reconcile(self) -> None:
        """Na subida da API: órfão volta a `pausada`, vivo é adotado."""
        for path in _banks():
            head = _head(path)
            if head is None or head.estado != "rodando":
                continue
            if _free(path):
                self._settle(path.stem)

    # -- o laço -----------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:  # noqa: BLE001 — a thread não pode morrer
                pass
            self._wake.wait(TICK)
            self._wake.clear()

    def _tick(self) -> None:
        if self._process is not None:
            if self._process.poll() is None:
                return
            terminou, codigo = self._name, self._process.returncode
            self._process, self._name = None, None
            self._settle(terminou, returncode=codigo)
        if self.running() is not None:
            return
        self.reconcile()
        proxima = _next_queued()
        if proxima is not None:
            self._launch(proxima)

    def _launch(self, name: str) -> None:
        bank = _bank(name)
        digest, folder = _pinned_code(bank)
        if folder is None:
            _mark_failed(
                bank,
                f"o snapshot de código {digest} não está mais em "
                f"{results_dir()}: o experimento não pode ser retomada",
            )
            return
        env = dict(os.environ)
        env["PYTHONPATH"] = str(folder)
        env["LEILAO_RESULTS_DIR"] = str(results_dir().resolve())
        self._name = name
        self._process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "leilao.cli",
                "--bank",
                str(bank),
                "--workers",
                str(self._workers_of(bank)),
            ],
            env=env,
            cwd=str(folder),
            # Sem sessão própria o `killpg` da interrupção derrubaria a API junto.
            **({} if os.name == "nt" else {"start_new_session": True}),
        )

    def _workers_of(self, bank: Path) -> int:
        """Quantos o experimento pediu. Banco anterior à v8 não tem a coluna."""
        head = _head(bank)
        pedido = head.workers if head is not None else None
        return pedido or self.workers

    def _settle(self, name: str | None, *, returncode: int | None = None) -> None:
        """Fecha o que o processo morto deixou aberto: em voo vira fila de novo."""
        if name is None:
            return
        bank = _bank(name)
        if not bank.exists() or not _free(bank):
            return
        head = _head(bank)
        if head is None or head.estado != "rodando":
            return
        with store(bank, create=False) as connection:
            discard_running(connection)
            if returncode:
                fail_comparison(
                    connection,
                    error=f"o processo terminou em código {returncode}",
                )
            else:
                pause_comparison(connection)


scheduler = Scheduler()


# -- apoio ----------------------------------------------------------------


def _banks() -> list[Path]:
    folder = results_dir()
    if not folder.is_dir():
        return []
    return [p for p in sorted(folder.glob("*.db")) if recognized_bank(p)]


def _bank(name: str) -> Path:
    return (results_dir() / f"{name}.db").resolve()


def _free(bank: Path) -> bool:
    lock = BankLock(bank)
    if not lock.acquire():
        return False
    lock.release()
    return True


def _head(bank: Path):
    try:
        with reading(bank) as connection:
            return queries.comparison_head(connection)
    except Exception:  # noqa: BLE001 — banco de versão estranha não entra na fila
        return None


def _next_queued() -> str | None:
    """A primeira da fila: `pendente` com `fila_em`, na ordem de `fila_em`."""
    fila: list[tuple[str, str]] = []
    for path in _banks():
        head = _head(path)
        if head is None or head.estado != "pendente" or not head.fila_em:
            continue
        fila.append((head.fila_em, path.stem))
    if not fila:
        return None
    return min(fila)[1]


def _pinned_code(bank: Path) -> tuple[str, Path | None]:
    """O snapshot que esto experimento roda, pinado no primeiro `rodar`."""
    head = _head(bank)
    digest = head.codigo_hash if head is not None else None
    if digest:
        folder = snapshot_path(results_dir(), digest)
        return digest, folder if (folder / ".pronto").exists() else None
    digest, folder = take_snapshot(results_dir())
    with store(bank, create=False) as connection:
        stamp_code(connection, digest=digest)
    return digest, folder


def _mark_failed(bank: Path, error: str) -> None:
    with store(bank, create=False) as connection:
        fail_comparison(connection, error=error)


def _kill_by_lock(bank: Path) -> bool:
    """Mata o dono do lock pelo pid que ele deixou escrito. Para o adotado."""
    pid = owner_pid(bank)
    return False if pid is None else _kill_tree(pid)


def _kill_tree(pid: int) -> bool:
    """Mata o processo e tudo que desceu dele.

    Com mais de um worker, quem simula são netos, e o CBC é bisneto. Matar só o
    filho deixaria o worker em voo terminar a simulação e gravá-la depois do
    `discard_running` ter apagado as linhas parciais, e aí a retomada daquela
    seed esbarraria na chave primária.
    """
    if os.name == "nt":
        acabou = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True
        )
        return acabou.returncode == 0
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError:
        return False
    return True
