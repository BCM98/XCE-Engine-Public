# SPDX-License-Identifier: Apache-2.0
"""Read-only-to-host native smoke test for the exact XCE public .4 unsigned Mac ZIPs."""

import argparse
import hashlib
import io
import json
import os
import platform
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

COMMIT = "e81dab6f77dae4857da8ad4c3ad06dec0c1e8a06"
MEDIA = {
    "arm64": (
        42_352_098,
        "75541ec2a246b0ac98e73f7608e76641aeb1562253b47e4b7f631fe26b2c23de",
        "739f64106e914cde7d175c7eaf4d6bde5b265dc8297075b02ef69f52439b1def",
        "arm64",
    ),
    "x64": (
        42_771_438,
        "0cda87ca3948910c1b0415fcec086fb566246f3d903163cc746aea09ac6900e0",
        "97ac437537abc30903dc051ed21515483feb12a4d938c407b675620512cdc992",
        "x86_64",
    ),
}
BUNDLE = "XCE.app/Contents"
RES = BUNDLE + "/Resources"
APP = RES + "/app"
LAUNCH = BUNDLE + "/MacOS/XCE"
PYTHON = RES + "/runtime/bin/python3.12"
SAMPLES = {
    "creature": "2ff06e8e10533474b7668595bc1ed419fb6f22d4575724358e9bece677ec4d20",
    "male": "fc36cc508d63cac88a027794660e5b48827cca963ab8db2fcbb4b1c5928374bb",
    "real-female": "2b61669d8ef8f8994b61a62d90290ece9e7e230a908a7540a7c5a85d0f2a9450",
    "real-male": "856313725257229e51e614f7687902b28c0209b1853e44d368eeee1f60a96e92",
}
CORE = {
    "annotated_types": "0.8.0",
    "pillow": "13.0.0",
    "pydantic": "2.13.4",
    "pydantic_core": "2.46.4",
    "typing_extensions": "4.16.0",
    "typing_inspection": "0.4.5",
}
STAGE = "input"


def gate(ok):
    if not ok:
        raise ValueError("unexpected test result")


def h(data):
    return hashlib.sha256(data).hexdigest()


def read_exact(archive, arch):
    length, digest, manifest, _machine = MEDIA[arch]
    gate(archive.is_file() and not archive.is_symlink())
    gate(archive.stat().st_size == length)
    data = archive.read_bytes()
    gate(len(data) == length and h(data) == digest)
    # Open only the authenticated bytes, not a second read of a mutable pathname.
    return data, manifest


def unpack_exact(data, folder):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        rows = zf.infolist()
        gate(len(rows) == 1135)
        gate(sum(m.file_size for m in rows) < 180_000_000)
        seen = set()
        members = {}
        for row in rows:
            raw = row.filename
            mode = row.external_attr >> 16
            clean = unicodedata.normalize("NFD", raw).casefold()
            gate(
                raw in {"SHA256SUMS", "START-HERE.txt"} or raw.startswith(BUNDLE + "/")
            )
            gate(not any(x in {"", ".", ".."} for x in raw.split("/")))
            gate(
                not any(x in raw for x in (":", "\\"))
                and all(ord(c) >= 32 for c in raw)
            )
            gate(clean not in seen and stat.S_ISREG(mode) and not row.flag_bits & 1)
            gate((mode & 0o777) in {0o644, 0o755})
            seen.add(clean)
            content = zf.read(row)
            out = folder / raw
            out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with out.open("xb") as f:
                f.write(content)
            out.chmod(mode & 0o777)
            members[raw] = h(content)
    inventory = {}
    for row in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        gate(re.fullmatch("[a-f0-9]{64}  .+", row) is not None)
        gate(row[66:] not in inventory)
        inventory[row[66:]] = row[:64]
    gate(inventory == {k: v for k, v in members.items() if k != "SHA256SUMS"})
    return members


def env_for(home, workspace, temporary):
    env = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(home),
        "TMPDIR": str(temporary),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XCE_HOME": str(workspace),
        "XCE_NO_BROWSER": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONSAFEPATH": "1",
    }
    return env


