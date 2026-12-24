"""Offline, licensed-local-only PSHuman adapter; catalog imports are stdlib only."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import socket
import sys

REV = "f2a635126dca3bf0526b4a08723cb84a79b57cab"
REPO = "https://github.com/pengHTYX/PSHuman"
HF_REV = "6de033fdfa01489f5283cc1fc27a3754bff9af90"
HF = "https://huggingface.co/pengHTYX/PSHuman_Unclip_768_6views"
LOCK = "070fb6ecef31e9cf691b37522363d5abc51d03b15f72bb77151c336305d60b56"
SMPL_BUNDLE = "https://hkustconnect-my.sharepoint.com/:u:/g/personal/plibp_connect_ust_hk/EZQphP-2y5BGhEIe8jb03i4BIcqiJ2mUW2JmGC5s0VKOdw?e=qVzBBD"
SMPL = ("smpl_vert_segmentation.json", "models/smplx/SMPLX_NEUTRAL.npz",
        "HPS/pixie_data/pixie_model.tar", "HPS/pixie_data/SMPLX_NEUTRAL_2020.npz",
        "HPS/pixie_data/smplx_extra_joints.yaml", "HPS/pixie_data/SMPLX_to_J14.pkl")
SMPL += tuple("smpl_data/" + n for n in (
    "smpl_verts.npy", "smpl_faces.npy", "smplx_verts.npy", "smplx_faces.npy", "smplx_cmap.npy",
    "smplx_to_smpl.pkl", "eyeball_fid.npy", "fill_mouth_fid.npy", "FLAME_SMPLX_vertex_ids.npy",
    "MANO_SMPLX_vertex_ids.pkl", "FLAME_face_mask_ids.npy", "smplx_vertex_lmkid.npy"))
CACHE = ("torch-cache/hub/checkpoints/resnet50-0676ba61.pth",
         "torch-cache/hub/checkpoints/maskrcnn_resnet50_fpn_coco-bf2d0c1e.pth", "u2net/u2net.onnx")
AUX = tuple("smpl_related/" + r for r in SMPL) + CACHE
REASON = ("Conditional local research adapter; XCE does not ship or install external code/models. "
          "Official diffusion snapshot is pinned; auxiliary SMPL-X/PIXIE weights require individual "
          "rights and an independently trusted local admin manifest. Linux CUDA, >40 GB VRAM, "
          "disconnected disposable runtime and a foreground RGBA PNG are required. GPU inference NOT_TESTED.")


def _lock():
    raw = Path(__file__).with_name("pshuman_diffusion.lock.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != LOCK:
        raise ValueError("PSHuman diffusion lock modified")
    return json.loads(raw)["files"]


def spec():
    public = [dict(path="diffusion/"+n, url=HF+"/resolve/"+HF_REV+"/"+n,
                   license="Model card: CC-BY-4.0; attribute pengHTYX/PSHuman_Unclip_768_6views",
                   approval="exact plan and license acknowledgement", how="verified file only", **r)
              for n,r in _lock().items()]
    return {"id": "pshuman", "label": "PSHuman", "repo_url": REPO, "commit": REV,
        "source": {"url": "https://codeload.github.com/pengHTYX/PSHuman/zip/"+REV,
                   "sha256": "a89eb5ca73d9c0250091dfa2629efe207f75ed57b0d0ba0507a8d98668c6674d",
                   "bytes": 12873009, "allow_download": False, "reason": "Includes third-party restricted SMPL-X software; bring authorized local checkout."},
        "license": {"code": "MIT (top-level only); third-party SMPL-X and individual files have separate terms",
                    "source": REPO+"/blob/"+REV+"/LICENSE.txt", "third_party": REPO+"/blob/"+REV+"/lib/smplx/LICENSE",
                    "commercial": "Not cleared. Adapter restricted to authorized noncommercial research.", "redistribution": False,"commercial_allowed": False},
        "weights": [
         {"name":"PSHuman Unclip 768, 6 views", "url":HF+"/tree/"+HF_REV, "revision":HF_REV,
          "bytes":3953636637, "license":"Model card: CC-BY-4.0 (does not apply to auxiliary models)",
          "approval":"manual attribution and rights review", "how":"Pre-stage 18 pinned runtime files under diffusion/; see pshuman_diffusion.lock.json."},
         {"name":"SMPL-X/PIXIE and correspondence data", "url":SMPL_BUNDLE,
          "license":"Separate SMPL-X, PIXIE, and constituent terms; no publisher checksum for this bundle identified",
          "approval":"Owner authorization for use and trusted local hashes required", "how":"Install authorized files manually under smpl_related/."},
         {"name":"rembg U2Net", "url":"https://github.com/danielgatis/rembg", "license":"Review U2Net model rights separately",
          "approval":"manual; do not auto-fetch", "how":"Pre-stage u2net/u2net.onnx."},
         {"name":"Torchvision ResNet50 and Mask R-CNN", "url":"https://github.com/pytorch/vision/tree/v0.16.0",
          "license":"Review pretrained weights and training-data terms separately from torchvision code",
          "approval":"manual; do not auto-fetch", "how":"Pre-stage Torch Hub checkpoints listed in model_files."}]+public,
        "weights_download_allowed":True,"weights_reason":"Only 18 attributed public diffusion files; restricted body, rembg and torchvision assets remain manual.",
        "allowed_uses":["noncommercial-research"],
        "gpu":{"required":True, "vram_gb":40, "vram_requirement":">40 GB (upstream README, 768px)",
               "runtime":"Linux CUDA 12.1; Python 3.10; torch 2.1.0, torchvision 0.16.0, Kaolin 0.17.0"},
        "mode":"image-to-3d", "ready":True, "status":"CONDITIONAL_LOCAL_RESEARCH_GPU_UNTESTED", "reason":REASON,
        "requires_noncommercial_research":True, "requires_offline_isolation":True, "requires_local_model_trust":True,
        "outputs":["subject.obj"], "upstream_output":"out/subject/result_clr_scale4_subject.obj",
        "model_files":["diffusion/"+s for s in _lock()] + list(AUX) + ["local-aux-trust.json"],
        "quality":"upstream fixed 768px multiview; XCE tier does not claim distinct geometry",
        "gpu_inference_tested":False}


def command(job):
    if job.get("use_case") != "noncommercial-research" or job.get("accept_license") is not True or not job.get("local_model_trust") or job.get("confirm_isolated_runtime") is not True:
        raise ValueError("PSHuman requires explicit research terms, local-model trust, and offline isolation")
    seed=job["seed"]
    if isinstance(seed,bool) or not isinstance(seed,int) or not 0 <= seed <= 2147483647:
        raise ValueError("PSHuman seed must be an integer in 0..2147483647")
    paths=[Path(job[k]) for k in ("python","repo","model","image","output")]
    if not all(p.is_absolute() for p in paths):
        raise ValueError("PSHuman requires explicit absolute local paths")
    return [str(paths[0]), "-I", "-B", str(Path(__file__).resolve()), "run",
            *map(str,paths[1:]),str(seed)]


def _regular(root, name):
    p=root/name
    if not p.is_file() or p.resolve() != p or p.stat().st_size == 0:
        raise ValueError("Missing, empty or linked required asset: "+name)
    return p


def _hash(p):
    h=hashlib.sha256()
    with p.open("rb") as r:
        for b in iter(lambda:r.read(1<<20), b""):
            h.update(b)
    return h.hexdigest()


def _trust_assets(model):
    manifest_path=_regular(model,"local-aux-trust.json")
    if manifest_path.stat().st_size > 32768:
        raise ValueError("Oversized auxiliary trust manifest")
    m=json.loads(manifest_path.read_text("utf-8"))
    if not isinstance(m, dict) or set(m) != {"schema","sha256"} or m["schema"] != "xce-pshuman-local-aux/1" or not isinstance(m["sha256"],dict) or set(m["sha256"]) != set(AUX):
        raise ValueError("Incomplete independent auxiliary trust manifest")
    for n,rule in _lock().items():
        p=_regular(model,"diffusion/"+n)
        if p.stat().st_size != rule["bytes"] or _hash(p) != rule["sha256"]:
            raise ValueError("Official PSHuman snapshot mismatch: "+n)
    for n in AUX:
        p=_regular(model,n)
        if _hash(p) != m["sha256"][n]:
            raise ValueError("Locally trusted auxiliary checksum mismatch: "+n)


def _single_image(image,target):
    from PIL import Image
    if not image.is_file() or image.stat().st_size > 32*1024*1024:
        raise ValueError("Expected local PNG, at most 32 MiB")
    with Image.open(image) as im:
        if im.format != "PNG" or im.mode != "RGBA" or getattr(im,'n_frames',1) != 1 or im.width*im.height > 16777216:
            raise ValueError("Expected single-frame RGBA foreground PNG, <= 16 megapixels")
        im.load()
        a=im.getchannel("A"); b=a.getbbox()
        if not b or min(b[2]-b[0],b[3]-b[1])<2 or a.getextrema()[0] == 255:
            raise ValueError("Transparent background and nonempty foreground silhouette required")
        Image.frombytes("RGBA",im.size,im.tobytes()).save(target,"PNG")


def _validate_obj(p):
    if not p.is_file() or p.is_symlink() or p.stat().st_size > 768*1024*1024:
        raise ValueError("Missing or oversized upstream vertex-colored OBJ")
    verts=faces=colors=max_index=normals=max_normal=0
    with p.open("rb") as f:
        while line:=f.readline(65537):
            if len(line)>65536: raise ValueError("OBJ line too long")
            row=line.split()
            if not row or row[0].startswith(b"#"): continue
            if row[0]==b"v":
                if len(row)!=7 or not all(math.isfinite(float(i)) for i in row[1:]) or not all(0<=float(i)<=1 for i in row[4:7]):
                    raise ValueError("Expected finite XYZ and RGB in vertex-colored OBJ")
                verts+=1;colors+=1
            elif row[0]==b"vn":
                if len(row)!=4 or not all(math.isfinite(float(i)) for i in row[1:]):
                    raise ValueError("Invalid OBJ normal")
                normals+=1
            elif row[0]==b"f":
                if len(row)!=4:
                    raise ValueError("Invalid OBJ triangle")
                indices=[]
                for i in row[1:]:
                    pair=i.split(b"//")
                    if len(pair) not in (1,2) or any(not q.isdigit() or not 0<int(q)<=10000000 for q in pair):
                        raise ValueError("Expected positive vertex or vertex//normal indices")
                    indices.append(int(pair[0]))
                    if len(pair)==2: max_normal=max(max_normal,int(pair[1]))
                if len(set(indices))!=3: raise ValueError("Invalid degenerate OBJ triangle")
                max_index=max(max_index,*indices);faces+=1
            elif row[0] not in {b"o",b"g",b"s"}:
                raise ValueError("Unsupported record or external reference in OBJ")
    if not faces or verts<3 or max_index>verts or max_normal>normals or colors!=verts:
        raise ValueError("No valid colored mesh in expected OBJ")
    return {"vertices":verts,"faces":faces}


def validate_output(path):
    return _validate_obj(Path(path))


def _argv(seed):
    return ["inference.py","--config","configs/inference-768-6view.yaml","pretrained_model_name_or_path=xce-ps-diffusion",
            "validation_dataset.crop_size=740","with_smpl=false","validation_dataset.root_dir=xce-ps-input",
            "seed="+str(seed),"num_views=7","save_mode=rgb","dataloader_num_workers=0",
            "recon_opt.res_path=xce-ps-results"]


def _run(repo,model,image,out,seed):
    # The parent runner separately validates source, forces explicit consent and an authorized use case.
    # Reject connected runtimes rather than trusting offline env vars alone; still require OS-level isolation.
    if sys.platform != "linux" or any(n!="lo" for _,n in socket.if_nameindex()):
        raise ValueError("Run in a network-disconnected Linux GPU sandbox (loopback only)")
    if not (repo.is_dir() and model.is_dir() and out.is_dir()) or any(p.resolve()!=p for p in (repo,model,out,image)):
        raise ValueError("Expected canonical fresh private staging paths without symbolic links")
    if any(a==b or a in b.parents or b in a.parents for a,b in [(repo,model),(model,out)]) or repo==out:
        raise ValueError("Model store must be separate from fresh working directories")
    for n in ("inference.py","reconstruct.py","configs/inference-768-6view.yaml"):
        _regular(repo,n)
    if any((repo/n).exists() for n in ("smpl_related","xce-ps-input","xce-ps-results","xce-ps-diffusion","xce-ps-cache")) or (out/"subject.obj").exists():
        raise ValueError("PSHuman staging directories and output must be new")
    import torch
    if not torch.cuda.is_available() or torch.cuda.get_device_properties(0).total_memory <= 40_000_000_000:
        raise ValueError("PSHuman requires a GPU with more than 40 GB VRAM for the 768px model")
    _trust_assets(model)
    # Copy only named, verified assets; no symlinks, .py files or user-supplied configs on the import path.
    for n in _lock():
        dest=repo/"xce-ps-diffusion"/n; dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(_regular(model,"diffusion/"+n),dest)
    for n in AUX:
        dest=repo/n if n.startswith("smpl_related/") else repo/"xce-ps-cache"/n
        dest.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(_regular(model,n),dest)
    (repo/"xce-ps-input").mkdir()
    _single_image(image,repo/"xce-ps-input"/"subject.png")
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",DIFFUSERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1",TORCH_HOME=str(repo/"xce-ps-cache"/"torch-cache"),
                      U2NET_HOME=str(repo/"xce-ps-cache"/"u2net"))
    # Execute the verified copy in its own worker interpreter and cwd, never from the user's original checkout.
    import runpy
    os.chdir(repo); sys.path.insert(0,str(repo)); sys.argv=_argv(seed)
    runpy.run_path(str(repo/"inference.py"),run_name="__main__")
    source=_regular(repo,"xce-ps-results/subject/result_clr_scale4_subject.obj")
    dims=_validate_obj(source)
    with source.open("rb") as fin,(out/"subject.obj").open("xb") as fout: shutil.copyfileobj(fin,fout)
    return dims


if __name__=="__main__":
    if len(sys.argv)!=7 or sys.argv[1]!="run":
        sys.exit("Private worker. Use the XCE registry and its isolated-run consent.")
    try:
        n=int(sys.argv[6])
        if not 0<=n<=2147483647: raise ValueError("Invalid seed")
        print(json.dumps(_run(*(Path(p) for p in sys.argv[2:6]),n)))
    except (RuntimeError,OSError,ValueError,KeyError,ImportError) as err:
        sys.exit("PSHuman blocked: "+str(err))
