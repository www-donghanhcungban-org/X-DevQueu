"""Best-effort diagnostic log for failures that are otherwise only printed to a terminal.

Entries are JSON lines in ``<state-dir>/devq.log`` (mode 0600, one rotated
backup). Only event names, tool names and error text are recorded — never
command arguments or environment values, which can contain secrets. Logging
must never change program behaviour, so every failure here is swallowed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
from typing import Any

LOG_NAME = "devq.log"
MAX_BYTES = 1024 * 1024
MAX_FIELD = 2000


def log_path(state_dir: Path) -> Path:
    return Path(state_dir) / LOG_NAME


def record(state_dir: Path, event: str, *, log_name: str = LOG_NAME, **fields: Any) -> None:
    try:
        path = Path(state_dir) / log_name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            if path.stat().st_size >= MAX_BYTES:
                os.replace(path, path.with_name(log_name + ".1"))
        except FileNotFoundError:
            pass
        entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "pid": os.getpid(), "event": event}
        entry.update({key: str(value)[:MAX_FIELD] for key, value in fields.items()})
        line = (json.dumps(entry, ensure_ascii=False) + "\n").encode()
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.write(descriptor, line)  # one O_APPEND write: safe across processes
        finally:
            os.close(descriptor)
    except Exception:
        pass


def tail(state_dir: Path, lines: int = 50, log_name: str = LOG_NAME) -> list[str]:
    """Return the newest log lines (across the rotated backup), oldest first."""
    collected: list[str] = []
    for name in (log_name + ".1", log_name):
        try:
            collected.extend((Path(state_dir) / name).read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            pass
    return collected[-max(1, lines):]
