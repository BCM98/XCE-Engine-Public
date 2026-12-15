"""Linux CPU readback workflow for immutable study products. Only PNG jobs are accepted."""

import argparse
import graphlib
import hashlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def decode():
    if sys.platform == "linux":
        import resource

        cap = 768 * 1024**2
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    from PIL import Image

    p = Path(sys.argv[2])
    if p.is_symlink() or sha(p) != sys.argv[3]:
        raise ValueError("changed PNG")
    with Image.open(p, formats=["PNG"]) as img:
        if max(img.size) > 8192:
            raise ValueError("image budget")
        img.load()
        print(
            json.dumps(
                {"file": sys.argv[3], "size": img.size, "mode": img.mode, "box": img.getbbox()}
            )
        )


def worker(path, pin, timeout):
    from xce.platform42 import spawn_options, stop_tree

    proc = subprocess.Popen(
        [sys.executable, "-I", str(Path(__file__).resolve()), "_png", str(path), pin],
        stdout=subprocess.PIPE,
        **spawn_options(),
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_tree(proc)
        proc.communicate()
        raise
    if proc.returncode:
        raise ValueError("readback failed")
    return json.loads(out)


def schedule(deps, run, slots, paused):
    graph = graphlib.TopologicalSorter(deps)
    graph.prepare()
    ready = []
    active = {}
    result = {}
    with ThreadPoolExecutor(slots) as pool:
        while graph.is_active():
            ready.extend(graph.get_ready())
            if paused():
                raise InterruptedError("paused at checkpoint")
            while ready and len(active) < slots:
                item = ready.pop()
                active[pool.submit(run, item)] = item
            for job in wait(active, return_when=FIRST_COMPLETED).done:
                item = active.pop(job)
                result[item] = job.result()
                graph.done(item)
    return result


def proof(root, pin, cache, ram=2048, cpu=2, timeout=20):
    from PIL import __version__
    from premium41.master import verify

    from xce.assets import atomic, fingerprint

    m = verify(root, pin)
    if cache.is_symlink() or any(
        (p / ".git").is_file() or (p / ".git/HEAD").is_file()
        for p in [cache.resolve(), *cache.resolve().parents]
    ):
        raise ValueError("use a private cache")
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    slots = min(
        cpu,
        len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1),
        ram // 768,
        4,
    )
    if slots < 1 or not 0 < timeout <= 120:
        raise ValueError("worker budget")
    version = sha(Path(__file__))
    files = {p.name: sha(p) for p in root.glob("*.png")}
    deps = {name: () for name in files}
    deps["orbit"] = tuple(v["file"] for v in m.render["views"])
    deps["proof"] = tuple(deps)

    def run(name):
        if name not in files:
            return {"dependencies": len(deps[name])}
        key = fingerprint([version, __version__, files[name]])
        dest = cache / key
        if dest.is_symlink():
            raise ValueError("unsafe cache")
        hit = False
        if dest.is_file() and dest.stat().st_size < 4096:
            try:
                record = json.loads(dest.read_text())
                row = record["result"]
                hit = record["checksum"] == fingerprint([key, row]) and row["file"] == files[name]
            except (ValueError, TypeError, KeyError):
                hit = False
        if not hit:
            row = worker(root / name, files[name], timeout)
            atomic(dest, json.dumps({"result": row, "checksum": fingerprint([key, row])}))
        return {"hit": hit, **row}

    start = time.perf_counter()
    result = schedule(deps, run, slots, lambda: (cache / "PAUSE").exists())
    for v in m.render["views"]:
        x = result[v["file"]]
        if x["size"] != v["size"] or not x["box"] or x["mode"] != "RGBA":
            raise ValueError("invalid orbit")
    if m.plan.hero and result["native.png"]["size"] != [m.plan.hero] * 2:
        raise ValueError("wrong resolution")
    verify(root, pin)
    return {
        "nodes": len(result),
        "files": len(files),
        "hits": sum(x.get("hit", False) for x in result.values()),
        "slots": slots,
        "elapsed": time.perf_counter() - start,
        "pin": pin,
        "results": result,
    }


if __name__ == "__main__":
    if sys.argv[1:2] == ["_png"]:
        decode()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("root", type=Path)
        parser.add_argument("pin")
        parser.add_argument("cache", type=Path)
        parser.add_argument("--ram", type=int, default=2048)
        parser.add_argument("--cpu", type=int, default=2)
        print(json.dumps(proof(**vars(parser.parse_args())), indent=2))
