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
INPUT_PIN = "4e7f921e453476b6bdb2ad1e46d0fc31f01c3099ab2a6be2653ec28a9a6623e2"
PLATFORMS = ("Windows-x64", "macOS-arm64", "macOS-x64")


def git(*args):
    return subprocess.check_output(["git", "-C", SOURCE, *args]).decode().strip()


def input_inventory(rev="HEAD"):
    """Exact runtime inventory, excluding the packaging recipes themselves."""
    if rev != "HEAD" and not re.fullmatch("[a-f0-9]{40}", rev):
        raise ValueError("Use HEAD or a full Git commit/tree SHA")
    raw = subprocess.check_output(["git", "-C", SOURCE, "ls-tree", "-rz", rev])
    files = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        meta, name_bytes = entry.split(b"\t", 1)
        mode, kind, blob = meta.decode("ascii").split()
        name = name_bytes.decode("utf-8")
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError("Unsafe source entry: " + name)
        if not name.startswith("distribution/public43/"):
            files[name] = blob
    return files


def input_pin(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def source_gate(rev="HEAD"):
    files = input_inventory(rev)
    actual = input_pin(files)
    return {
        "state": "PASS" if actual == INPUT_PIN else "INPUT_PIN_MISMATCH",
        "revision": git("rev-parse", rev),
        "tree": git("rev-parse", rev+"^{tree}"),
        "expected": INPUT_PIN,
        "actual": actual,
        "files": len(files),
        "installer_built": False,
    }


def stage(samples, three, deps, out, commit=None, tree_pin=None, platform=None):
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
    gate = source_gate()
    if gate["state"] != "PASS":
        raise ValueError(f"Application input pin mismatch: {gate['actual']} (expected {gate['expected']}); review the public source inventory")
    out.mkdir(parents=True)
    app = out/"base"
    subprocess.run([sys.executable,"-B",SOURCE/"distribution/build43_public.py",samples,three,app],
                   cwd=SOURCE,check=True)
    # Build recipes, binary icon inputs and platform-specific wrappers do not
    # belong inside the runtime. Preserve the exact recipe for local review.
    (app/"distribution/public43").rename(out/"recipe")
    for platform in (PLATFORMS if platform is None else (platform,)):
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


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("samples","three","deps","out"):
        cli.add_argument(key, nargs="?", type=lambda v:Path(v).resolve())
    cli.add_argument("--commit")
    cli.add_argument("--tree-pin")
    cli.add_argument("--platform", choices=PLATFORMS, help="stage only one target, leaving default multi-platform behavior unchanged")
    modes=cli.add_mutually_exclusive_group()
    modes.add_argument("--check-source-pin", action="store_true", help="print exact Git inventory result, fail closed on a mismatch")
    modes.add_argument("--print-input-pin", action="store_true", help="calculate source digest without rewriting the pinned recipe")
    cli.add_argument("--revision", default="HEAD", help="HEAD or full commit/tree SHA for a read-only pin command")
    args=cli.parse_args()
    staging=(args.samples,args.three,args.deps,args.out)
    if args.check_source_pin or args.print_input_pin:
        if any(staging) or args.commit or args.tree_pin:
            cli.error("pin commands take no staging inputs")
        gate=source_gate(args.revision)
        if args.print_input_pin:
            print(gate["actual"])
            return 0
        print(json.dumps(gate, sort_keys=True))
        return 0 if gate["state"] == "PASS" else 1
    if None in staging or args.revision != "HEAD":
        cli.error("staging requires samples, three, deps, out")
    stage(*staging, commit=args.commit, tree_pin=args.tree_pin, platform=args.platform)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
