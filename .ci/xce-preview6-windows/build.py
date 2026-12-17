"""QA-only preview.6 builder. No signing, release, private refs or fixture execution."""
from pathlib import Path, PurePosixPath
from concurrent.futures import ThreadPoolExecutor
from urllib import request
import hashlib, json, os, platform, re, shutil, subprocess, sys, zipfile

HERE = Path(__file__).resolve().parent
DEBIAN = "https://deb.debian.org/debian/pool/main/n/nsis/"
THREE = "https://raw.githubusercontent.com/BCM98/AST-Public/2489c613cb99a301d9af2c935c3bd024bde66cf9/vendor/three/"
NAMES = ("male", "creature", "real-female", "real-male")
TARGETS = ("Windows-x64", "macOS-arm64", "macOS-x64")
NOTICE = "eb638bd6dc5bb3b7cd28cfbfee5cf7abe148be89ed1dc3c0e414f95b9195891a"
EXE = "XCE-4.3.0-preview.6-Windows-x64-Unsigned-Setup.exe"
NSIS = {
    "nsis_3.11-1_amd64.deb": "e6eb6ffb70f0df09e95dedb2d2cf55ad3c2679f7c2ae357d0c00cc4c83178690",
    "nsis-common_3.11-1_all.deb": "103a3284c1a5356efa0aba90fdfc391c3cde8e7df8726377cef0f98471584047",
}
FIXTURES = {
    "creature": (2335727, "9427ec23e2b3fc0dcf2c7ed7f4528bc79dbaaca31d5e645e94db827c6d34b686"),
    "male": (5495757, "a1d6e724f453355a9ee74a132e1863309575393b01603b9051c84d7d7e574bba"),
    "real-female": (5398119, "06a2e09952739cb6f84cecd562f2db0c18cd1b93e3f010b77f8d5caf88844475"),
    "real-male": (5028221, "9133af2d65bc5b41911068f3509ef44921990c76cc3a09152a33f8e58c770122"),
}

def require(test, why):
    if not test:
        raise RuntimeError(why)

def digest(p):
    require(p.is_file() and not p.is_symlink(), "expected plain file")
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("unexpected dependency redirect")

def download(item):
    src, dest, digest_pin, length = item
    require(re.fullmatch("[0-9a-f]{64}", digest_pin), "invalid dependency hash")
    dest.parent.mkdir(parents=True, exist_ok=True)
    limit = length if length is not None else 30 * 1024**2
    require(0 < limit <= 30 * 1024**2, "unexpected dependency limit")
    with request.build_opener(NoRedirect).open(src, timeout=40) as response, dest.open("xb") as out:
        require(response.status == 200 and response.geturl() == src, "dependency response")
        while data := response.read(1024 * 1024):
            require(out.tell() + len(data) <= limit, "dependency size ceiling")
            out.write(data)
    require(digest(dest) == digest_pin and (length is None or dest.stat().st_size == length),
            "dependency pin: " + dest.name)

def fixtures(src, dest):
    for name, (size, pin) in FIXTURES.items():
        archive = src / (name + ".zip")
        require(digest(archive) == pin and archive.stat().st_size == size, "public fixture pin")
        folder = dest / name
        folder.mkdir(parents=True)
        seen, total = set(), 0
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                p = PurePosixPath(m.filename)
                total += m.file_size
                require(m.filename == name + "/" + p.name and p.name not in {"", ".", ".."} and
                        re.fullmatch(r"[A-Za-z0-9_.-]+", p.name) and p.name not in seen
                        and (p.suffix in (".png", ".json", ".glb") or p.name == "SHA256SUMS")
                        and 0 < m.file_size <= 8_000_000 and total <= 40_000_000,
                        "unexpected public study archive member")
                seen.add(p.name)
                with z.open(m) as source, (folder / p.name).open("xb") as out:
                    shutil.copyfileobj(source, out, 1024**2)
        require({"master.json", "master.glb", "qa.json", "native.png", "SHA256SUMS"} <= seen,
                "missing public study member")

