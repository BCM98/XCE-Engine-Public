"""XCE Windows x64 vendor-locked, per-user ZIP staging. No external execution or PATH writes."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import platform
import re
import stat
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

PINS = {
 "godot": {
  "version":"4.7.2","file":"Godot_v4.7.2-stable_win64.exe.zip","member":"Godot_v4.7.2-stable_win64.exe",
  "bytes":86013866,"max_unpacked":620_000_000,
  "url":"https://github.com/godotengine/godot-builds/releases/download/4.7.2-stable/Godot_v4.7.2-stable_win64.exe.zip",
  "sha256":"731980f9608d61333e5baf54a2ef17210acc7a538446c0cb9969f002aca1e953",
  "sha512":"83decd58fdf67b9d657958a1ae6bf1929c20785315a81effe245874cdc57acb709bf868e00778a96984338c1b29dafdb453c6847747694621c6ecf5da2259993",
  "source":"https://api.github.com/repos/godotengine/godot-builds/releases/tags/4.7.2-stable",
  "checksum_source":"https://github.com/godotengine/godot-builds/releases/download/4.7.2-stable/SHA512-SUMS.txt",
  "redirect_hosts":["release-assets.githubusercontent.com"],"required_for":["factory","studio_rebuild"]
 },
 "blender": {
  "version":"5.3.1","file":"blender-5.3.1-windows-x64.zip","member":"blender.exe",
  "bytes":425321584,"max_unpacked":1_800_000_000,
  "url":"https://download.blender.org/release/Blender5.3/blender-5.3.1-windows-x64.zip",
  "sha256":"7545c1e6e505297e8ba63d2cd6939daeba6c90c91946a8f6b7ef741e334b8005",
  "source":"https://download.blender.org/release/Blender5.3/blender-5.3.1.sha256",
  "checksum_source":"https://download.blender.org/release/Blender5.3/blender-5.3.1.sha256",
  "redirect_hosts":[],"required_for":["optional_authoring","optional_mpfb_rig"]
 }
}
REPORT={"node":"DEV_ONLY","three":"BUNDLED_PINNED_OFFLINE","ast":"SEPARATE_NO_AUTO_INSTALL",
        "python":"BUNDLED_SETUP","external_ai":"NOT_A_DEPENDENCY_MANUAL_AUTHORIZATION",
        "driver":"CHECK_ONLY_DO_NOT_UPDATE_AUTOMATICALLY","authenticode":"NOT_RUN"}

def linked(p: Path) -> bool:
 try:
  st=p.lstat()
 except FileNotFoundError:
  return False
 return stat.S_ISLNK(st.st_mode) or bool(getattr(st,"st_file_attributes",0)&0x400)

def safe_ancestry(p: Path) -> None:
 if not p.is_absolute() or p.resolve()!=p or any(linked(a) for a in (p,*p.parents)):
  raise ValueError("Linked/redirected local path refused")

def permit(url: str, pin: dict, redirected: bool=False) -> None:
 u=urllib.parse.urlsplit(url)
 if u.scheme!="https" or u.username or u.password or u.port not in (None,443) or u.fragment:
  raise ValueError("Only credentialless HTTPS allowed")
 if url == pin["url"]:
  return
 if not redirected or u.hostname not in pin["redirect_hosts"] or not u.path.startswith("/github-production-release-asset-"):
  raise ValueError("Redirect is not an allowed vendor release asset")

class VendorRedirect(urllib.request.HTTPRedirectHandler):
 max_redirections=4
 def __init__(self,pin):
  super().__init__(); self.pin=pin
 def redirect_request(self, req, fp, code, msg, headers, newurl):
  permit(newurl,self.pin,redirected=True)
  return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(pin: dict, dest: Path) -> None:
 permit(pin["url"],pin)
 req=urllib.request.Request(pin["url"],headers={"User-Agent":"XCE-ToolBootstrap/1.0",
                                                "Accept-Encoding":"identity",
                                                "Accept":"application/octet-stream"})
 op=urllib.request.build_opener(VendorRedirect(pin))
 with op.open(req,timeout=45) as stream, dest.open('xb') as target:
  permit(stream.geturl(),pin,redirected=True)
  if stream.status!=200 or stream.headers.get("Content-Encoding","identity").lower()!="identity":
   raise ValueError("Unexpected vendor response")
  total=0
  while data:=stream.read(1<<20):
   total+=len(data)
   if total>pin["bytes"]:
    raise ValueError("Vendor archive exceeded the pinned length")
   target.write(data)
  if total!=pin["bytes"]:
   raise ValueError("Partial or unexpected vendor response")

def digests(path: Path, pin: dict) -> None:
 algorithms=[k for k in ("sha256","sha512") if k in pin]
 hashes={a:hashlib.new(a) for a in algorithms};count=0
 with path.open("rb") as f:
  while b:=f.read(1<<20):
   count+=len(b)
   if count>pin["bytes"]:raise ValueError("Archive exceeds pinned length")
   for h in hashes.values():h.update(b)
 if count!=pin["bytes"] or any(not hmac.compare_digest(h.hexdigest(),pin[a]) for a,h in hashes.items()):
  raise ValueError("Archive size/checksum does not match the official release")

DEVICE=re.compile(r'^(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$)$',re.I)
def zip_path(info: zipfile.ZipInfo) -> tuple[str,...]:
 s=info.orig_filename
 if len(s)>210 or not s or s.startswith("/") or "\\" in s or any(ord(c)<32 or c in '<>:"|?*' for c in s):
  raise ValueError("Invalid archive path")
 parts=s.removesuffix("/").split("/")
 if any(not p or p in (".","..") or p.endswith((" ",".")) or DEVICE.match(p.split(".",1)[0]) for p in parts):
  raise ValueError("Unsafe or reserved archive path segment")
 ftype=stat.S_IFMT(info.external_attr>>16)
 if ftype not in (0,stat.S_IFDIR,stat.S_IFREG) or info.external_attr & 0x400 or info.flag_bits&1:
  raise ValueError("Linked/special/encrypted ZIP member refused")
 if info.is_dir() and info.file_size:
  raise ValueError("Invalid archive directory")
 return tuple(parts)

def extract(path: Path, dest: Path, pin: dict) -> tuple[str,...]:
 """Caller verifies full archive digest. This function never executes it."""
 with zipfile.ZipFile(path) as z:
  infos=z.infolist()
  if not 1<=len(infos)<=24000 or sum(i.file_size for i in infos)>pin["max_unpacked"]:
   raise ValueError("Unexpected archive expansion")
  inventory={}; planned=[]; command=[]
  for i in infos:
   parts=zip_path(i);norm=tuple(e.casefold() for e in parts)
   if norm in inventory:
    raise ValueError("Duplicate/case-colliding archive path")
   inventory[norm]=i.is_dir()
   planned.append((i,parts))
   if not i.is_dir() and parts[-1].casefold()==pin["member"].casefold():
    command.append(parts)
  if len(command)!=1:
   raise ValueError("Expected single vendor executable was not found")
  for norm in inventory:
   if any(inventory.get(norm[:n]) is False for n in range(1,len(norm))):
    raise ValueError("File/directory path collision")
  for info,parts in planned:
   dst=dest.joinpath(*parts)
   if info.is_dir():
    dst.mkdir(parents=True,exist_ok=True);continue
   dst.parent.mkdir(parents=True,exist_ok=True)
   with z.open(info) as f,dst.open("xb") as o:
    count=0
    while data:=f.read(1<<20):
     count+=len(data)
     if count>info.file_size:raise ValueError("Archive member expanded unexpectedly")
     o.write(data)
    if count!=info.file_size:raise ValueError("Truncated archive member")
  return command[0]

def is_pe_x64(p: Path) -> bool:
 with p.open("rb") as f:
  if f.read(2)!=b"MZ":return False
  f.seek(60)
  q=int.from_bytes(f.read(4),"little")
  if not 64<=q<=1<<20:return False
  f.seek(q)
  return f.read(6)==b"PE\x00\x00\x64\x86"

def prepare(args):
 if os.name!="nt" or platform.machine().lower() not in ("amd64","x86_64"):
  raise ValueError("Portable tool installation supported only on Windows x64")
 pin=PINS[args.tool]
 if args.accept != f'{args.tool}:{pin["version"]}':
  raise ValueError("Explicit per-tool user consent is required")
 app=Path(os.environ.get("LOCALAPPDATA",""))
 safe_ancestry(app)
 if not app.is_relative_to(Path.home()):
  raise ValueError("Local application data is outside the current user profile")
 dest=app/"XCE"/"Tools"/args.tool/pin["version"]
 safe_ancestry(dest)
 if dest.exists():
  raise ValueError("Existing version is never overwritten")
 dest.parent.mkdir(parents=True,exist_ok=True)
 if args.archive:
  source=Path(os.path.abspath(args.archive))
  safe_ancestry(source)
  if not source.is_file():
   raise ValueError("Existing vendor ZIP required")
 with tempfile.TemporaryDirectory(prefix="xce-tool-",dir=dest.parent) as tmp:
  t=Path(tmp); staging=t/"tree";staging.mkdir()
  local_archive=t/"vendor.zip"
  if args.archive:
   with source.open("rb") as inp,local_archive.open("xb") as out:
    count=0
    while data:=inp.read(1<<20):
     count+=len(data)
     if count>pin["bytes"]:raise ValueError("Local archive exceeds pinned size")
     out.write(data)
  else:
   fetch(pin, local_archive)
  digests(local_archive,pin)
  member=extract(local_archive,staging,pin)
  if not is_pe_x64(staging.joinpath(*member)):
   raise ValueError("Vendor binary is not Windows x64 PE")
  with staging.joinpath(*member).open("rb") as f:
   exe_pin=hashlib.file_digest(f,"sha256").hexdigest()
  receipt={"tool":args.tool,"pinnedVersion":pin["version"],"archiveSha256":pin["sha256"],
           "releaseSource":pin["source"],"exeRelative":"/".join(member),"exeSha256":exe_pin,
           "runGate":"NOT_RUN","authenticode":"NOT_RUN","enabled":False}
  with (staging/"XCE-tool-receipt.json").open("x",encoding="utf-8") as f:
   json.dump(receipt,f,indent=2)
  safe_ancestry(dest)
  os.rename(staging,dest) # on Windows fails if destination now exists; never replace
 return {**receipt, "path":str(dest.joinpath(*member)), "status":"STAGED_VERIFIED_NOT_ACTIVATED"}

def main():
 p=argparse.ArgumentParser(description=__doc__)
 sp=p.add_subparsers(dest="action",required=True)
 sp.add_parser("manifest")
 t=sp.add_parser("stage"); t.add_argument("tool",choices=PINS); t.add_argument("--accept",required=True)
 z=t.add_mutually_exclusive_group(required=True); z.add_argument("--archive"); z.add_argument("--download",action="store_true")
 a=p.parse_args()
 try:
  print(json.dumps({"pins":PINS,"roles":REPORT} if a.action=="manifest" else prepare(a),indent=2))
 except (OSError,ValueError,zipfile.BadZipFile) as e:
  print(json.dumps({"error":str(e),"enabled":False}),file=sys.stderr)
  return 1
 return 0

if __name__=="__main__":raise SystemExit(main())
