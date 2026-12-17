# SPDX-License-Identifier: Apache-2.0
"""Native LaunchServices GUI smoke for one exact, authorized AST or XCE Mac ZIP."""

import argparse
import ctypes
import hashlib
import json
import os
import platform
import plistlib
import re
import secrets
import signal
import stat
import subprocess
import tempfile
import time
import unicodedata
import zipfile
from pathlib import Path

PRODUCTS = {
    "AST": {"var": "AST_BROWSER_QA", "home": "AST_HOME"},
    "XCE": {"var": "XCE_BROWSER_QA", "home": "XCE_HOME"},
}
FAMILIES = {"Safari", "Chrome", "Firefox", "Edge"}
ARCH = {
    "arm64": ("arm64", bytes.fromhex("0c000001")),
    "x64": ("x86_64", bytes.fromhex("07000001")),
}
STEP = "preflight"


class NotRun(Exception):
    """An interactive trial could not be conducted; never report PASS."""


class Unverified(Exception):
    """A launch was attempted but evidence was incomplete; never report PASS."""


def check(ok):
    if not ok:
        raise ValueError("fixture gate")


def command(args, *, timeout=20, env=None):
    return subprocess.run(
        [str(p) for p in args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=timeout,
        env=env,
    )


def probe(prog):
    r = command([prog], timeout=8)
    if r.returncode or len(r.stdout) > 8192:
        raise NotRun("PROBE_UNAVAILABLE")
    data = json.loads(r.stdout)
    check(
        set(data)
        == {"interactive", "family", "pids", "visible", "geometryAvailable", "front"}
        and data["family"] in FAMILIES | {"Other"}
        and type(data["interactive"]) is bool
        and type(data["geometryAvailable"]) is bool
        and isinstance(data["visible"], list)
        and isinstance(data["pids"], list)
        and all(
            type(pid) is int and 0 < pid < 2**31
            for pid in (*data["pids"], *data["visible"])
        )
        and set(data["visible"]) <= set(data["pids"])
        and type(data["front"]) is int
        and data["front"] in [0, *data["pids"]]
    )
    return data


def compile_probe(tmp):
    # Extraction/download inputs never choose this source; the workflow stages both QA files.
    source = Path(__file__).with_name("browser-session.swift")
    check(source.is_file() and not source.is_symlink())
    prog = tmp / "inspect-session"
    q = command(
        [
            "/usr/bin/xcrun",
            "swiftc",
            "-module-cache-path",
            tmp / "swift-cache",
            "-o",
            prog,
            source,
        ],
        timeout=90,
    )
    if q.returncode or not prog.is_file():
        raise NotRun("PROBE_COMPILER_UNAVAILABLE")
    return prog


def before_launch(args, tmp):
    if platform.system() != "Darwin" or platform.machine() != ARCH[args.arch][0]:
        raise NotRun("WRONG_NATIVE_HOST")
    if int(platform.mac_ver()[0].split(".")[0]) < 14 or os.geteuid() == 0:
        raise NotRun("UNSUPPORTED_OR_ROOT")
    if not args.disposable_gui_session or not args.rounds_authorized:
        raise NotRun("GUI_VM_NOT_AUTHORIZED")
    trans = command(["/usr/sbin/sysctl", "-in", "sysctl.proc_translated"])
    if trans.returncode == 0 and trans.stdout.strip() == b"1":
        raise NotRun("TRANSLATED_PROCESS")
    if Path("/dev/console").stat().st_uid != os.geteuid():
        raise NotRun("NO_MATCHING_CONSOLE_USER")
    prog = compile_probe(tmp)
    state = probe(prog)
    if not state["interactive"] or not state["geometryAvailable"]:
        raise NotRun("AQUA_WINDOW_METADATA_UNAVAILABLE")
    if state["family"] not in FAMILIES:
        raise NotRun("UNKNOWN_REGISTERED_DEFAULT_BROWSER")
    return prog, state["family"]


def digest_file(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate_zip(args):
    col = args.archive
    check(not col.is_symlink() and col.is_file() and col.stat().st_size == args.bytes)
    check(digest_file(col) == args.sha256)
    bundle = args.product + ".app"
    files, folded = {}, set()
    with zipfile.ZipFile(col) as archive:
        all_members = archive.infolist()
        check(
            5 <= len(all_members) <= 10000
            and sum(x.file_size for x in all_members) <= 400_000_000
        )
        for z in all_members:
            name = z.filename
            path = name.removesuffix("/")
            check(
                path
                in {
                    bundle,
                    "START-HERE.txt",
                    "SHA256SUMS",
                    "READ-ME.txt",
                    "SHA256SUMS.txt",
                }
                or path.startswith(bundle + "/Contents/")
                or path == bundle + "/Contents"
            )
            check(
                all(x not in {"..", ".", ""} for x in path.split("/"))
                and ":" not in name
                and "\\" not in name
                and all(ord(c) >= 32 for c in name)
                and not z.flag_bits & 1
            )
            norm = unicodedata.normalize("NFD", path).casefold()
            check(norm not in folded)
            folded.add(norm)
            mode = z.external_attr >> 16
            if z.is_dir():
                check(stat.S_IFMT(mode) in (0, stat.S_IFDIR) and z.file_size == 0)
                continue
            check(stat.S_IFMT(mode) in (0, stat.S_IFREG) and not mode & 0o7000)
            with archive.open(z) as f:
                files[name] = hashlib.file_digest(f, "sha256").hexdigest()
        info = plistlib.loads(archive.read(bundle + "/Contents/Info.plist"))
        exe = info.get("CFBundleExecutable")
        check(info.get("CFBundlePackageType") == "APPL" and exe == args.product)
        with archive.open(bundle + "/Contents/MacOS/" + exe) as binary:
            check(binary.read(8) == b"\xcf\xfa\xed\xfe" + ARCH[args.arch][1])
    return files, bundle


def xattr_names(path):
    r = command(["/usr/bin/xattr", path])
    if r.returncode:
        raise NotRun("QUARANTINE_STATUS_UNAVAILABLE")
    return set(r.stdout.splitlines())


def extract(args, tmp):
    files, bundle = validate_zip(args)
    dest = tmp / "XCE AST mật mã 资源"
    dest.mkdir(mode=0o700)
    archive_attrs = xattr_names(args.archive)
    # Preserve attributes; do not clear quarantine, change defaults or control security policies.
    r = command(
        [
            "/usr/bin/ditto",
            "-x",
            "-k",
            "--rsrc",
            "--extattr",
            "--qtn",
            args.archive,
            dest,
        ],
        timeout=60,
    )
    check(r.returncode == 0 and digest_file(args.archive) == args.sha256)
    app = dest / bundle
    if (
        b"com.apple.quarantine" in archive_attrs
        and b"com.apple.quarantine" not in xattr_names(app)
    ):
        raise NotRun("EXTRACTOR_DID_NOT_PRESERVE_QUARANTINE")
    after = {}
    for x in dest.rglob("*"):
        check(not x.is_symlink())
        if x.is_dir():
            continue
        check(x.is_file() and x.stat().st_nlink == 1)
        after[x.relative_to(dest).as_posix()] = digest_file(x)
    check(
        after == files and os.access(app / "Contents" / "MacOS" / args.product, os.X_OK)
    )
    return app


def events(path, product):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        check(
            stat.S_ISREG(st.st_mode)
            and st.st_nlink == 1
            and st.st_uid == os.geteuid()
            and not st.st_mode & 0o077
            and st.st_size <= 16384
        )
        data = f.read(16385)
    check(len(data) <= 16384)
    line_set = data.split(b"\n")
    out = []
    for line in line_set[:-1]:
        rec = json.loads(line)
        ev = rec.get("event")
        check(ev in {"dispatch", "document", "ready", "fallback"})
        fields = {"event", "pid", "family"}
        if ev == "ready":
            fields |= (
                {"titleOK", "visible", "webdriver"}
                if product == "XCE"
                else {"title_matches", "visible", "interactive"}
            )
        if ev == "dispatch" and product == "AST":
            fields |= {"accepted"}
        check(
            set(rec) == fields
            and type(rec["pid"]) is int
            and 1 < rec["pid"] < 2**31
            and rec["family"] in FAMILIES | {"Other"}
        )
        check(
            all(
                type(rec[k]) is bool
                for k in fields
                if k not in {"event", "pid", "family"}
            )
        )
        out.append(rec)
    check(len(out) <= 64 and len({item["pid"] for item in out}) <= 1)
    return out


def classify(rows, family, product):
    order = [rec["event"] for rec in rows]
    if "fallback" in order:
        raise Unverified("APP_REPORTED_FALLBACK")
    if "ready" not in order:
        if any(r["event"] == "dispatch" and r.get("accepted") is False for r in rows):
            raise Unverified("OS_DISPATCH_REJECTED")
        return None
    # The OS can schedule the browser document before open(1) returns. Require
    # both signals and a document before "ready", but not a brittle timestamp order.
    if "dispatch" not in order:
        return None
    ready = order.index("ready")
    if not any(
        r["event"] == "document" and r["family"] == family for r in rows[:ready]
    ):
        raise Unverified("NO_MATCHING_BROWSER_DOCUMENT")
    gate = rows[ready]
    if product == "XCE":
        title, active = gate["titleOK"], not gate["webdriver"]
    else:
        title, active = gate["title_matches"], gate["interactive"]
    if not (
        title
        and active
        and gate["visible"]
        and gate["family"] == family
        and rows[order.index("dispatch")].get("accepted", True) is True
    ):
        raise Unverified("BROWSER_READINESS_OR_IDENTITY_MISMATCH")
    return gate["pid"]


def own_fixture_pid(pid, app):
    # Used only to stop a verified fixture process, never the browser or any other session.
    if not pid:
        return False
    r = command(["/bin/ps", "-o", "uid=", "-p", pid])
    if r.returncode or r.stdout.strip() != str(os.geteuid()).encode():
        return False
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    proc_pidpath = lib.proc_pidpath
    proc_pidpath.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
    proc_pidpath.restype = ctypes.c_int
    buf = ctypes.create_string_buffer(4096)
    if proc_pidpath(pid, buf, len(buf)) <= 0:
        return False
    # execv in the XCE wrapper leaves the bundled interpreter at the same PID.
    # Compare file identity, allowing the system's canonical Unicode spelling.
    expected = app / "Contents/Resources/runtime/bin/python3.12"
    return expected.is_file() and os.path.samefile(os.fsdecode(buf.value), expected)


def process_is_same(pid, app):
    try:
        return own_fixture_pid(pid, app)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def trial(args, app, tmp, prog, family):
    # --env config is scoped to the actual .app. In particular, do not alter browser options,
    # launch a known browser ourselves, set a global LaunchServices key or issue an HTTP request.
    selectors = PRODUCTS[args.product]
    home, work, private_tmp = (tmp / name for name in ("home", "work", "tmp"))
    for folder in (home, work, private_tmp):
        folder.mkdir(mode=0o700)
    nonce = secrets.token_hex(16)
    receipt = home / f".{args.product.lower()}-browser-{nonce}.json"
    env = {
        "HOME": str(home),
        "TMPDIR": str(private_tmp),
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
    }
    launch = [
        "/usr/bin/open",
        "-n",
        "-W",
        "--stdout",
        "/dev/null",
        "--stderr",
        "/dev/null",
    ]
    for k, v in {**env, selectors["var"]: nonce, selectors["home"]: str(work)}.items():
        launch.extend(["--env", f"{k}={v}"])
    launch.append(str(app))
    pid = None
    p = subprocess.Popen(
        launch,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    try:
        stop = time.monotonic() + 55
        rows = []
        while time.monotonic() < stop:
            rows = events(receipt, args.product)
            if rows:
                pid = rows[0]["pid"]
            ready_pid = classify(rows, family, args.product)
            if ready_pid:
                after = probe(prog)
                if after["family"] != family or not after["interactive"]:
                    raise Unverified("DEFAULT_BROWSER_CHANGED_OR_LOGGED_OUT")
                if after["geometryAvailable"] and after["visible"]:
                    if not process_is_same(ready_pid, app):
                        raise Unverified("APP_PROCESS_NOT_CONFIRMED")
                    return family
            if p.poll() is not None:
                if p.returncode and not rows:
                    raise NotRun("LAUNCHSERVICES_REFUSED_OR_GATEKEEPER_BLOCKED")
                raise Unverified("APP_EXITED_WITHOUT_GUI_PROOF")
            time.sleep(0.35)
        if not rows:
            raise Unverified("NO_APPLICATION_RECEIPT")
        if "ready" in [row["event"] for row in rows]:
            raise Unverified("DEFAULT_VISIBLE_BROWSER_WINDOW_NOT_CONFIRMED")
        raise Unverified("DEFAULT_BROWSER_READY_NOT_CONFIRMED")
    finally:
        if process_is_same(pid, app):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        # Stop the wait client only. Do not quit the user's browser or touch another process.
        if p.poll() is None:
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(timeout=5)
        # Gatekeeper may translocate a quarantined bundle outside the fixture root.
        # When PID ownership/path cannot be proved, leave cleanup to the disposable VM.


def main():
    global STEP
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", required=True, choices=("XCE",))
    parser.add_argument("--arch", required=True, choices=tuple(ARCH))
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--bytes", required=True, type=int)
    parser.add_argument("--sha256", required=True)
    parser.add_argument(
        "--disposable-gui-session",
        action="store_true",
        help="Explicitly attest this is a disposable, logged-in macOS GUI VM.",
    )
    parser.add_argument(
        "--rounds-authorized",
        required=True,
        type=int,
        choices=(1, 2),
        help="External QA launch cap per product across both architectures.",
    )
    args = parser.parse_args()
    check(1 <= args.bytes <= 200_000_000 and re.fullmatch("[a-f0-9]{64}", args.sha256))
    args.archive = args.archive.absolute()
    # One execution = one native trial. The authorized runner dispatch counts rounds externally.
    with tempfile.TemporaryDirectory(prefix="xce-ast-aqua-") as root:
        tmp = Path(root).resolve()
        prog, family = before_launch(args, tmp)
        STEP = "archive-preserving extraction"
        app = extract(args, tmp)
        STEP = "LaunchServices browser readiness"
        result = trial(args, app, tmp, prog, family)
        print(
            f"PASS {args.product} {args.arch} default {result}: interactive app, browser window and JS title ready"
        )
        print(
            "LIMITS unsigned Gatekeeper acceptance outside this VM, browser paint quality and GPU not assessed"
        )


if __name__ == "__main__":
    try:
        main()
    except NotRun as exc:
        print(f"NOT_RUN {exc}")
        raise SystemExit(3) from None
    except Unverified as exc:
        print(f"NOT_VERIFIED {exc}")
        raise SystemExit(2) from None
    except Exception as exc:  # noqa: BLE001 -- redact local URLs and capability/nonce in CI logs.
        print(f"FAIL {STEP}: {type(exc).__name__}")
        raise SystemExit(1) from None

