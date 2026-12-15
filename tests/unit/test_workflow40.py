"""Local execution, replay and production policy checks using actual files."""

import json
from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator
from PIL import Image
from pydantic import Field

from xce.assets import fingerprint
from xce.workflow40 import Empty, Tool, TransientError, Workflow, hardware, run


class Channel(Empty):
    value: int = Field(ge=1, le=255)


def paint(params, inputs, out):
    Image.new("L", (2, 2), params.value).save(out / "alpha.png")


def read_alpha(params, inputs, out):
    with Image.open(inputs["mask"] / "alpha.png") as image:
        (out / "limits.json").write_text(json.dumps(image.getextrema()))


TOOLS = [Tool("alpha", "1.0", paint, Channel, "mask"), Tool("read", "1.0", read_alpha)]
PIN = fingerprint("test-alpha")
MASK = {"id": "mask", "capability": "mask", "params": {"value": 151}}
READ = {"id": "result", "needs": ["mask"], "tool": "read"}
GRAPH = {"version": "4.0", "nodes": [READ, MASK]}


def checkpoint(root):
    return json.loads((root / "checkpoint.json").read_text())


def test_replay_and_incremental_dependency_hashes(tmp_path):
    Draft202012Validator.check_schema(Workflow.model_json_schema())
    Draft202012Validator.check_schema(TOOLS[0].describe()["input_schema"])
    path = run(tmp_path, GRAPH, TOOLS, PIN)
    assert json.loads((path["result"] / "limits.json").read_text()) == [151, 151]
    assert checkpoint(tmp_path)["art"] == "ART_REVIEW_REQUIRED"
    assert run(tmp_path, GRAPH, TOOLS, PIN) == path
    assert checkpoint(tmp_path)["state"] == "CACHED"
    upgrade = run(tmp_path, GRAPH, [TOOLS[0], replace(TOOLS[1], version="1.1")], PIN)
    assert upgrade["result"] != path["result"] and upgrade["mask"] == path["mask"]
    for changes in (
        (GRAPH, TOOLS, fingerprint("different")),
        (GRAPH, [replace(TOOLS[0], version="2.0"), TOOLS[1]], PIN),
        ({**GRAPH, "nodes": [READ, {**MASK, "params": {"value": 123}}]}, TOOLS, PIN),
    ):
        other = run(tmp_path, *changes)
        assert all(other[key] != path[key] for key in path)
    (path["mask"] / "alpha.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="corrupt"):
        run(tmp_path, GRAPH, TOOLS, PIN)
    assert checkpoint(tmp_path)["state"] == "BLOCKED"


@pytest.mark.parametrize(
    "nodes",
    [
        [MASK, MASK],
        [MASK, {**READ, "needs": ["none"]}],
        [MASK, {**READ, "needs": ["mask", "mask"]}],
        [{**MASK, "needs": ["result"]}, READ],
        [MASK, {**READ, "params": {"command": "shell"}}],
        [MASK, {**READ, "backend": "cloud"}],
        [MASK, {**READ, "art": "ART_PASS"}],
        [MASK, {**READ, "tool": "../script"}],
        [MASK, {**READ, "tool": "unregistered"}],
        [MASK, {**READ, "retries": 3}],
        [MASK, {**READ, "timeout_s": 0}],
        [MASK, {**READ, "capability": "video"}],
        [{**MASK, "params": {"value": "150"}}],
    ],
)
def test_full_graph_validated_before_first_write(tmp_path, nodes):
    with pytest.raises((PermissionError, ValueError)):
        run(tmp_path, {**GRAPH, "nodes": nodes}, TOOLS, PIN)
    assert not list(tmp_path.iterdir())


def test_host_controlled_routing_and_memory(tmp_path):
    probe = hardware(tmp_path)
    assert probe["cpu_workers"] >= 1 and probe["disk_free_bytes"] > 0
    only_local = [replace(TOOLS[0], backend="local"), TOOLS[1]]
    with pytest.raises(PermissionError):
        run(tmp_path, GRAPH, only_local, PIN)
    with pytest.raises(ValueError):
        run(tmp_path, GRAPH, only_local, PIN, mode="cloud")
    with pytest.raises(MemoryError):
        run(tmp_path, GRAPH, [replace(TOOLS[0], ram_mib=2**60), TOOLS[1]], PIN)
    plan = run(tmp_path, GRAPH, only_local, PIN, mode="local_only")
    assert (plan["mask"] / "alpha.png").is_file()


def test_pause_retry_and_logs(tmp_path):
    stop = iter([False, True])
    with pytest.raises(InterruptedError):
        run(tmp_path, GRAPH, TOOLS, PIN, paused=lambda: next(stop))
    assert list(checkpoint(tmp_path)["completed"]) == ["mask"]
    attempts = []

    def transient(params, inputs, out):
        assert not list(out.iterdir())
        attempts.append(1)
        read_alpha(params, inputs, out)
        if len(attempts) == 1:
            raise TransientError("private input description")

    run(
        tmp_path,
        {**GRAPH, "nodes": [MASK, {**READ, "retries": 1}]},
        [TOOLS[0], replace(TOOLS[1], handler=transient)],
        PIN,
    )
    logs = (tmp_path / "events.jsonl").read_text()
    assert "private input" not in logs
    states = [json.loads(row)["state"] for row in logs.splitlines()]
    assert states == [
        "RUNNING",
        "EXECUTED",
        "PAUSED",
        "RUNNING",
        "CACHED",
        "RUNNING",
        "RETRY",
        "RUNNING",
        "EXECUTED",
    ]


def test_reject_linked_artifacts(tmp_path):
    def linked(params, inputs, out):
        (out / "mask.png").symlink_to(inputs["mask"] / "alpha.png")

    with pytest.raises(ValueError, match="linked"):
        run(tmp_path, GRAPH, [TOOLS[0], replace(TOOLS[1], handler=linked)], PIN)
    assert checkpoint(tmp_path)["state"] == "BLOCKED"
    assert not (tmp_path / checkpoint(tmp_path)["key"]).exists()


def test_linked_audit_file_and_concurrent_worker(tmp_path):
    import sqlite3
    from contextlib import closing

    root = tmp_path / "cache"
    root.mkdir()
    source = tmp_path / "original"
    source.write_bytes(b"immutable")
    (root / "events.jsonl").hardlink_to(source)
    with pytest.raises(ValueError, match="linked workflow state"):
        run(root, GRAPH, TOOLS, PIN)
    assert source.read_bytes() == b"immutable"
    with closing(sqlite3.connect(tmp_path / "worker.sqlite")) as lock:
        lock.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError):
            run(tmp_path, GRAPH, TOOLS, PIN)
    assert not (tmp_path / "events.jsonl").exists()


