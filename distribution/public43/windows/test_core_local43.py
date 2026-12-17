import importlib.util
import json
from pathlib import Path
import ssl
import sys
from types import SimpleNamespace
from urllib.error import URLError

import pytest


@pytest.fixture
def core(tmp_path, monkeypatch):
    def guard(path):
        assert path.is_absolute()
        if path.is_symlink():
            raise ValueError("linked path")
        return path

    fake_factory = SimpleNamespace(
        guard=guard,
        verify=lambda path, _spec: (path / "verified").is_file(),
        unpack=lambda _wheel, stage, _row: (stage / "verified").touch(),
        fetch=lambda _row, wheel: wheel.write_bytes(b"fixture"),
    )
    monkeypatch.setitem(sys.modules, "public_factory", fake_factory)
    spec = importlib.util.spec_from_file_location(
        "tested_xce_core", Path(__file__).with_name("core_local43.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path / "app"
    lock = root / "distribution" / "locks" / "Windows-x64.json"
    lock.parent.mkdir(parents=True)
    rows = [{"file": f"wheel-{i}.whl", "sha256": "a" * 64, "profile": "CORE"}
            for i in range(6)]
    lock.write_text(json.dumps({"target": "Windows-x64", "python": "3.12", "wheels": rows}))
    dest = tmp_path / "Core-cache"
    monkeypatch.setattr(module, "inputs", lambda _: (guard(dest), {}))
    monkeypatch.setattr(module, "time", SimpleNamespace(sleep=lambda _seconds: None))
    return module, root, dest


def test_repair_preserves_previous_cache_and_reuses_new_one(core, monkeypatch):
    module, root, dest = core
    dest.mkdir()
    (dest / "damaged").write_text("previous cache")
    assert module.install(root) == dest
    assert (dest / "verified").is_file()
    old, = dest.parent.glob("Core-cache-invalid-*")
    assert (old / "damaged").read_text() == "previous cache"
    monkeypatch.setattr(module, "fetch", lambda *_: pytest.fail("verified cache should be reused"))
    assert module.install(root) == dest


@pytest.mark.parametrize("error,calls", [(TimeoutError(), 2), (ValueError("invalid pin"), 1),
                                         (URLError(ssl.SSLCertVerificationError()), 1)])
def test_failed_download_leaves_cache_untouched(core, monkeypatch, error, calls):
    module, root, dest = core
    dest.mkdir()
    (dest / "damaged").touch()
    attempts = []

    def fetch(_row, wheel):
        attempts.append(wheel)
        wheel.write_bytes(b"partial")
        raise error

    monkeypatch.setattr(module, "fetch", fetch)
    with pytest.raises(type(error)):
        module.install(root)
    assert (dest / "damaged").is_file()
    assert not list(dest.parent.glob("Core-cache-invalid-*"))
    assert len(attempts) == len(set(attempts)) == calls
    assert all(not attempt.exists() for attempt in attempts)


def test_only_transient_failure_retries_same_pinned_wheel(core, monkeypatch):
    module, root, dest = core
    calls = []

    def fetch(row, wheel):
        calls.append((row.copy(), wheel))
        wheel.write_bytes(b"fixture")
        if len(calls) == 1:
            raise TimeoutError()

    monkeypatch.setattr(module, "fetch", fetch)
    assert module.install(root) == dest
    assert len(calls) == 7
    assert calls[0][0] == calls[1][0]
    assert calls[0][1] != calls[1][1]
    assert (dest / "verified").is_file()
