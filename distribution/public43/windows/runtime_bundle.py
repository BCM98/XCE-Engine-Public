"""Only the exact reviewed Windows CPython archive can populate the private runtime.

Nothing here retrieves or executes an input. Microsoft runtime distribution rights
are a separate release gate. Build output is for internal QA only by default.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
PIN = HERE / "cpython-win-x64.json"
MAX_ARCHIVE_MEMBERS = 4_000
MAX_UNPACKED_BYTES = 160_000_000
MAX_SINGLE_BYTES = 40_000_000
MAX_RUNTIME_BYTES = 40_000_000
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:[.]|$)", re.I)
SAFE_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+~() -]*|_[A-Za-z0-9_.+~() -]+")
ROOT = {"python.exe", "python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"}
LIB_BLOCK = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "venv", "distutils", "lib2to3"}
DLL_BLOCK = {"_tkinter.pyd", "tcl86t.dll", "tk86t.dll"}
PE_SUFFIX = {".exe", ".dll", ".pyd"}
NOTICES = "cpython31216-notices"
PTH = b".\r\nDLLs\r\nLib\r\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_name(name):
    parts = name.split("/")
    require(parts[0] == "python" and len(parts) >= 2, "invalid runtime archive root")
    for part in parts:
        require(SAFE_PART.fullmatch(part) and not part.endswith((".", " ")) and not RESERVED.match(part), "invalid runtime archive member")
    require(len(name) <= 138, "runtime archive member name too long")
    return "/".join(parts[1:])


def keep(rel):
    posix = PurePosixPath(rel)
    p = posix.parts
    suffix = posix.suffix.lower()
    if len(p) == 1:
        return rel in ROOT
    if p[0] == "DLLs" and len(p) == 2:
        return p[1] not in DLL_BLOCK and suffix in {".pyd", ".dll"}
    if p[0] == "Lib" and len(p) >= 2:
        return not any(x.lower() in LIB_BLOCK or x == "__pycache__" for x in p[1:]) and suffix not in {
            ".exe", ".pyd", ".dll", ".pyc", ".pyo", ".whl", ".pdb", ".a", ".lib", ".so", ".dylib",
        }
    return False


def verify_amd64(path):
    with path.open("rb") as stream:
        h = stream.read(64)
        require(len(h) == 64 and h[:2] == b"MZ", "bundled runtime expected Windows native PE")
        offset = struct.unpack_from("<I", h, 60)[0]
        require(64 <= offset < 1048576, "invalid Windows PE offset")
        stream.seek(offset)
        signature = stream.read(6)
        require(signature == b"PE\0\0\x64\x86", "runtime native file is not AMD64")


def inspect_members(tf):
    seen, file_names, selected = {}, set(), {}
    total = 0
    for i, member in enumerate(tf, 1):
        require(i <= MAX_ARCHIVE_MEMBERS, "runtime archive member limit")
        require(member.isfile() and not member.issparse() and 0 <= member.size <= MAX_SINGLE_BYTES, "non-regular or oversized runtime member")
        if member.name == "python/Scripts/.empty":
            require(member.size == 0, "unexpected empty directory marker")
            continue  # reviewed inert wheel-folder marker; never extracted
        rel = safe_name(member.name)
        names = PurePosixPath(rel).parts
        for depth in range(1, len(names) + 1):
            prefix = "/".join(names[:depth])
            key = prefix.casefold()
            existing = seen.setdefault(key, prefix)
            require(existing == prefix, "case collision in runtime archive")
            if depth < len(names):
                require(key not in file_names, "file/directory collision in runtime archive")
        key = rel.casefold()
        require(key not in file_names, "duplicate runtime member")
        require(not any(other.startswith(key + "/") for other in seen if other != key), "file/directory collision in runtime archive")
        file_names.add(key)
        total += member.size
        require(total <= MAX_UNPACKED_BYTES, "runtime archive unpacked cap")
        if keep(rel):
            selected[rel] = member
    require(ROOT <= selected.keys() and {"Lib/encodings/__init__.py", "DLLs/_ssl.pyd", "DLLs/_sqlite3.pyd"} <= selected.keys(),
            "incomplete private CPython")
    require(not {rel.casefold() for rel in selected} & {"python312._pth"}, "unexpected path override")
    return selected


def companion_notices(archive, dest, meta):
    cfg = meta["notices"]
    require(len(cfg) == 10, "incorrect required CPython notice set")
    root = archive.parent / NOTICES
    require(root.is_dir() and not root.is_symlink(), "missing reviewed dependency notices")
    out = dest / "notices"
    out.mkdir()
    for name, sha in sorted(cfg.items()):
        require(re.fullmatch(r"LICENSE[.][A-Za-z0-9_.+-]+[.]txt", name) and re.fullmatch(r"[a-f0-9]{64}", sha), "invalid notice pin")
        p = root / name
        require(p.is_file() and not p.is_symlink() and p.stat().st_size < 100_000 and digest(p) == sha, "notice digest mismatch: " + name)
        shutil.copyfile(p, out / name)


def embed_runtime(archive, dest):
    """Writes a complete owned tree after all exact input and output checks pass."""
    archive, dest = Path(archive), Path(dest)
    meta = json.loads(PIN.read_text(encoding="utf-8"))
    require(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(), "runtime destination must not exist")
    require(archive.is_file() and not archive.is_symlink() and archive.name == meta["filename"] and
            archive.stat().st_size == meta["bytes"] and digest(archive) == meta["sha256"], "unapproved CPython archive")
    with tempfile.TemporaryDirectory(prefix=".runtime-stage-", dir=dest.parent) as scratch:
        temp = Path(scratch) / "private"
        temp.mkdir()
        with tarfile.open(archive, "r:gz") as tf:
            for rel, member in inspect_members(tf).items():
                p = temp / rel
                p.parent.mkdir(exist_ok=True, parents=True)
                with tf.extractfile(member) as src, p.open("xb") as out:
                    shutil.copyfileobj(src, out)
                require(p.stat().st_size == member.size, "unexpected CPython file length")
                if p.suffix.lower() in PE_SUFFIX:
                    verify_amd64(p)
        require(digest(temp / "LICENSE.txt") == meta["license_sha256"], "incorrect PSF/Microsoft notices")
        companion_notices(archive, temp, meta)
        (temp / "python312._pth").write_bytes(PTH)
        files = {p.relative_to(temp).as_posix(): digest(p) for p in sorted(temp.rglob("*")) if p.is_file()}
        payload_size = sum((temp / rel).stat().st_size for rel in files)
        require(payload_size <= MAX_RUNTIME_BYTES, "private runtime payload cap")
        payload_pin = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        temp.rename(dest)
    return {
        "schema": "xce.windows.private-cpython/1",
        "cpython": meta["cpython"], "provider": meta["provider"], "release": meta["release"], "target": "Windows-x64",
        "source_url": meta["url"], "bytes": meta["bytes"], "sha256": meta["sha256"], "files": len(files),
        "payload_bytes": payload_size, "payload_pin": payload_pin, "python_relpath": "runtime/python.exe",
        "python_sha256": files["python.exe"], "redistribution_status": "REVIEW_REQUIRED_BEFORE_DISTRIBUTION",
    }
