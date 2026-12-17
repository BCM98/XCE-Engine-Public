"""Build the three app roots on Linux/CPython 3.12 from reviewed public inputs.

This command does not access the network, install dependencies, sign or publish.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1]
# Public 4.3 application inputs excluding these packaging recipes; refresh after source review.
INPUT_PIN = "7d2f793f5c667653843e15e2a6ae84a6665b005da253346f6d9318f23cf12bb6"
PLATFORMS = ("Windows-x64", "macOS-arm64", "macOS-x64")


def git(*args):
    return subprocess.check_output(["git", "-C", SOURCE, *args]).decode().strip()


def stage(samples, three, deps, out, commit=None, tree_pin=None):
    if not __debug__ or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use Python 3.12 without optimization")
    if out.is_relative_to(SOURCE) or out.exists():
        raise ValueError("Choose a fresh build directory outside the repository")
    head = git("rev-parse", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")
    if git("status", "--porcelain", "--untracked-files=all"):
        raise RuntimeError("Use a clean checkout")
    # A materialized tree may use a synthetic local commit. Only pass a pair
    # collected from the authenticated public project's same commit response.
    if commit is not None or tree_pin is not None:
        if tree_pin != tree or not re.fullmatch("[0-9a-f]{40}", commit or ""):
            raise ValueError("Remote commit and tree verification required")
    else:
        commit = head
    files = {}
    for entry in git("ls-tree", "-r", "HEAD").splitlines():
        meta, name = entry.split("\t", 1)
        mode, kind, blob = meta.split()
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError("Unsafe source entry")
        if not name.startswith("distribution/public43/"):
            files[name] = blob
    pin = hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if pin != INPUT_PIN:
        raise ValueError("Application inputs changed; review the public source manifest")
    out.mkdir(parents=True)
    app = out/"base"
    subprocess.run([sys.executable,"-B",SOURCE/"distribution/build43_public.py",samples,three,app],
                   cwd=SOURCE,check=True)
    # Build recipes, binary icon inputs and platform-specific wrappers do not
    # belong inside the runtime. Preserve the exact recipe for local review.
    (app/"distribution/public43").rename(out/"recipe")
    for platform in PLATFORMS:
        filename = platform+".json"
        lock = HERE/"locks"/filename
        data = json.loads(lock.read_bytes())
        cache = out/("deps-"+platform)
        cache.mkdir()
        shutil.copyfile(lock,cache/filename)
        for row in data["wheels"]:
            if row["profile"] != "CORE":
                continue
            f = row["file"]
            if not f.endswith(".whl") or Path(f).name!=f or chr(92) in f:
                raise ValueError("Unsafe wheel path")
            shutil.copyfile(deps/f,cache/f)
        subprocess.run([sys.executable,"-B",HERE/"package.py",app,out/platform,cache,
                        HERE/"icons/xce.png",commit,platform],check=True,cwd=SOURCE)
    print("Public app source",commit,"tree",tree)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("samples","three","deps","out"):
        cli.add_argument(key,type=lambda v:Path(v).resolve())
    cli.add_argument("--commit")
    cli.add_argument("--tree-pin")
    stage(**vars(cli.parse_args()))
