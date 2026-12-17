"""Prepare reviewed fixture/dependency bytes from immutable public sources for Mac-only QA."""
from pathlib import Path
import hashlib
import runpy
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
COMMIT = "4fd5d6f26197e236443c86ef899b34785a8078f2"
TREE = "f44b5c230b2c9bd5c0dad3a451b5365b85fdf2a8"
STOCK = "b87c10a36045aebc2fed6008b8db48f93126f45a"

def git(directory, rev):
    return subprocess.check_output(["git","-C",str(directory),"rev-parse",rev],
                                   text=True,timeout=20).strip()

def main():
    src,stock,out = (Path(p).resolve() for p in sys.argv[1:])
    if (git(src,"HEAD"),git(src,"HEAD^{tree}"),git(stock,"HEAD")) != (COMMIT,TREE,STOCK):
        raise ValueError("source or fixture commit mismatch")
    out.mkdir(mode=0o700)
    # Archive sizes and hashes, extract allowlist, CORE wheels and Three.js pins
    # are unchanged from the historical public native run.
    shutil.copytree(stock/".ci/xce-preview3/fixtures",HERE/"fixtures",symlinks=True)
    cold = runpy.run_path(str(HERE/"build-linux-reference.py"),run_name="reviewed_inputs")["inputs"]
    cold.__globals__["WINDOWS"] = {}
    cold(src,out,None)
    helper = runpy.run_path(str(HERE/"inputs-linux-reference.py"),run_name="reviewed_mac_inputs")
    prep = helper["prepare"]
    prep.__globals__["TREE"] = TREE
    # The only updated recipe is the final reviewed preview.6 public packager.
    # Both C/compile and the two compiled launcher hashes are still pinned.
    prep.__globals__["RECIPE"] = {
        **helper["RECIPE"],
        "build_macos.py":"c2955ede21a63b99331e4710a77ae89c9fb2d979c3c73f5b12e4ce998ccbec12",
    }
    from argparse import Namespace
    prep(Namespace(source=src,runtime_dir=out/"input-cache",launcher_dir=out/"launchers",mirror=None))

if __name__=="__main__":
    main()

