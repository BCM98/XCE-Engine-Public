"""Real CLI and cached round trip. Do not require private reference assets."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def cli(*args):
    return subprocess.run(
        [sys.executable, "-c", "from xce.cli import main; raise SystemExit(main())", *args],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def test_doctor_and_help():
    assert json.loads(cli("doctor").stdout)["cpu_workers"] > 0
    assert "--count" in cli("produce", "--help").stdout


@pytest.mark.parametrize(
    "args", [["female"], ["male", "--count", "0"], ["creature", "--pin", "bad"]]
)
def test_fail_before_writing(tmp_path, args):
    store = tmp_path / "cache"
    assert cli("produce", args[0], store, *args[1:]).returncode == 2
    assert not store.exists()


def test_reject_checkout(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git/HEAD").touch()
    assert cli("produce", "male", tmp_path / "cache").returncode == 2
    assert not (tmp_path / "cache").exists()


@pytest.mark.skipif(not shutil.which("godot"), reason="Godot required for real GLB readback")
def test_real_replay_and_damage(tmp_path):
    for module in ("moderngl", "numpy", "scipy", "cv2"):
        pytest.importorskip(module)
    store = tmp_path / "cache"
    store.mkdir()
    stop = store / "STOP"
    stop.touch()
    args = ("produce", "creature", store, "--count", "2", "--size", "256")
    assert cli(*args).returncode == 2
    assert json.loads((store / "checkpoint.json").read_text())["state"] == "PAUSED"
    stop.unlink()
    first = cli(*args)
    assert first.returncode == 0, first.stderr
    result = json.loads(first.stdout)
    assert result["views"] == 2 and result["art"] == "ART_REVIEW_REQUIRED"
    product = Path(result["master"])
    render = json.loads((product / "master.json").read_text())["render"]
    if render["beauty_msaa_samples"]:
        from PIL import Image

        front = render["views"][0]
        assert front["beauty"] == "beauty-front.png"
        with Image.open(product / front["file"]) as canonical:
            assert (
                canonical.getchannel("A").tobytes() == Image.open(product / "alpha.png").tobytes()
            )
        with Image.open(product / front["beauty"]) as beauty:
            assert sum(beauty.getchannel("A").histogram()[1:255]) > 0
    assert cli(*args).stdout == first.stdout
    events = [json.loads(line) for line in (store / "events.jsonl").read_text().splitlines()]
    assert [e["state"] for e in events if e["state"] != "RUNNING"] == [
        "PAUSED",
        "EXECUTED",
        "EXECUTED",
        "CACHED",
        "CACHED",
    ]
    glb = Path(result["master"]) / "master.glb"
    glb.write_bytes(glb.read_bytes()[:-1])
    assert cli(*args).returncode == 2
    assert json.loads((store / "checkpoint.json").read_text())["state"] == "BLOCKED"
