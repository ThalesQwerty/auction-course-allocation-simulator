"""Quem está vivo rodando um banco.

Com o runner fora do processo da API, a API perde o "se está rodando, é este
processo". O lock é o que repõe: quem roda segura um arquivo ao lado do banco,
e quem consegue tomá-lo sabe que ninguém está vivo. Pid sozinho mente por
reuso de pid.
"""
from __future__ import annotations

import os
from pathlib import Path

__all__ = ["BankLock", "lock_path", "nobody_running", "owner_pid"]

PID_AT = 1
"""O pid mora a partir do byte 1: o byte 0 é o que fica travado, e quem não
tem o lock não consegue nem lê-lo no Windows."""

if os.name == "nt":
    import msvcrt

    def _try_lock(fd: int) -> bool:
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass

else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


def lock_path(bank: str | Path) -> Path:
    return Path(str(bank) + ".lock")


class BankLock:
    """O lock de um banco. Entra com `with`, e sai soltando."""

    def __init__(self, bank: str | Path):
        self.path = lock_path(bank)
        self._fd: int | None = None

    def acquire(self) -> bool:
        if self._fd is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR)
        if not _try_lock(fd):
            os.close(fd)
            return False
        os.lseek(fd, PID_AT, os.SEEK_SET)
        os.write(fd, str(os.getpid()).encode() + b"\n")
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is None:
            return
        _unlock(self._fd)
        os.close(self._fd)
        self._fd = None

    def __enter__(self) -> "BankLock":
        if not self.acquire():
            raise RuntimeError(f"o banco {self.path.stem} já está sendo rodado")
        return self

    def __exit__(self, *_) -> None:
        self.release()


def owner_pid(bank: str | Path) -> int | None:
    """O pid que o dono do lock deixou escrito, ou `None` se não há."""
    try:
        with open(lock_path(bank), "rb") as arquivo:
            arquivo.seek(PID_AT)
            return int(arquivo.read().strip())
    except (OSError, ValueError):
        return None


def nobody_running(bank: str | Path) -> bool:
    """Se dá para tomar o lock, ninguém está rodando o banco."""
    lock = BankLock(bank)
    if not lock.acquire():
        return False
    lock.release()
    return True