def cli(folder, env, action, *, native_host=None):
    executable = folder / PYTHON if native_host is None else native_host
    args = [
        str(executable),
        "-I",
        "-B",
        "-X",
        "utf8",
        str(folder / APP / "start.py"),
        action,
    ]
    r = subprocess.run(
        args,
        cwd=folder,
        env=env,
        timeout=60,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    if action == "produce":
        gate(r.returncode != 0 and r.stderr.strip() == b"3D FACTORY required")
        return None
    gate(r.returncode == 0)
    return json.loads(r.stdout)


def read_origin(process):
    allowed = re.compile(r"http://127\.0\.0\.1:(\d{1,5})/[A-Za-z0-9_-]{43}/")
    end = time.monotonic() + 25
    with selectors.DefaultSelector() as select:
        select.register(process.stdout, selectors.EVENT_READ)
        buf = b""
        while time.monotonic() < end and len(buf) < 8192:
            if not select.select(max(0, min(0.5, end - time.monotonic()))):
                if process.poll() is not None:
                    break
                continue
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                row, buf = buf.split(b"\n", 1)
                text = row.strip().decode("ascii", errors="ignore")
                m = allowed.fullmatch(text)
                if m and 1024 < int(m[1]) <= 65535:
                    return text, "http://127.0.0.1:" + m[1]
        raise RuntimeError("launcher readiness not verified")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        raise ValueError("unexpected loopback redirect")


def launcher(folder, env, manifest, *, injected=None):
    global STAGE
    args = [str(folder / LAUNCH)] if injected is None else injected
    with subprocess.Popen(
        args,
        cwd=folder,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            STAGE = "launch native binary"
            base, origin = read_origin(process)
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}), NoRedirect()
            )

            def read(route, payload=None, status=200):
                gate(re.fullmatch(r"[A-Za-z0-9_.\-/]*", route) is not None)
                kw = {}
                if payload is not None:
                    kw.update(
                        method="POST",
                        data=json.dumps(payload).encode(),
                        headers={
                            "Origin": origin,
                            "Content-Type": "application/json",
                            "X-XCE": "42",
                        },
                    )
                req = urllib.request.Request(base + route, **kw)
                try:
                    with opener.open(req, timeout=10) as response:
                        gate(response.status == status)
                        b = response.read(45_000_001)
                        gate(len(b) <= 45_000_000)
                        return b
                except urllib.error.HTTPError as exc:
                    exc.close()
                    gate(status != 200 and exc.code == status)
                    return b""

            def api(route, payload=None):
                return json.loads(read(route, {} if payload is None else payload))

            html = read("")
            gate(b"XCE" in html and b"window.XCE_LOCALES" in html)
            STAGE = "offline Studio and GitHub link"
            studio = read("demo/Studio.html")
            gate(b"window.XCE_LOCALES" in studio)
            gate(b'id="githubSupport" href="https://github.com/BCM98/XCE-Engine-Public"' in studio)
            gate(b"window.XCE_LOCALES" in read("demo/preview3d.html"))
            STAGE = "launcher status and update lock"
            pref = api("status")
            gate(
                pref["version"] == COMMIT[:10]
                and set(pref["modules"]) == {"CORE", "STUDIO", "SDK"}
            )
            gate(
                pref["updates"]["enabled"] is False
                and pref["updates"]["canInstall"] is False
            )
            read("updates-check", {"check": True}, 400)
            STAGE = "locale roundtrip"
            for lang in ("vi", "en", "zh-Hans"):
                gate(api("locale-set", {"locale": lang}) == {"locale": lang})
                gate(api("locale-get") == {"locale": lang})
            STAGE = "four packaged GLB checksums"
            for name, expected in SAMPLES.items():
                route = "demo/" + name + "/master.glb"
                payload = read(route)
                gate(
                    payload[:4] == b"glTF"
                    and h(payload) == expected == manifest["files"][route]
                )
            STAGE = "Factory consent plan versus public lock"
            plan = api("factory-plan")
            lock_path = "distribution/locks/" + manifest["target"] + ".json"
            lock_bytes = (folder / APP / lock_path).read_bytes()
            gate(h(lock_bytes) == manifest["files"][lock_path])
            expected = [
                {k: row[k] for k in ("file", "url", "sha256", "bytes")}
                for row in json.loads(lock_bytes)["wheels"] if row["profile"] == "3D FACTORY"
            ]
            gate(
                len(expected) == 5
                and [{k: row[k] for k in ("file", "url", "sha256", "bytes")}
                     for row in plan["files"]] == expected
                and plan["bytes"] == sum(x["bytes"] for x in expected)
                and isinstance(plan["plan"], str)
                and plan["ready"] is False
                and isinstance(plan["godot_manual"], bool)
            )
            STAGE = "Factory refusal and cancellation"
            read("factory-install", {"plan": plan["plan"], "consent": False}, 400)
            plan = api("factory-plan")
            gate(plan["plan"] is not None)
            gate(api("factory-cancel", {"plan": plan["plan"]}) == {"cancelled": True})
            gate(
                not (
                    Path(env["HOME"]) / "Library/Application Support/XCE-Public"
                ).exists()
            )
            STAGE = "quit and verify normal exit"
            gate(api("quit") == {})
            gate(process.wait(timeout=15) == 0)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=4)


