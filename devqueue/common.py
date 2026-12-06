from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any

MAX_MESSAGE = 2 * 1024 * 1024


def state_directory(value: str | None = None) -> Path:
    if value or os.environ.get("DEVQUEUE_STATE_DIR"):
        return Path(value or os.environ["DEVQUEUE_STATE_DIR"]).expanduser().resolve()
    base = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state")))
    return (base / "devqueue").expanduser().resolve()


def config_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "devqueue/config.json"


def bypass_path(state_dir: Path) -> Path:
    return state_dir / "bypass"


def bypass_enabled(state_dir: Path | str | None) -> bool:
    """True while coordination is switched off: commands run directly instead of through the queue."""
    return bool(state_dir) and bypass_path(Path(state_dir)).exists()


def set_bypass(state_dir: Path, on: bool) -> None:
    path = bypass_path(state_dir)
    if on:
        state_dir.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
    else:
        path.unlink(missing_ok=True)


def load_config() -> dict[str, Any]:
    path = config_path()
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Configuration must be an object: {path}")
    return value


def rpc(state_dir: Path, request: dict[str, Any], timeout: float = 10) -> Any:
    payload = json.dumps(request, ensure_ascii=False).encode() + b"\n"
    if len(payload) > MAX_MESSAGE:
        raise ValueError("Request is too large (maximum 2 MiB including environment).")
    address = str(state_dir / "queue.sock")
    if len(os.fsencode(address)) > 100:
        raise ValueError("State directory is too long for a Unix socket; use --state-dir with a shorter path.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.connect(address)
        except (ConnectionRefusedError, FileNotFoundError) as exc:
            raise RuntimeError("DevQueue is not running. Start 'devq serve' or 'devq service-install'.") from exc
        sock.sendall(payload)
        with sock.makefile("rb") as stream:
            raw = stream.readline(MAX_MESSAGE + 1)
    if len(raw) > MAX_MESSAGE or not raw.endswith(b"\n"):
        raise RuntimeError("Invalid response from the local daemon.")
    response = json.loads(raw)
    if not response.get("ok"):
        raise RuntimeError(response.get("error", "Unknown daemon error"))
    return response["result"]


def human_bytes(value: int | None) -> str:
    if value is None:
        return "—"
    number = float(value)
    for suffix in ("B", "MiB", "GiB", "TiB"):
        if suffix == "B":
            if number < 1024 * 1024:
                return f"{number / 1024:.0f} KiB"
            number /= 1024 * 1024
        elif number < 1024 or suffix == "TiB":
            return f"{number:.1f} {suffix}"
        else:
            number /= 1024
    return str(value)  # pragma: no cover - the TiB branch above always returns
