"""Lock de execução por PID: impede duas execuções no mesmo banco ao mesmo tempo."""

from __future__ import annotations

import os
from pathlib import Path


class LockBusyError(RuntimeError):
    def __init__(self, path: Path, pid: int) -> None:
        super().__init__(f"já existe uma execução ativa (PID {pid}). Lock: {path}")
        self.pid = pid


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # existe, mas é de outro usuário
        return True
    except OSError:
        return False
    return True


class PidLock:
    """Arquivo com o PID do dono. Lock de processo morto é retomado sozinho."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.acquired = False

    def acquire(self) -> "PidLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                try:
                    owner = int(self.path.read_text().strip() or 0)
                except (ValueError, OSError):
                    owner = 0
                if owner and owner != os.getpid() and _pid_alive(owner):
                    raise LockBusyError(self.path, owner)
                self.path.unlink(missing_ok=True)  # lock órfão: dono morreu
                continue
            with os.fdopen(fd, "w") as fh:
                fh.write(str(os.getpid()))
            self.acquired = True
            return self
        raise LockBusyError(self.path, -1)

    def release(self) -> None:
        if self.acquired:
            try:
                if self.path.read_text().strip() == str(os.getpid()):
                    self.path.unlink()
            except OSError:
                pass
            self.acquired = False

    def __enter__(self) -> "PidLock":
        return self.acquire()

    def __exit__(self, *exc) -> None:
        self.release()
