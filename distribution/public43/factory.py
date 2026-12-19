"""Factory runtime: opt-in, private to the OS user. Never installs globally."""
import hashlib, json, os, secrets, shutil, stat, subprocess, sys, tempfile, time, zipfile
from http.client import HTTPException
from pathlib import Path
from urllib import error, request

def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def guard(p):
    if not p.is_absolute() or any(q.is_symlink() or q.is_junction() for q in [p, *p.parents]):
        raise ValueError("Unsafe workspace path")
    return p

def verify(folder, lock):
    guard(folder)
    files = {}
    for p in folder.rglob("*"):
        if p.is_symlink() or p.is_junction():
            return False
        if p.is_dir():
            continue
        if not p.is_file() or p.stat().st_nlink != 1:
            return False
        files[p.relative_to(folder).as_posix()] = digest(p)
    return len(files)==lock["factory_files"] and hashlib.sha256(
        json.dumps(files,sort_keys=True,separators=(",",":")).encode()
    ).hexdigest()==lock["factory_pin"]

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("Unexpected package redirect")

def fetch(row, target):
    import ssl
    url=row["url"]
    if not url.startswith("https://files.pythonhosted.org/packages/") or not url.endswith("/"+row["file"]):
        raise ValueError("Untrusted package URL")
    ctx=ssl.create_default_context()
    if sys.platform=="darwin" and Path("/etc/ssl/cert.pem").is_file():
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    opener=request.build_opener(NoRedirect,request.HTTPSHandler(context=ctx))
    length=0
    with opener.open(url,timeout=60) as r, target.open("xb") as f:
        if r.status!=200 or r.geturl()!=url:
            raise ValueError("Unexpected package")
        while block:=r.read(1024*1024):
            length+=len(block)
            if length>row["bytes"]:
                raise ValueError("Unexpected file length")
            f.write(block)
    if length!=row["bytes"] or digest(target)!=row["sha256"]:
        raise ValueError("Unexpected file checksum")

def retry_download(fetcher, row, target):
    """Retry one transient transfer, not a rejected file/URL or a completed package."""
    try:
        fetcher(row, target)
    except (TimeoutError, ConnectionError, HTTPException, error.URLError) as exc:
        if isinstance(exc, error.HTTPError) and exc.code not in {408, 429, 500, 502, 503, 504}:
            raise
        target.unlink(missing_ok=True)  # caller-owned staging file only
        fetcher(row, target)


def unpack(wheel, dest, row):
    if wheel.stat().st_size!=row["bytes"] or digest(wheel)!=row["sha256"]:
        raise ValueError("Package checksum mismatch")
    with zipfile.ZipFile(wheel) as z:
        for item in z.infolist():
            name=item.filename
            if (not name or name.startswith("/") or "\\" in name or ":" in name
                or ".." in name.split("/") or name.lower().endswith(".pth")
                or stat.S_ISLNK(item.external_attr>>16)):
                raise ValueError("Unsafe wheel member")
            if item.is_dir():
                continue
            dst=dest/name
            dst.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as src,dst.open("xb") as out:
                shutil.copyfileobj(src,out)

class Factory:
    def __init__(self,root,target):
        if target not in ("Windows-x64","macOS-arm64","macOS-x64"):
            raise ValueError("Unsupported target")
        self.lock=json.loads((root/"distribution"/"locks"/(target+".json")).read_bytes())
        if self.lock["target"]!=target:
            raise ValueError("Wrong platform")
        base=(Path.home()/"Library"/"Application Support" if target.startswith("macOS") else Path(os.environ["LOCALAPPDATA"]))
        if not base.is_relative_to(Path.home()):
            raise ValueError("User-scoped directory required")
        self.folder=guard(base/"XCE-Public"/("Factory-"+target+"-"+self.lock["factory_pin"][:12]))
        self.rows=[r for r in self.lock["wheels"] if r["profile"]=="3D FACTORY"]
        self.nonce=None
        self.valid=self.folder.is_dir() and verify(self.folder,self.lock)

    def plan(self):
        self.nonce=secrets.token_urlsafe(24)
        self.expires=time.monotonic()+300
        return {"plan":self.nonce,"installed":self.valid,"wheels":self.rows,
                "bytes":sum(x["bytes"] for x in self.rows)}

    def approve(self,payload):
        n=self.nonce
        self.nonce=None
        if (not n or time.monotonic()>self.expires or not isinstance(payload,dict)
                or payload.get("consent") is not True or payload!={"plan":n,"consent":True}):
            raise PermissionError("Explicit consent required")

    def install(self,payload):
        self.approve(payload)
        return self.install_approved()

    def install_approved(self):
        guard(self.folder)
        if self.folder.exists():
            if verify(self.folder,self.lock):
                self.valid=True
                return {"installed":True}
            raise ValueError("Unverified files already exist")
        self.folder.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder.parent) as d:
            stage=Path(d)/"runtime"
            stage.mkdir(mode=0o700)
            for row in self.rows:
                wheel=Path(d)/row["file"]
                retry_download(fetch,row,wheel)
                unpack(wheel,stage,row)
            if not verify(stage,self.lock):
                raise ValueError("Incomplete runtime")
            if self.folder.exists():
                raise FileExistsError("Installation already in progress")
            stage.rename(self.folder)
        self.valid=True
        return {"installed":True}


