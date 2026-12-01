"""What every benchmark result records about where it ran, so numbers are never quoted
without their context."""

import os
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

REPO = Path(__file__).resolve().parents[1]


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def git_commit() -> str:
    """Read the commit from .git directly: the benchmark container has no git binary."""
    head = _read(str(REPO / ".git" / "HEAD"))
    if head is None:
        return "unknown"
    if not head.startswith("ref: "):
        return head
    ref = head.removeprefix("ref: ")
    commit = _read(str(REPO / ".git" / ref))
    if commit:
        return commit
    packed = _read(str(REPO / ".git" / "packed-refs")) or ""
    for line in packed.splitlines():
        if line.endswith(f" {ref}"):
            return line.split(" ", 1)[0]
    return "unknown"


def _cpu_model() -> str:
    for line in (_read("/proc/cpuinfo") or "").splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return platform.processor() or "unknown"


def _memory_gb() -> float | None:
    for line in (_read("/proc/meminfo") or "").splitlines():
        if line.startswith("MemTotal:"):
            return round(int(line.split()[1]) / 1024**2, 1)
    return None


def _cgroup_limits() -> dict[str, str | None]:
    return {
        "cpu.max": _read("/sys/fs/cgroup/cpu.max"),
        "memory.max": _read("/sys/fs/cgroup/memory.max"),
    }


async def collect(conn: AsyncConnection) -> dict[str, Any]:
    async def scalar(sql: str) -> Any:
        return await conn.scalar(text(sql))

    return {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "machine": {
            "cpu_model": _cpu_model(),
            "logical_cpus_visible": os.cpu_count(),
            "memory_gb_visible": _memory_gb(),
            "kernel": platform.platform(),
            "note": "Measured inside Docker; CPU and memory are what the Docker VM exposes.",
        },
        "runner_cgroup": _cgroup_limits(),
        "database": {
            "container_limits": {
                "cpus": os.environ.get("BENCH_DB_CPUS", "unknown"),
                "memory": os.environ.get("BENCH_DB_MEMORY", "unknown"),
            },
            "postgres": await scalar("SHOW server_version"),
            "timescaledb": await scalar(
                "SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'"
            ),
            "shared_buffers": await scalar("SHOW shared_buffers"),
            "max_connections": await scalar("SHOW max_connections"),
            "events_rows_estimate": await scalar("SELECT approximate_row_count('events')"),
        },
    }
