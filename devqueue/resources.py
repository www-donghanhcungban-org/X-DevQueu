"""Read-only memory admission policy for the managed heavy/common lanes.

The 70/30 split is an admission budget, not an assertion that existing memory
can be moved between processes.  This module never reclaims memory, reduces a
running job's limit, or kills a process.  Measurements are instantaneous: other
processes can allocate memory after admission, so these checks do not reserve
physical pages or guarantee freedom from a future OOM.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_DOWN, localcontext
from pathlib import Path
import re
from typing import Any


MIB = 1024**2
GIB = 1024**3
DEFAULT_MIN_JOB_BYTES = 256 * MIB
MIN_DEFAULT_RESERVE_BYTES = 512 * MIB
_PRIVATE_SLICE_PARTS = frozenset({"devqueue.slice", "devqueue-common.slice", "devqueue-heavy.slice"})


class ResourceReadError(RuntimeError):
    """A trustworthy live memory measurement could not be obtained."""


def parse_size(text: str) -> int:
    """Parse a nonnegative byte size, treating K/M/G and KiB/MiB/GiB as binary.

    Fractions are accepted and rounded down to a whole byte.  Percentages and
    scientific notation are deliberately excluded.  Zero is useful for an
    explicitly configured reserve; job submission separately requires a
    positive request.
    """
    if not isinstance(text, str) or len(text) > 128:
        raise ValueError("Memory size must be a string such as 512M or 4GiB")
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?|\.\d+)\s*([A-Za-z]*)\s*", text)
    if match is None:
        raise ValueError("Invalid memory size; use bytes, 512M, 4G, or 1.5GiB")
    number, unit = match.groups()
    multipliers: dict[str, int] = {"": 1, "b": 1}
    for exponent, prefix in enumerate("kmgtpe", start=1):
        for suffix in ("", "b", "ib"):
            multipliers[prefix + suffix] = 1024**exponent
    multiplier = multipliers.get(unit.lower())
    if multiplier is None:
        raise ValueError(f"Unknown memory unit: {unit}")
    try:
        with localcontext() as context:
            context.prec = max(40, len(number) + 24)
            amount = Decimal(number)
            result = int((amount * multiplier).to_integral_value(rounding=ROUND_DOWN))
    except (InvalidOperation, ValueError, OverflowError) as exc:  # pragma: no cover - defence in depth: the regex admits only valid decimals
        raise ValueError("Invalid memory size") from exc
    if result > 2**63 - 1:
        raise ValueError("Memory size exceeds the supported signed 64-bit byte count")
    if result == 0 and amount != 0:
        raise ValueError("Memory size is smaller than one byte")
    return result


def _nonnegative_integer(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer byte count")


def calculate_memory_budget(
    total: int,
    available: int,
    ancestor_headroom: int | None = None,
    common_usage: int = 0,
    reserve: int | None = None,
    min_job_bytes: int = DEFAULT_MIN_JOB_BYTES,
    ancestor_limit: int | None = None,
) -> dict[str, Any]:
    """Calculate conservative admission bytes without altering the machine.

    Available bytes are the smaller of physical MemAvailable and every finite
    ancestor's remaining allowance.  Reserve and unused common-lane headroom
    are then subtracted once.  An oversized existing common lane makes new
    heavy jobs wait; it is never forcibly shrunk.
    """
    for name, value in (("total", total), ("available", available), ("common_usage", common_usage)):
        _nonnegative_integer(name, value)
    for name, value in (("ancestor_headroom", ancestor_headroom), ("ancestor_limit", ancestor_limit), ("reserve", reserve)):
        if value is not None:
            _nonnegative_integer(name, value)
    _nonnegative_integer("min_job_bytes", min_job_bytes)
    if min_job_bytes == 0:
        raise ValueError("min_job_bytes must be positive")
    effective_total = min(total, ancestor_limit) if ancestor_limit is not None else total
    effective_available = min(available, effective_total)
    if ancestor_headroom is not None:
        effective_available = min(effective_available, ancestor_headroom)
    effective_reserve = (
        max(MIN_DEFAULT_RESERVE_BYTES, effective_total // 10) if reserve is None else reserve
    )
    budget = max(0, effective_total - effective_reserve)
    heavy_cap = budget * 70 // 100
    common_cap = budget - heavy_cap
    common_unused = max(0, common_cap - common_usage)
    allocatable = max(0, min(heavy_cap, effective_available - effective_reserve - common_unused))
    reason = ""
    if common_usage > common_cap:
        allocatable = 0
        reason = (
            f"Waiting: common sessions use {common_usage} bytes, above their "
            f"{common_cap}-byte admission budget. Existing memory will not be reclaimed."
        )
    elif budget == 0:
        reason = "Waiting: no memory budget remains after the configured reserve."
    elif allocatable < min_job_bytes:
        reason = (
            f"Waiting: {allocatable} bytes can be allocated while preserving reserve "
            f"and common-lane headroom; automatic jobs require at least {min_job_bytes} bytes."
        )
    return {
        "total": effective_total,
        "available": effective_available,
        "reserve": effective_reserve,
        "budget": budget,
        "heavy_cap": heavy_cap,
        "common_cap": common_cap,
        "common_usage": common_usage,
        "common_unused": common_unused,
        "allocatable": allocatable,
        "reason": reason,
        "physical_total": total,
        "physical_available": available,
        "ancestor_limit": ancestor_limit,
        "ancestor_headroom": ancestor_headroom,
        "minimum_job_bytes": min_job_bytes,
        "error": None,
    }


def _memory_info(proc_dir: Path) -> tuple[int, int]:
    values: dict[str, int] = {}
    try:
        contents = (proc_dir / "meminfo").read_text(encoding="ascii")
    except (OSError, UnicodeError) as exc:
        raise ResourceReadError(f"Cannot read /proc/meminfo: {exc}") from exc
    for line in contents.splitlines():
        key, separator, rest = line.partition(":")
        if not separator or key not in {"MemTotal", "MemAvailable"}:
            continue
        parts = rest.split()
        try:
            if len(parts) != 2 or parts[1] != "kB":
                raise ValueError("expected kB units")
            values[key] = int(parts[0]) * 1024
            _nonnegative_integer(key, values[key])
        except (IndexError, ValueError) as exc:
            raise ResourceReadError(f"Invalid {key} measurement in /proc/meminfo") from exc
    if "MemTotal" not in values or "MemAvailable" not in values or values["MemTotal"] <= 0:
        raise ResourceReadError("MemTotal and MemAvailable are required for memory admission")
    return values["MemTotal"], values["MemAvailable"]


def memory_effective_limits(
    *,
    proc_dir: Path = Path("/proc"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    current_cgroup: Path | None = None,
) -> tuple[int | None, int | None]:
    """Return (smallest ancestor hard limit, smallest ancestor headroom).

    ``None`` means no finite limit was found in the visible cgroup hierarchy.
    The private DevQueue subtree is excluded so a lane's own limit never
    becomes the budget for the whole machine.  Injected directories support
    deterministic tests.  Production callers should run outside the lanes.
    """
    proc_dir, cgroup_root = Path(proc_dir), Path(cgroup_root).absolute()
    if not (cgroup_root / "cgroup.controllers").is_file():
        raise ResourceReadError("A readable cgroup v2 hierarchy is required")
    if current_cgroup is None:
        try:
            contents = (proc_dir / "self" / "cgroup").read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ResourceReadError(f"Cannot read current cgroup membership: {exc}") from exc
        membership = next((line[3:] for line in contents.splitlines() if line.startswith("0::")), None)
        if membership is None or not membership.startswith("/"):
            raise ResourceReadError("Current cgroup v2 membership was not found")
        relative = Path(membership.lstrip("/"))
        if ".." in relative.parts:
            raise ResourceReadError("Invalid cgroup membership path")
        current_cgroup = cgroup_root / relative
    else:
        current_cgroup = Path(current_cgroup).absolute()
    try:
        current_cgroup.relative_to(cgroup_root)
    except ValueError as exc:
        raise ResourceReadError("Current cgroup is outside the configured cgroup mount") from exc
    if not current_cgroup.is_dir():
        raise ResourceReadError("Current cgroup directory is unavailable")
    effective_limit: int | None = None
    effective_headroom: int | None = None
    path = current_cgroup
    while True:
        relative_parts = path.relative_to(cgroup_root).parts
        if not _PRIVATE_SLICE_PARTS.intersection(relative_parts):
            try:
                maximum = (path / "memory.max").read_text(encoding="ascii").strip()
            except FileNotFoundError:
                # The root cgroup has no memory.max; ancestors may also lack a
                # memory controller while a higher ancestor still constrains it.
                maximum = "max"
            except (OSError, UnicodeError) as exc:
                raise ResourceReadError(f"Cannot read ancestor memory limit: {exc}") from exc
            if maximum != "max":
                try:
                    limit = int(maximum)
                    current = int((path / "memory.current").read_text(encoding="ascii").strip())
                    _nonnegative_integer("memory.max", limit)
                    _nonnegative_integer("memory.current", current)
                except (OSError, UnicodeError, ValueError) as exc:
                    raise ResourceReadError(f"Cannot read ancestor memory allowance: {exc}") from exc
                headroom = max(0, limit - current)
                effective_limit = limit if effective_limit is None else min(effective_limit, limit)
                effective_headroom = headroom if effective_headroom is None else min(effective_headroom, headroom)
        if path == cgroup_root:
            break
        path = path.parent
    return effective_limit, effective_headroom


class MemoryPolicy:
    def __init__(
        self,
        reserve_bytes: int | None = None,
        min_job_bytes: int = DEFAULT_MIN_JOB_BYTES,
        *,
        proc_dir: Path = Path("/proc"),
        cgroup_root: Path = Path("/sys/fs/cgroup"),
    ) -> None:
        if reserve_bytes is not None:
            _nonnegative_integer("reserve_bytes", reserve_bytes)
        _nonnegative_integer("min_job_bytes", min_job_bytes)
        if min_job_bytes == 0:
            raise ValueError("min_job_bytes must be positive")
        self.reserve_bytes = reserve_bytes
        self.min_job_bytes = min_job_bytes
        self.proc_dir = Path(proc_dir)
        self.cgroup_root = Path(cgroup_root)

    def snapshot(self, common_usage: int = 0) -> dict[str, Any]:
        try:
            total, available = _memory_info(self.proc_dir)
            ancestor_limit, headroom = memory_effective_limits(
                proc_dir=self.proc_dir, cgroup_root=self.cgroup_root
            )
            return calculate_memory_budget(
                total,
                available,
                ancestor_headroom=headroom,
                common_usage=common_usage,
                reserve=self.reserve_bytes,
                min_job_bytes=self.min_job_bytes,
                ancestor_limit=ancestor_limit,
            )
        except (ResourceReadError, OSError, ValueError) as exc:
            # Fail closed: the scheduler can report and retry this reason,
            # but it cannot grant a positive allowance using missing data.
            result = calculate_memory_budget(
                0, 0, common_usage=max(0, common_usage) if type(common_usage) is int else 0,
                reserve=self.reserve_bytes, min_job_bytes=self.min_job_bytes,
            )
            result["error"] = str(exc)
            result["reason"] = f"Waiting: live memory admission could not be checked: {exc}"
            return result

    def admit(
        self, requested_bytes: int | None, common_usage: int = 0, committed: int = 0, slots: int = 1
    ) -> tuple[int | None, str]:
        """Admit one heavy job. ``committed`` is memory already granted to other heavy jobs;
        a job without an explicit request gets at most ``heavy_cap // slots``."""
        if requested_bytes is not None:
            _nonnegative_integer("requested_bytes", requested_bytes)
            if requested_bytes == 0:
                raise ValueError("Requested memory must be positive")
        snapshot = self.snapshot(common_usage)
        if snapshot["error"]:
            return None, snapshot["reason"]
        allocatable = max(0, min(snapshot["allocatable"], snapshot["heavy_cap"] - committed))
        if allocatable < snapshot["allocatable"]:
            snapshot["reason"] = snapshot["reason"] or (
                f"Waiting: {committed} bytes are already granted to other heavy jobs."
            )
        snapshot["allocatable"] = allocatable
        if requested_bytes is not None:
            if requested_bytes > snapshot["heavy_cap"]:
                return None, (
                    f"Requested {requested_bytes} bytes exceeds the heavy-lane cap of "
                    f"{snapshot['heavy_cap']} bytes. Reduce the request or change the machine budget."
                )
            if requested_bytes <= snapshot["allocatable"]:
                return requested_bytes, ""
            return None, snapshot["reason"] or (
                f"Waiting: requested {requested_bytes} bytes, but only "
                f"{snapshot['allocatable']} bytes are currently allocatable."
            )
        if snapshot["allocatable"] >= self.min_job_bytes:
            return min(snapshot["allocatable"], max(self.min_job_bytes, snapshot["heavy_cap"] // slots)), ""
        return None, snapshot["reason"]