class FactorySetup:
    """One review for the locked, missing Factory files; never an OS setup."""

    def __init__(self, factory, tools, active):
        self.factory, self.tools, self.active = factory, tools, active
        self.batch = None

    def plan(self, *, include_blender=False):
        if type(include_blender) is not bool:
            raise ValueError("invalid optional authoring selection")
        self.batch = None
        status = self.tools.status("factory", required_only=True)
        godot = status["tools"]["godot"]
        wheels = None if self.factory.valid else self.factory.plan()
        rows = list(wheels["wheels"]) if wheels else []
        blender = (self.tools.status("authoring", required_only=True)["tools"]["blender"]
                   if include_blender else None)
        candidates = [("godot", godot)] + ([("blender", blender)] if blender is not None else [])
        tool_tokens = []
        for name, row in candidates:
            if row["plan"] and row["state"] != "present":
                rows.append({
                    "file": row["url"].rsplit("/", 1)[-1],
                    **{key: row[key] for key in ("url", "sha256", "bytes")},
                })
                tool_tokens.append((name, row["plan"]))
        identities = {(row["file"], row["sha256"]) for row in rows}
        if len(identities) != len(rows) or len({row["file"] for row in rows}) != len(rows):
            raise ValueError("duplicate setup artifact")
        token = None
        if rows:
            token = secrets.token_urlsafe(24)
            self.batch = (
                token, time.monotonic() + 300, wheels["plan"] if wheels else None,
                tuple(tool_tokens), include_blender,
            )
        return {
            "plan": token,
            "files": rows,
            "bytes": sum(row["bytes"] for row in rows),
            "godot_manual": godot["state"] != "present" and not godot["plan"],
            "blender_requested": include_blender,
            "blender_manual": blender is not None and blender["state"] != "present" and not blender["plan"],
            "blender_ready": None if blender is None else blender["state"] == "present",
            "opengl_unavailable": status["opengl"]["state"] == "unavailable",
            "restart": self.factory.valid and not self.active,
            "ready": self.active and status["ready"],
        }

    def cancel(self, payload):
        if self.batch and payload == {"plan": self.batch[0]}:
            self.batch = None
        return {"cancelled": True}

    def install(self, payload):
        batch, self.batch = self.batch, None
        if (
            not batch or time.monotonic() > batch[1] or not isinstance(payload, dict)
            or payload.get("consent") is not True
            or payload != {"plan": batch[0], "consent": True}
        ):
            raise PermissionError("Explicit Factory setup consent required")
        _, _, wheel_token, tool_tokens, include_blender = batch
        # Lock every separate provider approval before any network transfer.
        if wheel_token:
            self.factory.approve({"plan": wheel_token, "consent": True})
        tools = []
        for expected, plan in tool_tokens:
            tool = self.tools.approve({"tool": expected, "plan": plan, "consent": True})
            if tool != expected:
                raise PermissionError("changed setup provider")
            tools.append(tool)

        failed = []
        errors = (OSError, ValueError, RuntimeError, subprocess.SubprocessError, zipfile.BadZipFile)
        if wheel_token:
            try:
                self.factory.install_approved()
            except errors:
                failed.append("wheels")
        for tool in tools:
            try:
                self.tools.install_approved(tool)
            except errors:
                failed.append(tool)
        try:
            status = self.tools.status("factory", required_only=True)
            godot_ready = status["tools"]["godot"]["state"] == "present"
            opengl_unavailable = status["opengl"]["state"] == "unavailable"
            blender_ready = (self.tools.status("authoring", required_only=True)["tools"]["blender"]["state"]
                             == "present") if include_blender else None
            probe_failed = False
        except errors:
            godot_ready, opengl_unavailable, blender_ready, probe_failed = False, False, None, True
        return {
            "failed": failed,
            "restart": self.factory.valid and not self.active,
            "godot_ready": godot_ready,
            "blender_ready": blender_ready,
            "opengl_unavailable": opengl_unavailable,
            "probe_failed": probe_failed,
        }