def test_exhausted_transient_error_never_publishes(tmp_path):
    def fail(params, inputs, out):
        (out / "scratch").write_bytes(b"partial")
        raise TransientError("temporary")

    with pytest.raises(TransientError):
        run(
            tmp_path,
            {**GRAPH, "nodes": [{**MASK, "retries": 2}]},
            [replace(TOOLS[0], handler=fail)],
            PIN,
        )
    assert checkpoint(tmp_path)["attempt"] == 3
    assert checkpoint(tmp_path)["state"] == "BLOCKED"
    assert not list(tmp_path.rglob("scratch"))
    assert not list(tmp_path.rglob("receipt.json"))


def test_opt_in_rebuild_keeps_damaged_cache(tmp_path):
    inputs = run(tmp_path, GRAPH, TOOLS, PIN)
    original = (inputs["mask"] / "alpha.png").read_bytes()
    (inputs["mask"] / "alpha.png").write_bytes(b"not a PNG")
    (inputs["result"].parent / "receipt.json").write_bytes(b"bad JSON")
    steps = {}
    assert run(tmp_path, GRAPH, TOOLS, PIN, recover_cache=True, results=steps) == inputs
    assert steps == {"mask": "REBUILT", "result": "REBUILT"}
    assert (inputs["mask"] / "alpha.png").read_bytes() == original
    assert any(
        (path / "data" / "alpha.png").read_bytes() == b"not a PNG"
        for path in tmp_path.glob(".rejected-*")
        if (path / "data" / "alpha.png").exists()
    )
    assert len(list(tmp_path.glob(".rejected-*"))) == 2
    run(tmp_path, GRAPH, TOOLS, PIN, recover_cache=True, results=steps)
    assert set(steps.values()) == {"CACHED"}


def test_recovery_never_touches_linked_data(tmp_path):
    inputs = run(tmp_path, GRAPH, TOOLS, PIN)
    real = tmp_path / "original"
    real.write_bytes(b"immutable")
    cache = inputs["mask"] / "alpha.png"
    cache.unlink()
    cache.symlink_to(real)
    with pytest.raises(ValueError, match="linked"):
        run(tmp_path, GRAPH, TOOLS, PIN, recover_cache=True)
    assert real.read_bytes() == b"immutable" and cache.is_symlink()
    assert not list(tmp_path.glob(".rejected-*"))


def test_second_worker_replays_after_first_publication(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered = Event()
    finish = Event()
    calls = []

    def paint_once(params, inputs, out):
        calls.append(1)
        entered.set()
        assert finish.wait(5)
        paint(params, inputs, out)

    tools = [replace(TOOLS[0], handler=paint_once), TOOLS[1]]
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run, tmp_path, GRAPH, tools, PIN, recover_cache=True)
        assert entered.wait(5)
        warm_steps = {}
        second = pool.submit(
            run, tmp_path, GRAPH, tools, PIN, recover_cache=True, results=warm_steps
        )
        assert not second.done()
        finish.set()
        assert first.result(8) == second.result(8)
    assert calls == [1] and warm_steps == {"mask": "CACHED", "result": "CACHED"}
