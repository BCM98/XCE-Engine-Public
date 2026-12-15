"""Local production DAG. Only the host registers executable tools and chooses permissions."""

import json
import os
import platform
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import uuid
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from graphlib import TopologicalSorter
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from .assets import atomic, canonical, digest, fingerprint

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Mode = Literal["no_ai", "local_only"]


class Empty(BaseModel):
    """Subclass to define a host-owned tool's arguments."""

    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class Node(Empty):
    id: Name
    tool: Name | None = None
    capability: Name | None = None
    needs: list[Name] = Field(default_factory=list, max_length=64)
    params: dict[Name, JsonValue] = Field(default_factory=dict, max_length=64)
    retries: int = Field(default=0, ge=0, le=2)
    timeout_s: int | None = Field(default=None, ge=1, le=86400)

    @model_validator(mode="after")
    def validate_route(self) -> Self:
        if not (self.tool or self.capability):
            raise ValueError("missing route")
        return self


class Workflow(Empty):
    version: Literal["4.0"]
    nodes: list[Node] = Field(min_length=1, max_length=64)


class TransientError(RuntimeError):
    """Only reviewed, idempotent adapters may signal a recoverable failure."""


@dataclass(frozen=True)
class Tool:
    name: str
    version: str
    handler: Callable[[Any, dict[str, Path], Path], None]
    params: type[BaseModel] = Empty
    capability: str = "transform"
    backend: Literal["builtin", "local"] = "builtin"
    ram_mib: int = 0

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "capability": self.capability,
            "backend": self.backend,
            "ram_mib": self.ram_mib,
            "input_schema": self.params.model_json_schema(),
        }


