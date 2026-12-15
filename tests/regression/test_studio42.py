import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def jobs(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "distribution"))
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("studio_jobs42")


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"edit": {"profile": "female"}, "hardware": "AUTO"},
        {"edit": {"profile": "male", "build": 1.5}, "hardware": "AUTO"},
        {"edit": {"profile": "male", "paths": ["x"]}, "hardware": "AUTO"},
        {"edit": {"profile": "creature", "build": 1.02}, "hardware": "AUTO"},
        {"edit": {"profile": "male"}, "hardware": "unknown"},
    ],
)
def test_studio_validates_presets(jobs, payload):
    with pytest.raises(ValueError):
        jobs.settings(payload)


def test_studio_preserves_each_variant(jobs, tmp_path):
    first, hw = jobs.settings({"edit": {"profile": "male", "build": 1.0}, "hardware": "AUTO"})
    second, _ = jobs.settings({"edit": {"profile": "male", "build": 1.08}, "hardware": "AUTO"})
    one, two = (jobs.StudioJob(tmp_path, preset, hw) for preset in (first, second))
    prior = one.input.read_bytes()
    assert one.id != two.id and one.cache != two.cache
    assert one.input != two.input and one.input.read_bytes() == prior
    assert jobs.StudioJob(tmp_path, first, hw).id == one.id
