"""Use the Blender already authorized on this host to open a trusted XCE master."""
import json
import os
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

from .platform42 import executable
from .sdk42 import open_master

SCHEMA = "xce.face-review-handoff/1"
FACE_REF = "female-face-ref-01"
FACE_TRIAL = "female-anatomical-study-v1"


def bounded(path, n):
    with path.open("rb") as f:
        data = f.read(n + 1)
    if not 0 < len(data) <= n:
        raise ValueError("invalid XCE face review input size")
    return data


def blender_face_review(master, pin, output, *, blender=None, optics_groom=False):
    if output.exists() or output.is_symlink() or output.suffix.lower() != ".blend" or not output.parent.is_dir():
        raise ValueError("choose a new .blend output with an existing local parent")
    root = Path(__file__).resolve().parents[2]
    adapter = root/"adapters/blender/xce_face_review.py"
    exe = Path(blender) if blender is not None else executable("blender")
    if not exe or not Path(exe).is_file():
        raise ValueError("a compatible local Blender is required; this command will not install it")
    receipt = open_master(master, pin)
    model = receipt["master"]; face = model["source"].get("face_reference")
    if not isinstance(face,dict) or face.get("id") not in (FACE_REF, FACE_TRIAL):
        raise ValueError("XCE master doesn't include a supported female face reference")
    if optics_groom and face["id"] != FACE_TRIAL:
        raise ValueError("Optics and groom require the optional anatomical study master")
    index = bounded(master/"SHA256SUMS", 2 * 1024 * 1024)
    if sha256(index).hexdigest() != pin:
        raise ValueError("XCE inventory changed")
    expected = {name: h for h,name in (line.split("  ",1) for line in index.decode("utf-8").splitlines())}
    qa = bounded(master/"qa.json",4 * 1024 * 1024)
    glb = bounded(master/"master.glb", 64 * 1024 * 1024)
    if sha256(qa).hexdigest() != expected["qa.json"] or sha256(glb).hexdigest() != receipt["sha256"]:
        raise ValueError("XCE master changed during verification")
    sidecar = {"schema":SCHEMA,"glb_sha256":receipt["sha256"],"face_reference":face,
               "rig_bones":len(model["skeleton"]),"animations":model["motion"],
               "parameters":model["parameters"],"measurements":json.loads(qa)["face_target_check"]}
    if optics_groom:
        study = json.loads(qa)["anatomical_study"]
        if study.get("id") != FACE_TRIAL:
            raise ValueError("XCE master lacks the anatomical study evidence")
        sidecar["optics_groom"] = True
    with tempfile.TemporaryDirectory(prefix=".xce-face-review-", dir=output.parent) as work:
        directory=Path(work).resolve()
        draft=directory/"Review.blend"
        snapshot=directory/"master.glb";snapshot.write_bytes(glb)
        data=directory/"report.json";data.write_text(json.dumps(sidecar,ensure_ascii=False),encoding="utf-8")
        args=[str(Path(exe).resolve()),"--background","--factory-startup","--disable-autoexec","--offline-mode",
              "--python-exit-code","3","--python",str(adapter),"--","--glb",str(snapshot),
              "--report",str(data),"--blend",str(draft)]
        for extra in ([],["--verify-only"]):
            out=subprocess.run([*args,*extra],capture_output=True,text=True,timeout=120,check=False)
            lines=[line.removeprefix("XCE_REVIEW ") for line in out.stdout.splitlines()
                   if line.startswith("XCE_REVIEW ")]
            if out.returncode or len(lines)!=1:
                raise ValueError("Blender could not build and verify the face review")
            verified=json.loads(lines[0])
            if verified.get("status")!="PASS" or verified.get("glb_sha256")!=receipt["sha256"]:
                raise ValueError("Blender review doesn't match the XCE master")
        os.link(draft, output)  # publish only a reopened, verified file; never overwrite
    return {**verified,"blend":str(output.resolve()),"reopened":True,"downloads_started":False}