def main():
    require(len(sys.argv) == 4 and sys.version_info[:2] == (3, 12) and
            sys.platform == "linux" and platform.machine() == "x86_64",
            "Linux x86-64 with Python 3.12 expected")
    source, study, out = map(lambda x: Path(x).resolve(), sys.argv[1:])
    commit, tree = os.environ["SOURCE_SHA"], os.environ["SOURCE_TREE"]
    require(all(re.fullmatch("[0-9a-f]{40}", x) for x in (commit, tree)), "reviewed public source pins")
    def git(*args):
        return subprocess.check_output(["git", "-C", source, *args], text=True, timeout=20).strip()
    require(git("rev-parse", "HEAD") == commit and git("rev-parse", "HEAD^{tree}") == tree
            and not git("status", "--porcelain", "--untracked-files=all"), "wrong or modified source")
    require(not out.is_relative_to(source) and not out.is_relative_to(HERE.parent), "private scratch expected")
    out.mkdir(mode=0o700)
    recipe = source / "distribution/public43"
    win = out / "win"
    win.mkdir()
    legal = win / "windows-external-notices.txt"
    previous = out / "verified-public-preview5-only-for-notices.exe"
    subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                    "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "4",
                    "--max-time", "75", "--max-filesize", "16076699",
                    "https://github.com/BCM98/XCE-Engine-Public/releases/download/v4.3.0-preview.5/"
                    "XCE-4.3.0-preview.5-Windows-x64-Unsigned-Setup.exe", "--output", previous],
                   check=True, timeout=80)
    require(previous.stat().st_size == 16076699 and
            digest(previous) == "812faaf6bb9d9c517d00fc69a658fee6f4e07b6a3470179ce1f2a5fe44f2bf2f",
            "old release does not match exact public legal bytes")
    with previous.open("rb") as inp, legal.open("xb") as o:
        subprocess.run([sys.executable, "-I", "-B", HERE / "recover_windows_notices.py"],
                       stdin=inp, stdout=o, check=True, timeout=35)
    require(digest(legal) == NOTICE, "approved external legal notice missing or changed")
    previous.unlink()
    work = {}
    for target in TARGETS:
        d = json.loads((recipe / "locks" / (target + ".json")).read_bytes())
        require(d["target"] == target and sum(r["profile"] == "CORE" for r in d["wheels"]) == 6,
                "unexpected dependency lock")
        for row in d["wheels"]:
            if row["profile"] != "CORE":
                continue
            name, url = row["file"], row["url"]
            require(re.fullmatch(r"[A-Za-z0-9_.-]+[.]whl", name) and
                    re.fullmatch(r"https://files[.]pythonhosted[.]org/packages/[0-9a-f/]+/" + re.escape(name), url),
                    "unexpected wheel path")
            item = (url, out / "wheels" / name, row["sha256"], row["bytes"])
            require(name not in work or work[name] == item, "inconsistent wheel pins")
            work[name] = item
    for name, sha in NSIS.items():
        work[name] = (DEBIAN + name, win / name, sha, None)
    runtime = (source / "adapters/web40/modules.sha256").read_text().splitlines()
    require(len(runtime) == 6, "Three.js file inventory")
    for line in runtime:
        sha, rel = line.split()
        require(re.fullmatch(r"[A-Za-z0-9_./-]+", rel) and not rel.startswith("/") and ".." not in rel.split("/"), "Three.js path")
        work[rel] = (THREE + rel, out / "three" / rel, sha, None)
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(download, work.values()))
    fixtures(study, out / "samples")
    # Independently show whether this hosted Linux image can execute the pinned compiler.
    compiler = out / "compiler-test"
    compiler.mkdir()
    for name in NSIS:
        subprocess.run(["dpkg-deb", "-x", win / name, compiler], check=True, timeout=20)
    version = subprocess.check_output([compiler / "usr/bin/makensis", "-VERSION"],
        env={"NSISDIR": str(compiler / "usr/share/nsis"), "PATH": "/usr/bin:/bin"}, text=True, timeout=15).strip()
    require(version.startswith("v3.11") or version.startswith("3.11"), "wrong NSIS compiler version: " + version)
    print("Compiler preflight:", platform.platform(), version, flush=True)
    stage, windows = out / "stage", out / "windows"
    subprocess.run([sys.executable, "-I", "-B", recipe / "stage.py", out/"samples", out/"three", out/"wheels", stage],
                   cwd=source, check=True, timeout=300)
    app = stage / "Windows-x64"
    subprocess.run([sys.executable, "-I", "-B", recipe / "windows/build.py", "--app", app,
                    "--source", source, "--commit", commit, "--app-pin", digest(app/"manifest.json"),
                    "--deps", out/"wheels", "--inputs", win, "--icons", recipe/"icons", "--output", windows],
                    cwd=source, check=True, timeout=300)
    result = json.loads((windows / "result.json").read_bytes())
    exe = windows / EXE
    require(result["file"] == EXE and result["commit"] == commit and result["native"] == "NOT_RUN"
            and result["signature"] == "UNSIGNED" and result["sha256"] == digest(exe)
            and result["size"] == exe.stat().st_size and result["manifest"] == digest(windows/"media/manifest.json")
            and not result["bundled_cpython"] and not result["bundled_wheels"],
            "preview.6 candidate identity or distribution boundary")
    handoff = out / "handoff"
    handoff.mkdir()
    shutil.copyfile(exe, handoff/EXE)
    shutil.copyfile(windows/"result.json", handoff/"result.json")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write(f'sha={result["sha256"]}\nmanifest={result["manifest"]}\nbytes={result["size"]}\n')

if __name__ == "__main__":
    main()

