"""Run the same 512px XCE benchmark in private cold/warm cache pairs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

PROFILE, SIZE, VIEWS, BONES = "real-female", 512, 4, (56, 256)


def sha(path):
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def run(cmd, cwd, env, phase, timeout=900):
    start = perf_counter()
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    seconds = perf_counter() - start
    if p.returncode:
        # Receipts and traceback can contain local paths. Don't echo them into shareable output.
        raise RuntimeError(f"{phase} exited {p.returncode}; no benchmark result for that run")
    return p.stdout, seconds


def safe_artifact(path, root):
    p = Path(path).resolve(strict=True)
    if not p.is_relative_to(root):
        raise ValueError("receipt points outside its isolated cache")
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="clean XCE source checkout")
    parser.add_argument("--godot", required=True, type=Path, help="existing verified Godot 4.7.2 executable")
    parser.add_argument("--site", action="append", default=[], type=Path,
                        help="read-only preverified Core/Factory dependency directory; repeat as needed")
    parser.add_argument("--animation-preset", type=Path, help="same preset JSON used for the comparison")
    parser.add_argument("--repeat", type=int, choices=(1, 2, 3, 4, 5), default=1)
    parser.add_argument("--require-windows", action="store_true")
    parser.add_argument("--report", type=Path, help="new local JSON report (never overwrites)")
    a = parser.parse_args()
    try:
        windows = platform.system() == "Windows"
        if a.require_windows and not windows:
            raise ValueError("native Windows required")
        if sys.version_info[:2] != (3, 12):
            raise ValueError("XCE benchmark requires CPython 3.12")
        source, godot = a.source.resolve(strict=True), a.godot.resolve(strict=True)
        if not (source / "scripts" / "flow_g02.py").is_file() or not godot.is_file():
            raise ValueError("missing XCE checkout or Godot executable")
        sites = [p.resolve(strict=True) for p in a.site]
        if not all(p.is_dir() for p in sites):
            raise ValueError("a dependency directory is not a directory")
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, [source/"src", source/"scripts", *sites])),
               "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
               "XCE_GODOT_PATH": str(godot), "XCE_PROFILE": "AUTO"}
        # Fixed to runner/user's verified system OpenGL; don't silently select a DLL from the environment.
        env.pop("GLCONTEXT_WIN_LIBGL", None)
        dirty, _ = run(["git", "status", "--porcelain", "--untracked-files=all"], source, env, "source check", 30)
        if dirty:
            raise ValueError("measure from a clean XCE checkout")
        commit, _ = run(["git", "rev-parse", "HEAD"], source, env, "source identity", 30)
        commit = commit.strip()
        if not re.fullmatch("[a-f0-9]{40}", commit):
            raise ValueError("cannot identify XCE source")
        version, _ = run([str(godot), "--version"], source, env, "Godot preflight", 30)
        version = version.strip()
        if not version.startswith("4.7.2"):
            raise ValueError("use the verified Godot 4.7.2 executable")
        cli = [sys.executable, "-B", "-m", "xce.cli"]
        info, _ = run([*cli, "doctor"], source, env, "XCE hardware preflight", 60)
        doctor = json.loads(info)
        if not doctor.get("renderer") or not str(doctor.get("backend", "")).startswith("OpenGL "):
            raise RuntimeError("OpenGL 3.3 preflight did not pass; no native benchmark ran")
        preset = a.animation_preset.resolve(strict=True) if a.animation_preset else None
        preset_pin = sha(preset) if preset else None
        print(f"XCE preflight PASS on {platform.system()}: {doctor['renderer']}", file=sys.stderr)

        pairs = {str(b): [] for b in BONES}
        with TemporaryDirectory(prefix="xce-rig-perf-") as scratch:
            work = Path(scratch).resolve()
            if preset:
                snapshot = work / "same-walk.json"
                shutil.copyfile(preset, snapshot)
                if sha(snapshot) != preset_pin:
                    raise ValueError("animation preset changed")
            for rep in range(a.repeat):
                for b in BONES[::(-1 if rep % 2 else 1)]:
                    cache = work / f"run-{rep}-{b}"
                    if cache.exists():
                        raise RuntimeError("cache not cold")
                    args = [*cli, "produce", PROFILE, str(cache), "--delivery", "3d", "--rig-bones", str(b),
                            "--count", str(VIEWS), "--size", str(SIZE)]
                    if preset:
                        args += ["--animation-preset", str(snapshot)]
                    result = {}
                    for phase, expected in (("cold", "EXECUTED"), ("warm", "CACHED")):
                        raw, seconds = run(args, source, env, f"{b} bones {phase}")
                        r = json.loads(raw)
                        if (r["profile"], r["rig_bones"], r["views"], r["delivery"]) != (PROFILE, b, VIEWS, "3d"):
                            raise ValueError("unexpected benchmark receipt")
                        if r["steps"].get("master") != expected or r["steps"].get("handoff") != expected:
                            raise ValueError(f"{phase} does not match the expected cache state")
                        result[phase] = {"wall_seconds": round(seconds, 4),
                                         "xce_seconds": r["elapsed_seconds"], "steps": r["steps"]}
                        identity = (r["inventory"], r["glb"], r["handoff_sha256"], r["source_key"])
                        if phase == "cold":
                            initial = identity
                        elif identity != initial:
                            raise ValueError("warm run did not reuse the verified exact artifact")
                    master = safe_artifact(r["master"], cache)
                    glb = master/"master.glb"
                    handoff = safe_artifact(r["handoff"], cache)
                    if sha(glb) != r["glb"] or sha(handoff) != r["handoff_sha256"]:
                        raise ValueError("artifact digest mismatch")
                    m = json.loads((master/"master.json").read_bytes())
                    e = json.loads((master/"engine.json").read_bytes())
                    qa = json.loads((master/"qa.json").read_bytes())
                    if len(m["skeleton"]) != b or len(e["bones"]) != b or m["plan"]["size"] != SIZE:
                        raise ValueError("unexpected exported/engine rig or render resolution")
                    if set(e["playback"]) != {"Idle", "Bow", "Walk", "Look"}:
                        raise ValueError("Godot did not import the expected clips")
                    if preset and qa.get("animation_quality", {}).get("Walk", {}).get("status") != "PASS":
                        raise ValueError("Walk quality gate did not pass")
                    result["artifact"] = {"glb_sha256": r["glb"], "glb_bytes": glb.stat().st_size,
                                          "engine_bones": b, "engine_clips": sorted(e["playback"]),
                                          "build_seconds": qa["elapsed_s"]["build"],
                                          "render_and_qa_seconds": qa["elapsed_s"]["render"],
                                          "godot_seconds": qa["elapsed_s"]["godot"]}
                    pairs[str(b)].append(result)
                    print(f"{b} bones: cold {result['cold']['wall_seconds']}s; warm {result['warm']['wall_seconds']}s",
                          file=sys.stderr)

        report = {
            "version": "1.0", "status": "PASS", "source_commit": commit, "platform": platform.platform(),
            "machine": platform.machine(), "python": platform.python_version(), "godot": version,
            "renderer": doctor["renderer"], "backend": doctor.get("backend"),
            "runner_environment": "github-hosted" if os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" else "local",
            "parameters": {"profile": PROFILE, "size_px": SIZE, "view_count": VIEWS, "delivery": "3d",
                           "animation_preset_sha256": preset_pin, "repetitions": a.repeat},
            "pairs": pairs,
            "median_wall_seconds": {b: {phase: median(x[phase]["wall_seconds"] for x in rows)
                                         for phase in ("cold", "warm")} for b, rows in pairs.items()},
        }
        line = json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False) + "\n"
        if a.report:
            with a.report.open("x", encoding="utf-8") as out:
                out.write(line)
        print(line, end="")
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, (RuntimeError, ValueError)) and type(exc) in (RuntimeError, ValueError):
            detail = str(exc)
        else:
            detail = type(exc).__name__
        print(json.dumps({"status": "BLOCKED", "reason": detail, "os": platform.system()}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
