"""Factory runtime: opt-in, private to the OS user. Never installs globally."""
import hashlib, json, os, secrets, shutil, stat, sys, tempfile, time, zipfile
from pathlib import Path
from urllib import request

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

    def install(self,payload):
        n=self.nonce
        self.nonce=None
        if (not n or time.monotonic()>self.expires or not isinstance(payload,dict)
                or payload.get("consent") is not True or payload!={"plan":n,"consent":True}):
            raise PermissionError("Explicit consent required")
        guard(self.folder)
        if self.folder.exists():
            if verify(self.folder,self.lock):
                return {"installed":True}
            raise ValueError("Unverified files already exist")
        self.folder.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder.parent) as d:
            stage=Path(d)/"runtime"
            stage.mkdir(mode=0o700)
            for row in self.rows:
                wheel=Path(d)/row["file"]
                fetch(row,wheel)
                unpack(wheel,stage,row)
            if not verify(stage,self.lock):
                raise ValueError("Incomplete runtime")
            if self.folder.exists():
                raise FileExistsError("Installation already in progress")
            stage.rename(self.folder)
        return {"installed":True}
