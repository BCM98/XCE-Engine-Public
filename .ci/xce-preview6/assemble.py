from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys

ARCHES = ("arm64", "x64")
PROFILES = ("male", "creature", "real-female", "real-male")
VER = "4.3.0-preview.6"
BASE = Path(__file__).resolve().parent.parent

def checked(condition, message):
    if not condition:
        raise ValueError(message)

def digest(p):
    checked(p.is_file() and not p.is_symlink(), f"not a regular file: {p.name}")
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def main():
    if len(sys.argv) not in (7, 8):
        raise SystemExit("assemble.py SOURCE COMMIT TREE SAMPLES STAGE OUTPUT [PINNED_INPUTS_DIR]")
    src, samples, stage, output = (Path(sys.argv[j]).resolve() for j in (1,4,5,6))
    commit, tree = sys.argv[2:4]
    inputs = Path(sys.argv[7]).resolve() if len(sys.argv) == 8 else BASE
    checked(all(re.fullmatch(r"[0-9a-f]{40}", x) for x in (commit, tree)), "missing exact source pins")
    checked(not output.is_relative_to(src) and not output.exists(), "new external output required")
    def git(*args):
        return subprocess.check_output(["git", "-C", str(src), *args], text=True, timeout=20).strip()
    checked((git("rev-parse","HEAD")==commit or os.environ.get("XCE_VERIFIED_SYNTHETIC_TREE")==tree) and
            git("rev-parse","HEAD^{tree}")==tree and
            not git("status","--porcelain","--untracked-files=all"), "wrong or dirty source")
    tool = src / "distribution/public43/macos/build_macos.py"
    sample_hashes = {x: digest(samples/x/"master.glb") for x in PROFILES}
    output.mkdir(mode=0o700)
    receipts = {}
    for arch in ARCHES:
        target = "macOS-"+arch
        app = stage/target
        m = app/"manifest.json"
        doc = json.loads(m.read_bytes())
        checked(doc["commit"]==commit and doc["target"]==target and doc["version"]==VER,
                "wrong staged source")
        checked(all(doc["files"]["demo/"+n+"/master.glb"]==p for n,p in sample_hashes.items()),
                "wrong staged sample")
        subprocess.run([sys.executable,"-I","-B",str(tool),"--repo",str(src),"--commit",commit,
                        "--tree",tree,"--arch",arch,"--app",str(app),"--manifest-sha256",digest(m),
                        "--launchers",str(inputs/"launchers"),"--deps",str(inputs/"wheels"),
                        "--samples",str(samples),"--python-archives",str(inputs/"input-cache"),
                        "--output",str(output/arch)], check=True, timeout=180)
        receipt = json.loads((output/arch/(arch+".json")).read_bytes())
        p = output/arch/f"XCE-{VER}-macOS-{arch}-Unsigned.zip"
        checked(receipt["source_commit"]==commit and receipt["name"]==p.name and
                receipt["sha256"]==digest(p) and receipt["manifest"]==digest(m) and
                receipt["bytes"]==p.stat().st_size, "candidate receipt mismatch")
        receipts[arch] = {k:receipt[k] for k in ("name","bytes","sha256","manifest","file_count")}
    result = {"commit":commit,"tree":tree,"version":VER,"samples":sample_hashes,"media":receipts}
    (output/"mac-qa-pins.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print("PACKAGING PASS; native QA and signing NOT RUN")

if __name__=="__main__":
    main()

