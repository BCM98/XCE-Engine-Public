"""Native Windows gate for one exact staged or installed XCE bundled runtime.

No installation or downloads. Supply the trusted manifest hash with the precise
application root (the folder containing start.py and runtime/python.exe).
--factory tests only an already-installed, version/hash-verified Factory cache.
"""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from prepare import FLAGS, probe_core

_FACTORY_PROBE = r'''
import importlib.util, json, sys
from pathlib import Path
app=Path(sys.argv[1]).resolve(strict=True)
sys.path[:0] = [str(app/key) for key in (".","src","scripts","core")]
from public_factory import Factory
factory=Factory(app,"Windows-x64")
if not factory.valid:
    raise SystemExit("Verified Factory cache required; set up from Launcher with user consent first")
sys.path.append(str(factory.folder))
from importlib.metadata import distributions
def normal(name): return name.replace("-","_").lower()
selected = dict(r["file"].split("-")[:2] for r in factory.rows)
versions = {normal(d.name):d.version for d in distributions(path=[str(factory.folder)])}
if len(selected) != 5 or {normal(k):v for k,v in selected.items()} != versions:
    raise SystemExit("Factory wheel metadata mismatch")
import numpy as np
import scipy.linalg as la
import cv2
import moderngl
import glcontext
from moderngl import mgl
from glcontext import wgl
for module in (np,la,cv2,moderngl,mgl,glcontext,wgl):
    if not Path(module.__file__).resolve().is_relative_to(factory.folder):
        raise SystemExit("Factory module loaded outside verified Factory cache")
a=np.array([[2.,1.],[1.,2.]])
if (not np.allclose(a @ la.inv(a),np.eye(2))
        or np.allclose(a,np.eye(2))
        or cv2.GaussianBlur(np.full((8,8),17,np.uint8),(3,3),0).sum() != 1088
        or importlib.util.find_spec("pip") is not None):
    raise SystemExit("Factory numeric probe failed")
# OpenGL acceleration/Godot and rendering are deliberately separate gates.
print(json.dumps({"factory":"PASS","versions":versions,"driver":"NOT_TESTED","godot":"NOT_TESTED"}))
'''


def digest(file):
    with file.open("rb") as opened:
        return file_digest(opened,"sha256").hexdigest()


def _safe(path):
    if any(top.is_symlink() or top.is_junction() for top in (path,*path.parents)):
        raise ValueError("linked application path")
    return path


def checked_app(app, manifest_pin):
    # Do not resolve anew before rejecting links and junctions.
    app = _safe(app.absolute())
    if not re.fullmatch("[a-f0-9]{64}", manifest_pin):
        raise ValueError("expected reviewed manifest SHA-256")
    manifest = _safe(app/"manifest.json")
    if digest(manifest) != manifest_pin:
        raise ValueError("app manifest pin mismatch")
    data=json.loads(manifest.read_bytes())
    if (data["target"] != "Windows-x64" or data["channel"] != "preview"
            or set(data["modules"]) != {"CORE","STUDIO","SDK"}):
        raise ValueError("wrong XCE package target")
    pinned=data["files"]
    required={"runtime/python.exe","runtime/python312.dll","runtime/python3.dll",
              "runtime/python312._pth","runtime/Lib/encodings/__init__.py",
              "runtime/vcruntime140.dll","runtime/vcruntime140_1.dll","start.py","public_factory.py"}
    if not required <= pinned.keys() or not any(k.startswith("core/") for k in pinned):
        raise ValueError("app manifest is not for the pinned bundled runtime layout")
    actual={}
    for item in app.rglob("*"):
        if item.is_symlink() or item.is_junction():
            raise ValueError("linked payload member")
        if item.is_dir() or item == manifest:
            continue
        if not item.is_file() or item.stat().st_nlink != 1:
            raise ValueError("invalid payload member")
        actual[item.relative_to(app).as_posix()] = digest(item)
    if actual != pinned:
        raise ValueError("app payload changed")
    pth=app/"runtime"/"python312._pth"
    entries=[line.strip() for line in pth.read_text(encoding="utf8").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    if set(entries) not in ({".","Lib","DLLs"},{".","Lib","DLLs","python312.zip"}) or len(entries)!=len(set(entries)):
        raise ValueError("runtime import paths are not restricted to the bundled standard library")
    if any(k in actual or (app/k).exists() for k in
           ("runtime/python._pth","runtime/pyvenv.cfg","runtime/Lib/site-packages/pip","runtime/Scripts/pip.exe")):
        raise ValueError("unexpected interpreter override or pip")
    return app


def prove(app, manifest_pin, *, factory=False):
    if os.name != "nt":
        raise RuntimeError("Native Windows required; no platform result recorded")
    app=checked_app(app,manifest_pin)
    with tempfile.TemporaryDirectory(prefix="xce-qá-runtime-") as d:
        poison=Path(d)
        for mod in ("json","sitecustomize","usercustomize","PIL","numpy","pydantic"):
            (poison/(mod+".py")).write_text("raise RuntimeError('unexpected external Python path')\n",encoding="utf8")
        env=dict(os.environ,PYTHONPATH=str(poison),PYTHONHOME=str(poison),
                 PYTHONUSERBASE=str(poison),PATH=str(poison),PYTHONNOUSERSITE="0")
        core=probe_core(app,cwd=poison,env=env)
        # Run the production entry path separately, not only the synthetic imports.
        interpreter=app/"runtime"/"python.exe"
        result=subprocess.run([str(interpreter),*FLAGS,str(app/"start.py"),"--help"],
                              cwd=poison,env=env,check=True,timeout=120,
                              stdout=subprocess.PIPE,text=True,encoding="utf-8")
        if "usage:" not in result.stdout:
            raise RuntimeError("XCE private runtime cannot launch the shipped CLI")
        factory_result={"factory":"NOT_TESTED"}
        if factory:
            proc=subprocess.run([str(interpreter),*FLAGS,"-c",_FACTORY_PROBE,str(app)],
                                cwd=poison,env=env,check=True,timeout=120,
                                stdout=subprocess.PIPE,text=True,encoding="utf-8")
            factory_result=json.loads(proc.stdout)
            if factory_result.get("factory") != "PASS":
                raise ValueError("Factory proof did not report success")
    # Full app bytes must stay immutable even after importing native wheels.
    checked_app(app,manifest_pin)
    return {"manifest_sha256":manifest_pin,"poisoned_env_and_cwd":"PASS","shipped_cli":"PASS",
            "core":core,"factory":factory_result}


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app",type=Path,required=True)
    p.add_argument("--sha256",required=True)
    p.add_argument("--factory",action="store_true")
    options=p.parse_args()
    print(json.dumps(prove(options.app,options.sha256,factory=options.factory),indent=2))