def run(arch, raw, manifest_pin, dest, index):
    global STAGE
    STAGE = f"trial {index} extraction"
    home = dest / "home"
    app = dest / "XCE công khai 资源"
    temporary = dest / "tmp"
    for folder in (home, temporary, app):
        folder.mkdir(mode=0o700)
    extracted = unpack_exact(raw, app)
    manifest_bytes = (app / APP / "manifest.json").read_bytes()
    gate(h(manifest_bytes) == manifest_pin)
    manifest = json.loads(manifest_bytes)
    gate(manifest["target"] == "macOS-" + arch and manifest["commit"] == COMMIT)
    gate(set(manifest["modules"]) == {"CORE", "STUDIO", "SDK"})
    gate(
        manifest["files"]
        == {
            name.removeprefix(APP + "/"): digest
            for name, digest in extracted.items()
            if name.startswith(APP + "/") and name != APP + "/manifest.json"
        }
    )

    STAGE = f"trial {index} CLI"
    env = env_for(home, dest / "workspace", temporary)
    gate(cli(app, env, "dependencies") == CORE)
    gate(len(cli(app, env, "doctor")) > 5)
    gate(cli(app, env, "audit").get("entries", 0) > 0)
    cli(app, env, "produce")

    STAGE = f"trial {index} launch and quit"
    launcher(app, env, manifest)
    locale = json.loads((dest / "workspace/locale.json").read_bytes())
    gate(locale == {"locale": "zh-Hans"})

    STAGE = f"trial {index} untouched app"
    gate(
        extracted
        == {
            p.relative_to(app).as_posix(): h(p.read_bytes())
            for p in app.rglob("*")
            if p.is_file()
        }
    )
    print(
        f"PASS trial {index}: exact files, native CLI, launcher + 3 locales, 4 sample GLBs, no-consent/no-update, quit",
        flush=True,
    )


def main():
    global STAGE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("arch", choices=tuple(MEDIA))
    args = parser.parse_args()
    STAGE = "native host gate"
    gate(platform.system() == "Darwin" and platform.machine() == MEDIA[args.arch][3])
    gate(os.geteuid() != 0 and int(platform.mac_ver()[0].split(".")[0]) >= 14)
    STAGE = "archive identity"
    raw, expected = read_exact(args.archive, args.arch)
    print("PASS exact archive SHA-256 and byte length")
    for n in (1,):
        with tempfile.TemporaryDirectory(prefix=f"xce-macos-smoke-{n}-") as folder:
            # macOS temp paths may use /var symlinks; normalise before launching
            # so XCE's own links-are-unsafe policy stays intact.
            run(args.arch, raw, expected, Path(folder).resolve(), n)
    print(
        "LIMITS: not Finder/Gatekeeper, notarization, visual rendering, OpenGL/Factory execution or installer privileges",
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as err:  # noqa: BLE001 -- never expose loopback capability in CI logs.
        # The local app URL is a capability and must never be printed in logs.
        print(f"FAIL {STAGE}: {type(err).__name__}", file=sys.stderr)
        raise SystemExit(1) from None