def _number(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def hardware(path: Path) -> dict[str, Any]:
    """Read-only probe. Unknown fields stay null. No driver, model or subprocess launch."""
    cpu = os.cpu_count() or 1
    if hasattr(os, "sched_getaffinity"):
        cpu = len(os.sched_getaffinity(0))
    cg = Path("/sys/fs/cgroup")
    try:
        quota, period = (cg / "cpu.max").read_text().split()
        cpu = min(cpu, max(1, int(quota) // int(period)))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    memory: dict[str, int] = {}
    try:
        for row in Path("/proc/meminfo").read_text().splitlines():
            key, *values = row.split()
            if key in {"MemAvailable:", "MemTotal:"}:
                memory[key] = int(values[0]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    limit, used = _number(cg / "memory.max"), _number(cg / "memory.current")
    if limit and used is not None:
        memory["MemTotal:"] = min(limit, memory.get("MemTotal:", limit))
        memory["MemAvailable:"] = max(0, min(limit - used, memory.get("MemAvailable:", limit)))
    if not memory:
        from .platform42 import host_memory

        total, available = host_memory()
        if total is not None:
            memory["MemTotal:"] = total
        if available is not None:
            memory["MemAvailable:"] = available
    cards = [
        p / "device"
        for p in Path("/sys/class/drm").glob("card*")
        if re.fullmatch(r"card\d+", p.name) and (p / "device").exists()
    ]
    return {
        "os": platform.system(),
        "cpu_workers": cpu,
        "disk_free_bytes": shutil.disk_usage(path).free,
        "ram_bytes": memory.get("MemTotal:"),
        "available_bytes": memory.get("MemAvailable:"),
        "gpu_vram_bytes": [_number(card / "mem_info_vram_total") for card in cards] or None,
        "execution": "cpu_sequential",
    }


def _compile(plan: dict, tools: list[Tool], mode: Mode) -> list[tuple[Node, Tool, BaseModel]]:
    if mode not in {"no_ai", "local_only"} or len({t.name for t in tools}) != len(tools):
        raise ValueError("invalid policy or duplicate tool")
    allowed = [
        t
        for t in tools
        if t.backend == "builtin" or (mode == "local_only" and t.backend == "local")
    ]
    graph = Workflow.model_validate(plan)
    by_id = {n.id: n for n in graph.nodes}
    if len(by_id) != len(graph.nodes):
        raise ValueError("duplicate node")
    for n in graph.nodes:
        if not set(n.needs) <= by_id.keys() or len(set(n.needs)) != len(n.needs):
            raise ValueError("missing or repeated dependency")
    order = TopologicalSorter({k: n.needs for k, n in by_id.items()}).static_order()
    compiled = []
    for key in order:
        n = by_id[key]
        # Explicit host priority. A schema mismatch must not trigger a fallback.
        tool = next(
            (
                t
                for t in allowed
                if n.tool in {None, t.name} and n.capability in {None, t.capability}
            ),
            None,
        )
        if tool is None:
            raise PermissionError("no authorized route")
        if not tool.version or tool.ram_mib < 0 or not callable(tool.handler):
            raise ValueError("invalid host tool")
        args = tool.params.model_validate(n.params, strict=True, extra="forbid")
        canonical(args.model_dump())
        compiled.append((n, tool, args))
    return compiled


class CorruptCache(ValueError):
    """A bad private checkpoint member can be preserved and rebuilt."""


def linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _files(folder: Path, corruptible: bool = False) -> dict[str, str]:
    defect = CorruptCache if corruptible else ValueError
    if linked(folder):
        raise ValueError("linked output directory")
    if not folder.is_dir():
        raise defect("invalid artifact directory")

    def fail(exc):
        raise exc

    paths = {}
    # Validate directories before descending, including Windows junctions.
    for parent, dirs, names in os.walk(folder, followlinks=False, onerror=fail):
        for name in dirs + names:
            p = Path(parent) / name
            if linked(p):
                raise ValueError("linked output")
            if name in dirs:
                continue
            meta = p.stat()
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise ValueError("invalid artifact")
            paths[p.relative_to(folder).as_posix()] = digest(p)
    if not paths:
        raise defect("empty output")
    return dict(sorted(paths.items()))


def _cached(entry: Path, key: str):
    receipt = entry / "receipt.json"
    if linked(entry) or linked(receipt):
        raise ValueError("linked cache")
    if not receipt.exists():
        raise CorruptCache("invalid cache receipt")
    meta = receipt.stat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
        raise ValueError("invalid cache receipt file")
    if meta.st_size > 2_000_000:
        raise CorruptCache("oversized cache receipt")
    files = _files(entry / "data", corruptible=True)
    try:
        record = json.loads(receipt.read_bytes())
    except ValueError as exc:
        raise CorruptCache("invalid cache receipt JSON") from exc
    if record != {"key": key, "files": files}:
        raise CorruptCache("corrupt cached artifact")
    return files


def _step(
    root: Path,
    node: Node,
    tool: Tool,
    args: BaseModel,
    inputs: dict[str, Path],
    expected: dict[str, dict[str, str]],
    key: str,
    recover_cache: bool,
) -> tuple[Path, dict[str, str], str]:
    entry = root / key
    data = entry / "data"
    rebuilt = False
    if linked(entry):
        raise ValueError("linked cache")
    if entry.exists():
        try:
            return data, _cached(entry, key), "CACHED"
        except CorruptCache:
            if not recover_cache:
                raise
            # Preserve damaged local data. The SQLite writer lock covers quarantine and publish.
            os.rename(entry, root / (".rejected-" + key + "-" + uuid.uuid4().hex))
            rebuilt = True
    if tool.ram_mib:
        available = hardware(root)["available_bytes"]
        if available is None or available < tool.ram_mib * 1024**2:
            raise MemoryError("insufficient verified memory")
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        stage = Path(scratch) / "entry"
        output = stage / "data"
        output.mkdir(parents=True, mode=0o700)
        start = time.monotonic()
        tool.handler(args, dict(inputs), output)
        if node.timeout_s and time.monotonic() - start > node.timeout_s:
            raise TimeoutError("adapter exceeded publication deadline")
        if any(_files(p) != expected[k] for k, p in inputs.items()):
            raise ValueError("dependency changed")
        files = _files(output)
        atomic(stage / "receipt.json", canonical({"key": key, "files": files}))
        os.rename(stage, entry)
    return data, files, "REBUILT" if rebuilt else "EXECUTED"


def run(
    root: Path,
    plan: dict,
    tools: list[Tool],
    source_sha256: str,
    *,
    mode: Mode = "no_ai",
    paused: Callable[[], bool] | None = None,
    recover_cache: bool = False,
    results: dict[str, str] | None = None,
) -> dict[str, Path]:
    """Execute on a private, dedicated local cache. The source pin must cover all closure inputs."""
    if not re.fullmatch("[0-9a-f]{64}", source_sha256):
        raise ValueError("invalid source digest")
    compiled = _compile(plan, tools, mode)
    if root.resolve() != Path(os.path.abspath(root)) or any(
        linked(p) for p in (root, *root.parents)
    ):
        raise ValueError("linked workflow store")
    for name in (
        "worker.sqlite",
        "worker.sqlite-journal",
        "worker.sqlite-shm",
        "worker.sqlite-wal",
        "events.jsonl",
        "checkpoint.json",
    ):
        meta = root / name
        if linked(meta) or (meta.exists() and (not meta.is_file() or meta.stat().st_nlink != 1)):
            raise ValueError("linked workflow state")
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if os.name != "nt":
        perms = root.stat()
        if perms.st_uid != os.getuid() or perms.st_mode & 0o022:
            raise PermissionError("cache store must be private and owner-managed")
    paths: dict[str, Path] = {}
    locks: dict[str, dict[str, str]] = {}
    keys: dict[str, str] = {}
    workflow = fingerprint([plan, mode, source_sha256])

    def event(n: Node, t: Tool, state: str, attempt: int, key: str) -> None:
        record = {
            "workflow": workflow,
            "mode": mode,
            "source_sha256": source_sha256,
            "capability": t.capability,
            "needs": n.needs,
            "node": n.id,
            "tool": t.name,
            "version": t.version,
            "backend": t.backend,
            "state": state,
            "attempt": attempt,
            "key": key,
            "time_ns": time.time_ns(),
            "art": "ART_REVIEW_REQUIRED",
        }
        with (root / "events.jsonl").open("a", encoding="utf8") as f:
            f.write(canonical(record) + "\n")
        atomic(root / "checkpoint.json", canonical({**record, "completed": keys}))

    with closing(sqlite3.connect(root / "worker.sqlite", timeout=6 if recover_cache else 0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) in {
                sqlite3.SQLITE_BUSY,
                sqlite3.SQLITE_LOCKED,
            }:
                raise sqlite3.OperationalError(
                    "workflow store busy; retry after the active run"
                ) from exc
            raise
        for node, tool, args in compiled:
            parents = {dep: paths[dep] for dep in node.needs}
            key = fingerprint(
                [
                    "4.0",
                    source_sha256,
                    mode,
                    tool.describe(),
                    args.model_dump(),
                    [(d, keys[d], locks[d]) for d in node.needs],
                ]
            )
            if paused and paused():
                event(node, tool, "PAUSED", 0, key)
                raise InterruptedError("resume by replaying the workflow")
            for attempt in range(1, node.retries + 2):
                event(node, tool, "RUNNING", attempt, key)
                try:
                    path, files, state = _step(
                        root, node, tool, args, parents, locks, key, recover_cache
                    )
                except Exception as exc:
                    if isinstance(exc, TransientError) and attempt <= node.retries:
                        event(node, tool, "RETRY", attempt, key)
                        continue
                    event(node, tool, "BLOCKED", attempt, key)
                    raise
                paths[node.id], locks[node.id], keys[node.id] = path, files, key
                event(node, tool, state, attempt, key)
                if results is not None:
                    results[node.id] = state
                break
    return paths
