"""Owner-controlled, workflow-specific external tool status and portable opt-in."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from manage import safe, save
from vendor_bootstrap import PINS, REPORT, is_pe_x64, prepare, safe_ancestry


class Tools:
    def __init__(self, root, home, cli):
        self.root, self.home, self.cli = root, home, cli
        self.config = safe(home / "XCE-tools.json")
        self.requests = {}
        self.probes = {}
        self.gl = None

    def link_paths(self):
        if not self.config.is_file():
            return {}
        value = json.loads(safe(self.config).read_bytes())
        if not isinstance(value, dict):
            raise ValueError("invalid local tool configuration")
        return value

    def environment(self):
        overrides = {}
        for tool, row in self.link_paths().items():
            if tool not in PINS or not isinstance(row, dict):
                continue
            f = safe(Path(row["path"]))
            if self.fingerprint(f) == row["sha256"]:
                overrides["XCE_" + tool.upper() + "_PATH"] = str(f)
        env={**os.environ, **overrides}
        # The tool that passed preflight in a standard install location must be
        # the same executable the local Factory actually starts.
        for tool in PINS:
            key="XCE_" + tool.upper() + "_PATH"
            if not env.get(key) and not shutil.which(tool):
                candidate=self.standard(tool)
                if candidate and self.probe(tool,candidate)["state"]=="present":
                    env[key]=str(candidate)
        return env

    @staticmethod
    def standard(tool):
        if os.name!="nt":
            return None
        root=Path(os.getenv("ProgramFiles", r"C:\Program Files"))
        if tool=="blender":
            # Recognize compatible editions in the standard vendor directory,
            # not just the version selected for optional portable installs.
            vendor=safe(root/"Blender Foundation")
            if not vendor.is_dir():
                return None
            choices=[]
            for directory in vendor.glob("Blender *"):
                version=re.fullmatch(r"Blender (\d{1,2})\.(\d{1,2})",directory.name)
                if not version:
                    continue
                major_minor=tuple(int(n) for n in version.groups())
                if (4,3)<=major_minor<(6,0):
                    try:
                        candidate=safe(directory/"blender.exe")
                    except ValueError:
                        continue
                    if candidate.is_file():
                        choices.append((major_minor,candidate.resolve()))
            return max(choices)[1] if choices else None
        candidate=safe(root/"Godot/Godot_v4.7.2-stable_win64.exe")
        return candidate.resolve() if candidate.is_file() else None

    @staticmethod
    def fingerprint(path):
        path=safe(path)
        if not path.is_file():
            return None
        with path.open("rb") as f:
            return hashlib.file_digest(f,"sha256").hexdigest()

    def locate(self, tool):
        linked = self.environment().get("XCE_" + tool.upper() + "_PATH")
        if linked:
            return safe(Path(linked)).resolve()
        command = shutil.which(tool)
        if not command and os.name=="nt":
            rel = ("Blender Foundation/Blender 5.3/blender.exe" if tool=="blender" else
                   "Godot/Godot_v4.7.2-stable_win64.exe")
            p = Path(os.getenv("ProgramFiles", r"C:\Program Files")) / rel
            command = str(p) if p.is_file() else None
        return Path(command).resolve() if command else None

    def probe(self, tool, path):
        if path is None or not path.is_file():
            return {"state":"missing"}
        token=(tool,str(path),path.stat().st_mtime_ns,path.stat().st_size)
        if token not in self.probes:
            if os.name == "nt" and not is_pe_x64(path):
                return {"state":"wrong_arch","path":str(path)}
            try:
                value = subprocess.check_output([str(path),"--version"],timeout=10,
                           stderr=subprocess.STDOUT,text=True,encoding="utf8",errors="replace")
                m = re.search(r"(?m)^\s*(?:Blender\s+)?(\d+\.\d+\.\d+)",value)
                if not m:
                    raise ValueError("tool version snapshot unavailable")
                version=m.group(1)
                parts=tuple(int(x) for x in version.split("."))
                ok=((4,7,0)<=parts<(5,0,0)) if tool=="godot" else ((4,3,0)<=parts<(6,0,0))
                self.probes[token]={"state":"present" if ok else "incompatible",
                     "path":str(path),"version":version,"architecture":platform.machine(),
                     "detected":True,"source":"local detection; version handshake only"}
            except (OSError,ValueError,subprocess.SubprocessError):
                self.probes[token]={"state":"failed_probe","path":str(path)}
        return self.probes[token].copy()

    def graphics(self):
        if self.gl is None or time.monotonic()-self.gl[0]>180:
            code=("import json,sys;"
                  "sys.path[:0]=[sys.argv[1]+'/'+x for x in ('src','scripts','core','factory')];"
                  "from flow_g02 import renderer_signature;"
                  "print(json.dumps(renderer_signature()))")
            try:
                proc=subprocess.check_output([sys.executable,"-I","-B","-c",code,str(self.root)],
                  timeout=18,env=self.environment(),stderr=subprocess.DEVNULL)
                result={"state":"present","actual":json.loads(proc)}
            except (OSError,ValueError,subprocess.SubprocessError):
                result={"state":"unavailable"}
            self.gl=(time.monotonic(),result)
        return self.gl[1]

    def status(self, workflow):
        if workflow not in ("character","factory","authoring"):
            raise ValueError("unknown workflow")
        now=time.monotonic()
        self.requests={k:v for k,v in self.requests.items() if v[1]>now}
        if len(self.requests)>30:
            self.requests.clear()
        result={}
        enabled=os.name=="nt" and platform.machine().lower() in ("amd64","x86_64")
        for key,pin in PINS.items():
            found=self.probe(key,self.locate(key))
            plan=None
            if enabled and found["state"] in ("missing","wrong_arch","failed_probe","incompatible"):
                plan=secrets.token_urlsafe(24)
                self.requests[plan]=(key,now+300,pin["version"],pin["sha256"])
            result[key]={**found,"tool":key,"pinned_version":pin["version"],"bytes":pin["bytes"],
                         "url":pin["url"],"sha256":pin["sha256"],"plan":plan,
                         "required":key==("blender" if workflow=="authoring" else "godot")}
        gl=self.graphics() if workflow!="authoring" else {"state":"not_required"}
        required="blender" if workflow=="authoring" else "godot"
        ok=result[required]["state"]=="present" and gl["state"] in ("present","not_required")
        return {"tools":result,"opengl":gl,"workflow":workflow,"ready":ok,
                "external_agent_authorized":False,"roles":REPORT}

    def install(self, payload):
        if not isinstance(payload,dict) or set(payload)!={"tool","plan","consent"} or payload["consent"] is not True:
            raise PermissionError("explicit scoped user consent required")
        tool,plan=payload["tool"],payload["plan"]
        if not isinstance(tool,str) or not isinstance(plan,str) or tool not in PINS or len(plan)>80:
            raise ValueError("invalid install plan")
        found=self.requests.pop(plan,None)
        pin=PINS[tool]
        if not found or found[0]!=tool or found[1]<=time.monotonic() or found[2:]!=(pin["version"],pin["sha256"]):
            raise PermissionError("install plan missing, expired or changed")
        if self.probe(tool,self.locate(tool))["state"]=="present":
            return {"state":"already_present"}
        result=prepare(SimpleNamespace(tool=tool,accept=tool+":"+pin["version"],archive=None,download=True))
        path=Path(result["path"])
        safe_ancestry(path)
        if self.fingerprint(path)!=result["exeSha256"]:
            raise ValueError("staged executable changed")
        observed=self.probe(tool,path)
        if observed["state"]!="present" or observed["version"]!=pin["version"]:
            raise ValueError("pinned executable handshake failed")
        links=self.link_paths()
        links[tool]={"path":str(path),"sha256":result["exeSha256"],"version":pin["version"]}
        save(self.config,links)
        self.gl=None
        return {"state":"linked","tool":tool,"version":observed["version"],
                "ready":self.status("authoring" if tool=="blender" else "factory")["ready"]}
