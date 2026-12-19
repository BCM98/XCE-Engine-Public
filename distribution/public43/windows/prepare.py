"""Manual setup: verify an offline app/private Python before activation."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MEDIA = Path(__file__).resolve().parent / "media"
SLOT = "XCE-Public-4.3-p7"
FLAGS = ("-I", "-S", "-B", "-X", "utf8")

# This is constant code; the verified application path is argv, never code.
# Use the full standard-library layout of the pinned Astral x64 install_only
# archive; no global site, merely the tested XCE core files and entry points.
_CORE_PROBE = r'''
import importlib.util, json, sqlite3, ssl, sys, sysconfig
from importlib.metadata import distributions
from pathlib import Path

app = Path(sys.argv[1]).resolve(strict=True)
runtime = app / "runtime"
core = app / "core"
allowed = {runtime, runtime/"Lib", runtime/"DLLs", runtime/"python312.zip"}
if (sys.implementation.name != "cpython" or sys.version_info[:3] != (3, 12, 16)
        or sys.version_info.releaselevel != "final" or sysconfig.get_platform() != "win-amd64"
        or Path(sys.executable).resolve() != runtime/"python.exe"
        or Path(sys.base_prefix).resolve() != runtime
        or not (sys.flags.isolated and sys.flags.no_site and sys.flags.no_user_site
                and sys.flags.dont_write_bytecode and sys.flags.utf8_mode)
        or not all(p and Path(p).resolve() in allowed for p in sys.path)
        or "sitecustomize" in sys.modules or "usercustomize" in sys.modules
        or importlib.util.find_spec("pip") is not None):
    raise SystemExit("XCE private CPython isolation/ABI check failed")

def normalized(value):
    return value.replace("-", "_").lower()

lock = json.loads((app/"distribution"/"locks"/"Windows-x64.json").read_bytes())
if lock["target"] != "Windows-x64" or lock["python"] != "3.12":
    raise SystemExit("XCE Windows core lock is incompatible")
rows = [r["file"].split("-")[:2] for r in lock["wheels"] if r["profile"] == "CORE"]
expected = {normalized(k): v for k, v in rows}
seen = {normalized(d.name):d.version for d in distributions(path=[str(core)])}
if len(expected) != 6 or seen != expected:
    raise SystemExit("XCE bundled Core wheel versions do not match the pin")

sys.path[:0] = [str(app/key) for key in (".","src","scripts","core")]
import PIL
from PIL import Image, _imaging
import pydantic
import pydantic_core
from pydantic_core import _pydantic_core
import xce.cli
if any(not Path(mod.__file__).resolve().is_relative_to(core)
       for mod in (PIL, _imaging, pydantic, pydantic_core, _pydantic_core)):
    raise SystemExit("A Core module was loaded from outside the XCE private runtime")
if (importlib.util.find_spec("pip") is not None
        or importlib.util.find_spec("numpy") is not None
        or Image.new("L", (2, 2), 7).getpixel((1, 1)) != 7
        or pydantic.TypeAdapter(int).validate_python("29") != 29
        or sqlite3.connect(":memory:").execute("SELECT 7").fetchone() != (7,)
        or not ssl.OPENSSL_VERSION
        or not Path(xce.cli.__file__).resolve().is_relative_to(app/"src")):
    raise SystemExit("XCE bundled Core test failed")
print(json.dumps({"status":"PASS","core":seen,"python":".".join(map(str,sys.version_info[:3])),
                  "abi":sysconfig.get_platform(),"global_site":False,"pip":False,"factory":False},
                 sort_keys=True))
'''


def probe_core(app, *, cwd=None, env=None):
    """Run the actual application-owned interpreter; never use system Python."""
    app = Path(app).resolve(strict=True)
    runtime = app / "runtime"
    python = runtime / "python.exe"
    if not python.is_file() or not (runtime / "python312._pth").is_file():
        raise ValueError("Missing private Python or its fixed import paths")
    out = subprocess.run(
        [str(python), *FLAGS, "-c", _CORE_PROBE, str(app)],
        check=True, timeout=90, cwd=runtime if cwd is None else cwd, env=env,
        stdout=subprocess.PIPE, stderr=sys.stderr, text=True, encoding="utf-8",
    )
    result = json.loads(out.stdout)
    if result.get("status") != "PASS" or result.get("abi") != "win-amd64":
        raise ValueError("Private Core probe did not attest the expected runtime")
    return result


def _setup_context(media):
    # Under -I/-S this one explicit root is needed to use the existing verified
    # inventory and standard-token helpers. No optional Factory folder is read.
    sys.path.insert(0, str(media))
    try:
        from manage import safe, verify
        from distribution.win_verify import standard_token
        return safe, verify, standard_token
    finally:
        sys.path.pop(0)


def install(media, pin, location, commit):
    media = media.resolve(strict=True)
    if (sys.platform != "win32" or not sys.flags.isolated or not sys.flags.no_site
            or Path(sys.executable).resolve() != media / "runtime" / "python.exe"):
        raise RuntimeError("Start Setup using its bundled private Python")
    safe, verify, standard_token = _setup_context(media)
    if not standard_token():
        raise RuntimeError("Standard user required")
    local = Path(os.environ["LOCALAPPDATA"])
    if not local.is_absolute() or not local.is_relative_to(Path.home()) or location != local / SLOT:
        raise ValueError("Unexpected destination")
    if len(str(location)) > 99:
        raise ValueError("Profile path too long")
    info = verify(media, pin, "preview")
    if info["commit"] != commit or info["target"] != "Windows-x64" or set(info["modules"]) != {
        "CORE", "STUDIO", "SDK"
    }:
        raise ValueError("Unexpected release")
    safe(location)
    target = safe(location / "app")
    if target.exists():
        # The exact same payload may be checked and repaired by NSIS metadata
        # handling. A foreign, changed or older app is never removed or replaced.
        verify(target, pin, "preview")
        probe_core(target)
        verify(target, pin, "preview")
        return
    if location.exists() and any(location.iterdir()):
        raise ValueError("Destination is not empty")
    if shutil.disk_usage(local).free < 64 * 1024**2 + sum((media/k).stat().st_size for k in info["files"]):
        raise OSError("Insufficient space")

    # Verify and boot from a different location before promotion: no imported
    # package can accidentally succeed through the installer extraction path.
    location.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="stage-", dir=location) as temp:
        stage = safe(Path(temp) / "app")
        shutil.copytree(media, stage)
        verify(stage, pin, "preview")
        probe_core(stage)
        verify(stage, pin, "preview")
        safe(target)
        if target.exists():
            raise FileExistsError("Installation already in progress")
        stage.rename(target)


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[4] != "--bundled-core":
        raise SystemExit("Bundled XCE core setup required")
    install(MEDIA, sys.argv[1], Path(sys.argv[2]), sys.argv[3])
