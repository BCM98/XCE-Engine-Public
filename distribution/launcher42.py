"""Local control panel. A fresh capability is scoped to a single loopback session."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from manage import files, safe, save, sha
from studio_jobs42 import ASSETS, PROFILES, REAL, StudioJob, settings
from tools43 import Tools
from distribution.updates43 import Updates
from distribution.browser43 import BrowserLaunch
from xce.public_optimal_session import Session


def snapshot(source, dest, expected=None):
    if dest.exists():
        raise FileExistsError(dest)
    hashes = files(safe(source))
    if (source / "manifest.json").exists():
        hashes["manifest.json"] = sha(source / "manifest.json")
    if expected is not None and hashes != expected:
        raise ValueError("backup changed")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "copy"
        for key in hashes:
            p = stage / key
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / key, p)
            if sha(p) != hashes[key]:
                raise ValueError("copy failed")
        if not hashes:
            raise ValueError("empty project")
        stage.rename(dest)
    return hashes


class Workspace:
    def __init__(self, root, info, home):
        self.root, self.info, self.home = root, info, safe(home)
        self.proc = None
        self.optimal = Session()
        self.studio = None
        self.factory = None
        self.project = home / "projects"
        for d in [self.project, home / "backups", home / "models", home / "logs"]:
            safe(d).mkdir(parents=True, exist_ok=True, mode=0o700)
        self.cli = [sys.executable, "-I", "-B", root / "start.py"]
        self.tools = Tools(root, home, self.cli)
        self.locale = safe(home / "locale.json")
        self.updates = Updates(info,root=root)

    def run(self, *args):
        return json.loads(subprocess.check_output([*self.cli, *args], cwd=self.home, timeout=120))

    def spawn_factory(self, command, hardware, receipt=None):
        self.updates.pause()
        with (self.home / "logs" / (str(time.time_ns()) + ".log")).open("xb") as log:
            if receipt:
                with safe(receipt).open("xb") as result:
                    self.proc = subprocess.Popen(
                        [*self.cli, *command],
                        cwd=self.home,
                        stdout=result,
                        stderr=log,
                        env={**self.tools.environment(), "XCE_PROFILE": hardware},
                    )
            else:
                self.proc = subprocess.Popen(
                    [*self.cli, *command],
                    cwd=self.home,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    env={**self.tools.environment(), "XCE_PROFILE": hardware},
                )
        return self.proc

    def action(self, key, payload=None):
        if key in Session.ACTIONS:
            legacy_busy = self.proc is not None and self.proc.poll() is None
            if key == "optimal-execute":
                self.updates.pause()
            return self.optimal.action(key, payload, legacy_busy=legacy_busy)
        if self.optimal.busy() and key in {"factory-install","factory","studio-build","tools-install","stop","studio-stop","updates-download","imports","backup","restore"}:
            raise ValueError("Wait for the active optimal flow")
        if key == "locale-get":
            value = json.loads(self.locale.read_bytes()).get("locale") if self.locale.is_file() else "vi"
            return {"locale": value if value in ("vi", "en", "zh-Hans") else "en"}
        if key == "locale-set":
            if not isinstance(payload, dict) or set(payload) != {"locale"} or payload["locale"] not in ("vi", "en", "zh-Hans"):
                raise ValueError("invalid locale")
            save(self.locale, payload)
            return payload
        if key == "tools-status":
            if not isinstance(payload, dict) or set(payload) != {"workflow"}:
                raise ValueError("invalid tool check")
            return self.tools.status(payload["workflow"])
        if key == "tools-install":
            if self.proc is not None and self.proc.poll() is None:
                raise RuntimeError("wait for active build")
            return self.tools.install(payload)
        busy = (self.proc is not None and self.proc.poll() is None) or self.optimal.busy()
        if key.startswith("updates-"):
            return self.updates.action(key, payload, busy)
        if key == "status":
            factory = self.factory.status() if self.factory else None
            job_state = None
            if self.proc is not None:
                if self.factory and self.factory.proc is self.proc:
                    job_state = factory["state"]
                elif self.studio and self.studio.proc is self.proc:
                    job_state = self.studio.status()["state"]
            return {
                "version": self.info["commit"][:10],
                "modules": self.info["modules"],
                "path": str(self.home),
                "running": busy,
                "updates": self.updates.status(busy),
                "exit": self.proc.returncode if self.proc else None,
                "factory": factory,
                "job_state": job_state,
            }
        if key == "studio-status":
            supported = {"STUDIO", "FACTORY"} <= set(self.info["modules"])
            return {
                "enabled": supported,
                "viewer": (self.root / "demo/preview3d.html").is_file(),
                "job": self.studio.status() if self.studio else None,
            }
        if key == "studio-build" and not busy:
            if not {"STUDIO", "FACTORY"} <= set(self.info["modules"]):
                raise ValueError("Studio and Factory required")
            edit, hardware = settings(payload)
            self.studio = StudioJob(self.project, edit, hardware).start(self.spawn_factory)
            self.cache = self.studio.cache
            return self.studio.status()
        if key == "studio-stop" and self.studio and self.studio.proc is self.proc and busy:
            safe(self.studio.cache / "STOP").touch()
            return "STOP"
        if key == "stop" and busy:
            (self.cache / "STOP").touch()
            return "STOP"
        if key == "logs":
            return [
                p.read_text(encoding="utf8", errors="replace")[-4096:]
                for p in sorted((self.home / "logs").glob("*.log"))[-3:]
                if not p.is_symlink()
            ]
        if key == "dependencies":
            return self.run("dependencies")
        if key == "doctor":
            return self.run("doctor")
        if key == "library":
            return self.run("--root", self.project / "library", "find", "")[:100]
        if key == "models":
            specs = {}
            for filename in ["reference-v2.json", "segmentation-v21.json", "anatomy-v22.json"]:
                specs.update(json.loads((self.root / "recipes" / filename).read_bytes())["models"])
            return {
                k: ("OK" if sha(path) == v["sha256"] else "MISMATCH")
                if (path := safe(self.home / "models" / k)).is_file()
                else "MISSING"
                for k, v in specs.items()
            }
        if key == "projects":
            return sorted(p.name for p in self.project.iterdir())
        if key == "plugins":
            return [
                p.name
                for p in sorted((self.root / "adapters").iterdir())
                if p.is_dir() and not p.name.startswith(("_", "."))
            ]
        if key == "audit":
            return self.run("audit")
        if key == "imports" and "AI" in self.info["modules"]:
            # Only accept files matching existing public model digests. Never download or execute files.
            inbox = safe(self.home / "import")
            inbox.mkdir(exist_ok=True, mode=0o700)
            imported = []
            for filename in ["reference-v2.json", "segmentation-v21.json", "anatomy-v22.json"]:
                for name, spec in json.loads((self.root / "recipes" / filename).read_bytes())[
                    "models"
                ].items():
                    file = safe(inbox / name)
                    dest = safe(self.home / "models" / name)
                    if not file.is_file() or dest.exists():
                        continue
                    if file.stat().st_size > 20_000_000:
                        raise ValueError("oversize input")
                    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                        staged = Path(tmp) / name
                        shutil.copyfile(file, staged)
                        if sha(staged) != spec["sha256"]:
                            raise ValueError("unknown model")
                        os.link(staged, dest)
                    imported.append(name)
            return {"import": str(inbox), "installed": imported}
        if key == "verify":
            return {"verified": files(self.root) == self.info["files"]}
        if busy:
            raise RuntimeError("busy")
        if key == "backup":
            name = str(time.time_ns())
            hashes = snapshot(self.project, self.home / "backups" / name)
            save(self.home / "backups" / (name + ".json"), hashes)
            return {"id": name, "files": len(hashes)}
        if key == "restore":
            lock = max((self.home / "backups").glob("[0-9]*.json"))
            dest = self.home / ("restored-" + str(time.time_ns()))
            snapshot(lock.with_suffix(""), dest, json.loads(lock.read_bytes()))
            return str(dest)
        hardware = "AUTO"
        if key == "factory" and "FACTORY" in self.info["modules"]:
            if not isinstance(payload, dict) or set(payload) != {"preset", "hardware"}:
                raise ValueError("invalid Factory request")
            key, hardware = payload["preset"], payload["hardware"]
            if not isinstance(key, str) or key not in {"male", "variant", "creature"} | REAL:
                raise ValueError("invalid Factory sample")
            if not isinstance(hardware, str) or hardware not in PROFILES:
                raise ValueError("invalid hardware policy")
        if key in {"male", "variant", "creature"} | REAL and "FACTORY" in self.info["modules"]:
            edit, _ = settings({"edit": {"profile": key}, "hardware": hardware}, factory=True)
            self.factory = StudioJob(
                self.project, edit, hardware, count=(4 if key in REAL else 16), size=(384 if key in REAL else 512), delivery=("3d" if key in REAL else "all")
            ).start(self.spawn_factory)
            self.cache = self.factory.cache
            return self.action("status")
        if key == "open":
            if os.name == "nt":
                os.startfile(str(self.home))
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", self.home])
            return str(self.home)
        raise ValueError("unavailable")


def launch(root,info):
    from distribution.install43 import session
    with session(info):
        return _serve(root,info)


def _serve(root, info):
    ws = Workspace(
        root, info, Path(os.getenv("XCE_HOME", Path.home() / "XCE-Preview-Workspace")).absolute()
    )
    token = "/" + secrets.token_urlsafe(32) + "/"
    allowed = {
        "": "launcher.html",
        "dashboard": "reports/catalog/DASHBOARD.html",
        "guide": "docs/v42/USER_GUIDE.md",
        "maintenance": "docs/v42/RECOVERY_GUIDE.md",
        "ai-guide": "docs/v42/AI_AGENT_GUIDE.md",
    }
    if "STUDIO" in info["modules"]:
        for p in (root / "demo").rglob("*"):
            if p.is_file() and not p.is_symlink():
                allowed[p.relative_to(root).as_posix()] = p.relative_to(root).as_posix()

    class Handler(BaseHTTPRequestHandler):
        timeout = 5  # Do not let an idle browser preconnect stall the single dispatcher.
        def log_message(self, *args):
            pass

        def respond(self, data, mime="application/json", code=200, download=None, viewer=False):
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            policy = (
                "default-src 'self'; script-src 'unsafe-inline'; "
                "style-src 'unsafe-inline'; img-src 'self' data:; "
                "frame-ancestors 'none'; base-uri 'none'"
            )
            if viewer:
                # GLTFLoader decodes the GLB's embedded textures via same-page blob URLs.
                policy = policy.replace("img-src 'self' data:", "img-src 'self' data: blob:")
                policy = policy.replace(
                    "script-src 'unsafe-inline'", "script-src 'self' 'unsafe-inline'"
                )
                policy += "; connect-src 'self' blob:"
            self.send_header("Content-Security-Policy", policy)
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="' + download + '"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host or not self.path.startswith(token):
                return self.send_error(404)
            route, _, query = self.path[len(token) :].partition("?")
            if route == "browser-ping":
                return self.respond(b"{}")
            if route.startswith("studio-assets/"):
                job_id, _, asset = route.removeprefix("studio-assets/").partition("/")
                job = next((j for j in (ws.studio, ws.factory) if j and j.id == job_id), None)
                if job is None or asset not in ASSETS:
                    return self.send_error(404)
                try:
                    return self.respond(
                        job.read(asset),
                        {
                            "master.glb": "model/gltf-binary",
                            "preview.png": "image/png",
                            "XCE-3D-Handoff.zip": "application/zip",
                        }[asset],
                        download=asset if query == "download" and asset != "preview.png" else None,
                    )
                except (OSError, ValueError):
                    return self.send_error(404)
            name = allowed.get(route)
            if not name:
                return self.send_error(404)
            file = safe(root / name)
            content = file.read_bytes()
            if name in ("launcher.html", "demo/Studio.html", "demo/preview3d.html"):
                module = root / "distribution"
                def embedded(n):
                    return json.dumps(json.loads((module / n).read_bytes()), ensure_ascii=False).replace("<", "\\u003c")
                injected = ("<script>window.XCE_LOCALES="+embedded("locales43.json")+";window.XCE_LEGACY="+embedded("locale-legacy43.json")+";"+(module / "i18n43.js").read_text(encoding="utf8")+"</script>").encode("utf8")
                content = content.replace(b"<!--XCE_I18N-->", injected)
                if name == "launcher.html":
                    panel = safe(module / "optimal_flow_hub/extension.html").read_bytes()
                    if content.count(b"</header>") != 1:
                        raise ValueError("Unexpected launcher layout")
                    content = content.replace(b"</header>", b"</header>"+panel, 1)
            self.respond(
                content,
                {
                    ".html": "text/html; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                    ".md": "text/plain; charset=utf-8",
                    ".png": "image/png",
                    ".glb": "model/gltf-binary",
                }.get(file.suffix, "application/json"),
                viewer=name == "demo/preview3d.html",
            )
            if name == "launcher.html":
                browser.document(self.headers.get("User-Agent", ""))

        def do_POST(self):
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or not self.path.startswith(token)
                or self.headers.get("X-XCE") != "42"
            ):
                return self.send_error(403)
            try:
                action = self.path[len(token) :]
                if action == "quit" and not ws.action("status")["running"]:
                    self.server.exit_code = ws.updates.quit_code()
                    ws.updates.pause()
                    self.server.done = True
                    return self.respond(b"{}")
                payload = None
                if action in Session.ACTIONS or action in {"studio-build", "factory", "locale-set", "tools-status", "tools-install",
                              "updates-auto", "updates-on-quit", "updates-check", "updates-download", "updates-reveal", "browser-ready"}:
                    length = int(self.headers.get("Content-Length", "0"))
                    if (
                        self.headers.get_content_type() != "application/json"
                        or not 0 < length <= (65536 if action in Session.ACTIONS else 4096)
                    ):
                        return self.send_error(400)
                    self.connection.settimeout(5)
                    payload = json.loads(self.rfile.read(length))
                if action == "browser-ready":
                    browser.ready(payload, self.headers.get("User-Agent", ""))
                    return self.respond(b"{}")
                self.respond(json.dumps(ws.action(action, payload)).encode())
            except (
                ValueError,
                OSError,
                IndexError,
                RuntimeError,
                subprocess.SubprocessError,
            ) as exc:
                self.respond(json.dumps({"error": str(exc)[:1800] if action in Session.ACTIONS else type(exc).__name__}).encode(), code=400)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.done = False
        server.exit_code = 0
        server.timeout = 1
        host = f"127.0.0.1:{server.server_port}"
        url = "http://" + host + token
        browser = BrowserLaunch(url)
        browser.start()
        try:
            while not server.done and not browser.failed.is_set():
                server.handle_request()
            if browser.failed.is_set():
                server.exit_code = 1
        finally:
            browser.close()
        raise SystemExit(server.exit_code)
