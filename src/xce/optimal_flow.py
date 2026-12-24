"""Opt-in six-goal workflow coordinator, using only known XCE entry points.

Planning is local/read-only, does not download, run a provider or accept terms.
One geometry producer per plan; original inputs are immutable, outputs never
overwritten. Resource estimates are advisory unless a backend has a real gate.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "xce.optimal-flow-plan/1"
GOALS = {
    "2d": ("Xử lý 2D", "Chuẩn hóa, tách nền hoặc tách lớp có nhãn."),
    "sprite": ("Sprite 2D / 2.5D", "Xuất sprite từ master/preset phù hợp."),
    "image3d": ("Ảnh → vật thể 3D", "Chọn một bộ tái dựng ảnh sang lưới hoặc PBR."),
    "character3d": ("Nhân vật 3D", "Tạo cấu trúc nhân vật từ recipe hoặc nguồn đúng loại."),
    "edit3d": ("Chỉnh 3D có sẵn", "Giữ master; chọn nhánh chỉnh hoặc bàn giao rõ ràng."),
    "rig-animation": ("Rig và hoạt ảnh", "Tạo rig theo preset hoặc kiểm chứng rig đã có."),
}
# Each route has one owner and explicit input/output semantics.
# No user-supplied shell, argv, import or network URL can become executable.
ROUTES = {}
def _route(id, goals, title, backend, inputs, output, *, gpu=False, minimum=None, scope="", family="native"):
    ROUTES[id] = dict(id=id,title=title, label=title, goals=goals,backend=backend,inputs=inputs,
                      input=inputs,output=output,outputs=[output],gpu=gpu,minimum_vram_gb=minimum,
                      scope=scope,family=family)
for rid, title, inputs in (
    ("2d-normalize","Chuẩn hóa ảnh",["image"]),("2d-cutout","Tách nền được xác định",["image"]),
    ("2d-visible-layers","Tách lớp nhìn thấy",["image","labels"]),
    ("2d-module-masks","Tách module theo nhãn",["image","labels"])):
    _route(rid,["2d"],title,"XCE 2D",inputs,"PNG / receipt",family="2d")
_route("sprite-master",["sprite"],"Sprite từ master đã kiểm","XCE Character40",["source","pin"],"sprite ZIP",family="2d")
_route("sprite-factory",["sprite"],"Sprite từ preset Factory","XCE Factory",["preset"],"sprite ZIP",family="2d")
for rid,title,inp,output,minimum,gpu in (
    ("triposr","TripoSR",["image"],"static GLB",6,False),
    ("triposg","TripoSG",["image"],"static GLB",8,True),
    ("trellis2","TRELLIS.2",["image"],"PBR GLB",24,True),
    ("pixal3d","Pixal3D",["image"],"PBR GLB",None,True),
    ("pixal3d-mv","Pixal3D nhiều góc",["views"],"PBR GLB",None,True),
    ("charactergen","CharacterGen bốn góc",["image","views"],"static GLB",None,True),
    ("pshuman","PSHuman",["image"],"OBJ màu đỉnh",41,True),
    ("supratex","SUPRA-Tex",["image"],"PBR GLB",24,True),
    ("anigen","AniGen",["image"],"rigged GLB",18,True)):
    g=["image3d"] if rid in {"triposr","triposg","trellis2","pixal3d","pixal3d-mv","supratex"} else ["character3d"]
    if rid in {"triposr","triposg","anigen"}:g+=["character3d"] if "character3d" not in g else ["rig-animation"]
    _route(rid,g,title,rid,inp,output,gpu=gpu,minimum=minimum,
           family="primary" if rid in {"trellis2","pixal3d","pixal3d-mv"} else "extra",
           scope="Không đảm bảo giống ảnh; không tự động đổi model hoặc ghép đầu ra.")
_route("humannova",["character3d"],"HumanNOVA (tham khảo)","HumanNOVA",["image"],"none",gpu=True,family="blocked",scope="Chưa có tuyến suy luận được phép và xác minh.")
_route("native-person-v10",["character3d"],"Nhân vật tham số V10","XCE HM08",["recipe"],"static GLB",scope="Recipe đúng family; không suy từ ảnh.")
_route("gnm-mesh",["character3d"],"Dựng từ recipe GNM","GNM",["recipe","model"],"GLB",scope="Hệ số và NPZ đúng variant; CPU.")
_route("anime-character",["character3d"],"Đầu / bán thân Anime","Anime Character Studio",["recipe","cache"],"GLB",scope="Không phải tự dựng full body từ ảnh.")
_route("humanoit-handoff",["character3d","edit3d","rig-animation"],"Nhận GLB Humanoit có quyền","Humanoit handoff",["mesh"],"GLB",scope="Không khởi chạy hoặc phân phối editor/assets riêng.")
_route("humanoit-period-fit",["character3d","edit3d"],"Trang phục R16 cho Humanoit","XCE Period Fit",["mesh","r16"],"static costume GLB",scope="Chỉ exact 2 GLB đã đăng ký; trang phục tĩnh.")
_route("blender-review",["edit3d"],"Duyệt/chỉnh GLB trong Blender","Blender",["mesh"],"BLEND + review PNG",scope="Tạo cảnh để nghệ sĩ chỉnh; không tự sửa hình học.")
_route("hi3d",["edit3d"],"Hi3D chỉnh hình học","Hi3D",["mesh","image"],"geometry-only GLB",gpu=True,family="extra",
       scope="Chỉ xuất dẫn xuất hình học, mất rig/texture cũ; giữ nguyên nguồn.")
_route("factory-rig",["rig-animation","character3d"],"Factory preset rig / animation","XCE Factory",["preset"],"engine master / GLB",scope="Rig trên preset tương thích, không auto-rig GLB bất kỳ.")
_route("animation-review",["rig-animation"],"Kiểm tra hoạt ảnh đã có","XCE Animation Review",["mesh"],"review receipt",scope="Chỉ kiểm track/rig đã có; không sinh hoạt ảnh mới.")

_REQUIRED_CODE = {
    "native-person-v10": ("src/xce/cli.py","src/xce/workshop_native_sample_v10.py","recipes/workshop-character-v10/rebuild.lock.json"),
    "gnm-mesh": ("scripts/xce_gnm_workflow.py","extensions/gnm-xce/xce_gnm_recipe.py"),
    "anime-character": ("scripts/xce_character_workflows.py","extensions/character-tools/xce_anime_studio_pipeline.py"),
    "humanoit-handoff": ("scripts/xce_humanoit.py","extensions/humanoit-xce/xce_humanoit_bridge.py"),
    "humanoit-period-fit": ("scripts/xce_humanoit.py","extensions/humanoit-xce/xce_humanoit_period_entry.py","src/xce/humanoit_period_fit.py","src/xce/humanoit_surface.py"),
    "blender-review": ("XCE.py","extensions/character-tools/xce_blender_review.py"),
    "factory-rig": ("src/xce/cli.py","scripts/flow_g02.py","scripts/premium41/master.py"),
    "animation-review": ("src/xce/cli.py","src/xce/animation_review.py"),
    "sprite-master": ("src/xce/optimal_flow_2d.py","scripts/export_views41.py","scripts/premium41/master.py"),
    "sprite-factory": ("src/xce/optimal_flow_2d.py","scripts/flow_g02.py","scripts/premium41/master.py"),
}
def _required(rid):
    rt=ROUTES[rid]
    if rt["family"]=="extra":return ("scripts/xce_image3d_extra.py","extensions/image3d-extra/xce_extra_catalog.py","extensions/image3d-extra/xce_extra_runner.py")
    if rt["family"]=="primary":return ("src/xce/cli.py","src/xce/image3d_bridge.py","src/xce/image3d_tools.py")
    if rid in _REQUIRED_CODE:return _REQUIRED_CODE[rid]
    if rt["family"]=="2d":return ("src/xce/optimal_flow_2d.py","src/xce/cli.py","src/xce/image.py")
    return ()
def _available(rid):
    if rid in {"factory-rig","sprite-factory","sprite-master"} and (ROOT/"public_factory.py").is_file():
        try:
            from public_factory import Factory
            if not Factory(ROOT,json.loads((ROOT/"manifest.json").read_bytes())["target"]).valid:return False
        except (ValueError,RuntimeError,OSError,KeyError,ImportError):return False
    return ROUTES[rid]["family"]!="blocked" and all((ROOT/p).is_file() and not (ROOT/p).is_symlink() for p in _required(rid))

TERMS={"personal","noncommercial-research","commercial"}
RESEARCH={"pshuman","anigen","supratex"}
def _private_fit_pins():
    # Private opt-in module is intentionally not part of a public distribution.
    if not _available("humanoit-period-fit"):raise ValueError("Registered private fitting route unavailable.")
    import ast
    p=ROOT/"extensions/humanoit-xce/xce_humanoit_period_entry.py"
    vals={}
    for node in ast.parse(p.read_text(encoding="utf8")).body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and target.id in {"SOURCE_R16","NATIVE_HOST"}:
                    vals[target.id]=ast.literal_eval(node.value)
    if set(vals)!={"SOURCE_R16","NATIVE_HOST"} or any(not re.fullmatch(r"[0-9a-f]{64}",v) for v in vals.values()):raise ValueError("Private registration unavailable.")
    return vals["SOURCE_R16"],vals["NATIVE_HOST"]
FILE_KEYS={"image","mesh","r16","recipe","mask","labels","project","source_archive","views","animation_preset","edit","proportions","reference","config"}
DIR_KEYS={"repo","cache","models","handoff_dir"}
ALLOWED=FILE_KEYS|DIR_KEYS|{"output","origin","license","route","hardware","quality","tier","seed","device","use_case","accept_license","trust_local_models","confirm_isolated_runtime","prepared","allow_loss","same_object","model","python","blender","source","preset","pin","key","outfit","count","size","aux","rig_bones","deliverable","require_loop","accept_asset_terms","preprocess","review"}
BOOLEANS={"accept_license","trust_local_models","confirm_isolated_runtime","prepared","allow_loss","same_object","accept_asset_terms","review"}

def catalog():
    return {"schema":"xce.optimal-flow-catalog/1","goals":[{"id":k,"label":label,"title":label,"description":desc,
            "routes":[dict(v,entrypoint_available=_available(v["id"])) for v in ROUTES.values() if k in v["goals"] and (v["id"]!="humanoit-period-fit" or _available(v["id"]))]} for k,(label,desc) in GOALS.items()],
            "policy":"Chỉ chọn một backend; không tải, không thay nguồn; thông số phần cứng là điều kiện dự kiến."}

def _canon(x):
    return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
def _sha(path):
    with Path(path).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def _path(x,kind=None):
    if not isinstance(x,str) or not x.strip() or len(x)>4096 or "\x00" in x or "://" in x or x.startswith(("//","\\\\")):
        raise ValueError("Chọn đường dẫn cục bộ, không URL/UNC.")
    p=Path(x).expanduser().absolute()
    if ".." in p.parts or any(q.is_symlink() or getattr(q,"is_junction",lambda:False)() for q in (p,*p.parents)):
        raise ValueError("Không dùng symlink/junction hoặc đường dẫn traversal.")
    if kind=="file" and not p.is_file():raise ValueError("Thiếu tệp đầu vào: "+str(p))
    if kind=="dir" and not p.is_dir():raise ValueError("Thiếu thư mục: "+str(p))
    return p
def _input(path):
    p=_path(path,"file");sz=p.stat().st_size
    if not 0<sz<=512*1024**2:raise ValueError("Chọn tệp đầu vào ≤512 MiB.")
    return {"path":str(p),"bytes":sz,"sha256":_sha(p)}
def _hardware(x):
    if x is None:x={}
    if not isinstance(x,dict) or set(x)-{"ram_gb","vram_gb","cuda","platform","compute_capability","cpu_threads"}:raise ValueError("Thông số phần cứng không hợp lệ.")
    h=dict(x);h.setdefault("platform",platform.system().lower())
    if h["platform"] not in ("linux","windows","darwin","macos"):raise ValueError("OS không hợp lệ.")
    for key in ("ram_gb","vram_gb","compute_capability"):
        if key in h and (type(h[key]) not in (int,float) or not math.isfinite(h[key]) or not 0<=h[key]<=8192):raise ValueError("Số bộ nhớ/CC không hợp lệ.")
    if "cuda" in h and type(h["cuda"]) is not bool:raise ValueError("CUDA phải là boolean.")
    if "cpu_threads" in h and (type(h["cpu_threads"]) is not int or not 1<=h["cpu_threads"]<=256):raise ValueError("CPU threads không hợp lệ.")
    return h
def _choose(goal,r):
    if r.get("route") is not None:return r["route"]
    if goal=="2d":
        return "2d-visible-layers" if r.get("labels") else "2d-cutout" if r.get("mask") or r.get("key") else "2d-normalize"
    if goal=="sprite":return "sprite-master" if r.get("source") else "sprite-factory"
    if goal=="edit3d":return "humanoit-period-fit" if r.get("r16") else "hi3d" if r.get("deliverable")=="geometry-refinement" else "blender-review"
    if goal=="rig-animation":return "animation-review" if r.get("mesh") else "anigen" if r.get("image") else "factory-rig"
    if goal=="character3d":
        if r.get("r16"):return "humanoit-period-fit"
        if r.get("mesh"):return "humanoit-handoff"
        if r.get("model") and r.get("recipe"):return "gnm-mesh"
        if r.get("recipe"):return "native-person-v10"
        if r.get("preset"):return "factory-rig"
        if r.get("views"):return "charactergen"
        if r.get("deliverable")=="rigged":return "anigen"
    if r.get("views"):return "pixal3d-mv"
    if r.get("deliverable")=="pbr":return "trellis2"
    return "triposg" if r["hardware"].get("cuda") is True and r["hardware"].get("vram_gb",0)>=8 else "triposr"

def _preflight_package(rid,r):
    """Inexpensive local presence/size check. Runtime still authenticates hashes.
    Never read gigabytes or execute an external Python merely to open the UI."""
    rt=ROUTES[rid];family=rt["family"]
    if family=="primary":
        from .image3d_primary_pins import audit_primary_snapshot
        provider="pixal3d" if rid.startswith("pixal3d") else rid
        audit=audit_primary_snapshot(provider,"multi" if rid.endswith("-mv") else "single",r["model"],hash_files=False,root=ROOT)
        if audit["primary_status"]!="size_match_only":raise ValueError("Primary model thiếu hoặc sai dung lượng.")
        return
    if family!="extra":return
    addon=str(ROOT/"extensions/image3d-extra")
    sys.path.insert(0,addon)
    try:
        from xce_extra_catalog import spec
        spec0=spec(rid)
    finally:sys.path.remove(addon)
    if not spec0.get("ready",False) and not (rid=="charactergen" and r.get("views") and spec0.get("stage3_ready")):
        raise ValueError("Provider chưa có runner đã đăng ký.")
    if r["use_case"]=="commercial" and spec0.get("license",{}).get("commercial_allowed") is not True:
        raise ValueError("Quyền thương mại toàn pipeline chưa xác minh.")
    if rid in {"triposr","triposg"} and r.get("cache"):
        base=Path(r["cache"])/rid/spec0["commit"]
        archive=base/"source/source.zip";model=base/"weights"
        required=[w for w in spec0.get("weights",[]) if w.get("allow_download",True)]
        for w in required:
            q=_path(str(model/w["path"]),"file")
            if q.stat().st_size!=w["bytes"]:raise ValueError("Cache file sai dung lượng "+w["path"])
    else:
        archive=Path(r["source_archive"]) if r.get("source_archive") else None
        model=Path(r["model"])
        for w in spec0.get("model_files",[]):
            name=w if isinstance(w,str) else w.get("path")
            if not name:continue
            q=_path(str(model/name),"file")
            if isinstance(w,dict) and w.get("bytes") is not None and q.stat().st_size!=w["bytes"]:
                raise ValueError("Model sai dung lượng "+name)
    if archive is not None:
        q=_path(str(archive),"file")
        if q.stat().st_size!=spec0.get("source",{}).get("bytes"):raise ValueError("Archive sai dung lượng theo nguồn ghim.")
    if not model.is_dir():raise ValueError("Model cache chưa đủ.")

def _is_image(path):
    # Use decoder, not a filename claim; no full image processing or remote fetch.
    from PIL import Image
    p=Path(path)
    if p.suffix.lower() not in (".png",".jpeg",".jpg",".webp") or p.stat().st_size>32*1024**2:raise ValueError("Chọn ảnh PNG/JPEG/WebP cục bộ ≤32 MiB.")
    with Image.open(p) as im:
        if max(im.size)>8192 or min(im.size)<1:raise ValueError("Kích thước ảnh không hợp lệ.")
        im.verify()

def _glb(path):
    """Check actual local GLB carrier, no external resources; not full art/mesh appraisal."""
    p=_path(str(path),"file");sz=p.stat().st_size
    if p.suffix.lower()!=".glb" or not 32<=sz<=512*1024**2:raise ValueError("Cần file GLB 2.0 ≤512 MiB.")
    with p.open("rb") as f:
        magic,v,total=struct.unpack("<4sII",f.read(12));n,t=struct.unpack("<I4s",f.read(8))
        if magic!=b"glTF" or v!=2 or total!=sz or t!=b"JSON" or n<2 or n>32*1024**2 or n+20>=sz:raise ValueError("GLB hỏng.")
        doc=json.loads(f.read(n))
        length,tag=struct.unpack("<I4s",f.read(8))
        if tag!=b"BIN\0" or n+28+length!=sz:raise ValueError("GLB phải có BIN nhúng.")
    if not isinstance(doc,dict) or not doc.get("meshes") or not doc.get("accessors"):raise ValueError("GLB thiếu mesh/accessors.")
    def external(x):
        return (any(k=="uri" or (k!="extras" and external(v)) for k,v in x.items()) if isinstance(x,dict)
                else any(external(v) for v in x) if isinstance(x,list) else False)
    if external(doc):raise ValueError("GLB có URI bên ngoài; không tải.")
    return {"sha256":_sha(p),"meshes":len(doc["meshes"]),"skins":len(doc.get("skins",[])),"animations":len(doc.get("animations",[])),
            "primitives":sum(len(m.get("primitives",[])) for m in doc["meshes"])}
def _stage(id,title,depends,kind,resource,operation, *, mutable=False):
    return {"id":id,"title":title,"depends_on":depends,"kind":kind,"resource":resource,"operation":operation,
            "mutates_geometry":mutable,"status":"PLANNED"}
def batches(stages, *, cpu_slots=1, ram_gb=None):
    """Only fixed, immutable output/input checks can share a wave, never geometry or GPU jobs.
    If RAM unknown or slots=1, everything remains serial. No optimistic memory inference."""
    done=set();remaining=list(stages);ids=[s["id"] for s in stages]
    if len(ids)!=len(set(ids)):raise ValueError("DAG duplicate stage.")
    out=[]
    while remaining:
        ready=[s for s in remaining if set(s["depends_on"])<=done]
        if not ready:raise ValueError("DAG cycle or missing dependency.")
        first=ready[0];wave=[first]
        if cpu_slots>=2 and ram_gb is not None and ram_gb>=8 and first["operation"] in {"check_outputs","verify_inputs"} and not first["mutates_geometry"]:
            wave=[s for s in ready if s["operation"] in {"check_outputs","verify_inputs"} and not s["mutates_geometry"]][:min(cpu_slots,2)]
        out.append([s["id"] for s in wave]);done.update(out[-1]);remaining=[s for s in remaining if s["id"] not in done]
    return out

def plan(goal, *, request=None, **kwargs):
    if goal not in GOALS:raise ValueError("Chọn một trong sáu luồng chính.")
    if request is not None and not isinstance(request,dict):raise ValueError("Request JSON phải là object.")
    if set(request or {})&set(kwargs):raise ValueError("Trùng trường request.")
    r={**(request or {}),**kwargs}
    if set(r)-ALLOWED:raise ValueError("Trường không hỗ trợ: "+", ".join(sorted(set(r)-ALLOWED)))
    if any(k in r and type(r[k]) is not bool for k in BOOLEANS):raise ValueError("Trường xác nhận phải là boolean.")
    if "quality" in r and "tier" in r and r["quality"]!=r["tier"]:raise ValueError("Quality/tier xung đột.")
    r["tier"]=r.pop("quality",r.get("tier","medium"));r.setdefault("seed",42);r.setdefault("use_case","personal")
    if r["tier"] not in ("low","medium","high","ultra") or type(r["seed"]) is not int or not 0<=r["seed"]<=2147483647 or r["use_case"] not in TERMS:raise ValueError("Tier/seed/mục đích không hợp lệ.")
    r["hardware"]=_hardware(r.get("hardware"))
    rid=_choose(goal,r)
    if not isinstance(rid,str) or rid not in ROUTES or goal not in ROUTES[rid]["goals"]:raise ValueError("Backend không tương thích mục tiêu.")
    rt=ROUTES[rid];family=rt["family"];r["route"]=rid
    blocked=[]; warnings=[]; download=[]; pins={}
    def block(code,msg):blocked.append({"code":code,"message":msg})
    def required(k):
        if not r.get(k):block("MISSING_INPUT","Cần "+k+".");return False
        return True
    if not _available(rid):block("BACKEND_NOT_INSTALLED","This distribution does not include the required verified entry point or assets for "+rid+".")
    for k in ("license","origin"):
        if not isinstance(r.get(k),str) or not r[k].strip() or len(r[k])>1024 or r[k].strip().lower() in {"unknown","unspecified","unverified"}:
            block("ASSET_RIGHTS","Ghi rõ "+k+" và nguồn/quyền sử dụng.")
    # Paths in recipes and outputs are never transformed into arbitrary commands.
    if not r.get("output"):block("OUTPUT_REQUIRED","Chọn thư mục đầu ra mới.")
    else:
        try:
            p=_path(r["output"]);r["output"]=str(p)
            if p.exists() or not p.parent.is_dir() or p.is_relative_to(ROOT):raise ValueError("Thư mục đầu ra phải mới, cha đã tồn tại.")
        except (ValueError,OSError) as e:block("OUTPUT_INVALID",str(e))
    if family in ("extra","primary"):
        if r.get("mesh") and rid!="hi3d":block("INCOMPATIBLE_INPUT","Backend này không nhận mesh có sẵn. Chọn edit3d.")
        if r.get("views") and rid not in {"charactergen","pixal3d-mv"}:block("INCOMPATIBLE_INPUT","Không tự bỏ góc ảnh: chọn backend hỗ trợ nhiều góc.")
        if r.get("image") and rid=="pixal3d-mv":block("INCOMPATIBLE_INPUT","Pixal3D multi nhận thư mục views, không ảnh đơn riêng.")
        if r.get("device") and r["device"] not in {"cpu","cuda"}:block("DEVICE_UNSUPPORTED","Thiết bị không hợp lệ.")
    if family=="native" and rid not in {"humanoit-handoff","humanoit-period-fit","blender-review","animation-review"} and r.get("mesh"):
        block("INCOMPATIBLE_INPUT","Route native không được âm thầm thay thế mesh đã cung cấp.")
    if family=="native" and r.get("image") and rid not in {"humanoit-period-fit"}:
        block("INCOMPATIBLE_INPUT","Route native này không chuyển ảnh thành hình học.")
    for k in rt["inputs"]:required(k)
    for k in sorted(FILE_KEYS|DIR_KEYS|{"source","model"}):
        if k not in r or r[k] is None:continue
        if k=="outfit" and isinstance(r[k],(dict,bool)):continue
        try:
            p=_path(r[k]);r[k]=str(p)
            if k in DIR_KEYS or k=="source" and rid=="sprite-master" or k=="model" and family in ("extra","primary") or k=="views" and rid=="pixal3d-mv":
                if not p.is_dir():raise ValueError("Thư mục chưa chuẩn bị: "+k)
                pins[k]={"path":str(p),"kind":"directory","verification":"backend validates model/source content"}
            else:pins[k]=_input(str(p))
        except (ValueError,OSError) as e:block("INPUT_INVALID",str(e))
    for k in ("python","blender"):
        if r.get(k):
            try:
                x=r[k]
                if not isinstance(x,str) or "://" in x or x.startswith(("//","\\\\")):raise ValueError("Cần chương trình cục bộ.")
                p=Path(x).expanduser().absolute().resolve(strict=True)
                if not p.is_file():raise ValueError("Thiếu executable "+k)
                r[k]=str(p);pins[k]=_input(str(p))
            except (ValueError,OSError) as e:block("INPUT_INVALID",str(e))
    if "image" in pins:
        try:_is_image(pins["image"]["path"])
        except (ValueError,OSError,ImportError) as e:block("IMAGE_INVALID",str(e))
    if "mesh" in pins:
        try:
            meshinfo=_glb(pins["mesh"]["path"])
            if rid=="animation-review" and not meshinfo["animations"]:raise ValueError("GLB không có track hoạt ảnh; không thể duyệt chuyển động.")
            if rid=="humanoit-handoff" and goal=="rig-animation" and (not meshinfo["animations"] or not meshinfo["skins"]):raise ValueError("Cần Humanoit GLB xuất animation với skin thật.")
        except (ValueError,OSError,struct.error) as e:block("MESH_INVALID",str(e))
    if family=="blocked":block("NO_VERIFIED_BACKEND",rt["scope"])
    if family=="2d":
        try:
            from . import optimal_flow_2d as adapter
            args={k:r[k] for k in ("output","license","origin","image","key","mask","labels","outfit","source","preset","pin","count","size") if k in r}
            if not blocked:
                sub=adapter.plan(rid,**args);pins["adapter_plan"]={"kind":"adapter","plan_sha256":sub["plan_sha256"]}
        except (ValueError,TypeError,ImportError,OSError,RuntimeError) as e:block("ADAPTER_PREFLIGHT",str(e))
    if rid=="humanoit-period-fit":
        if _available(rid):
            source_sha,native_sha=_private_fit_pins()
            if pins.get("mesh",{}).get("sha256")!=native_sha or pins.get("r16",{}).get("sha256")!=source_sha:
                block("UNREGISTERED_FIT","Chỉ exact R16 + Humanoit Petite đã đăng ký; không fit một host khác.")
        if r["use_case"]=="commercial":block("PRIVATE_SCOPE","Preset này chỉ là phép thử riêng; chưa duyệt quyền public/thương mại.")
    if rid in ("humanoit-handoff","humanoit-period-fit") and not r.get("accept_asset_terms"):
        block("ASSET_TERMS","Xác nhận điều khoản của đúng tài sản Humanoit, không tự cấp quyền.")
    if rid=="hi3d" and not (r.get("allow_loss") and r.get("same_object")):
        block("LOSS_NOT_APPROVED","Hi3D cần ảnh đúng vật thể và đồng ý kết quả chỉ hình học, mất rig/texture.")
    if family in ("extra","primary"):
        hw=r["hardware"];device=r.get("device") or ("cpu" if rid=="triposr" and hw.get("cuda") is not True else "cuda")
        r["device"]=device
        if hw["platform"]!="linux":block("OS_UNVERIFIED","Backend đã kiểm tuyến Linux; không tự chuyển máy.")
        if device not in ("cpu","cuda") or device=="cpu" and rid!="triposr":block("DEVICE_UNSUPPORTED","Không có CPU route đã khai báo cho backend này.")
        minimum=rt["minimum_vram_gb"]
        if rid=="hi3d":
            if hw.get("compute_capability",0)<8:block("GPU_CC","Hi3D cần compute capability ≥8.0.")
            if r["tier"]=="ultra":minimum=96
        if device=="cuda" and (hw.get("cuda") is not True or hw.get("vram_gb",0)<=0 or minimum and hw["vram_gb"]<minimum):
            block("HARDWARE","Cần CUDA trên một GPU"+(" ≥"+str(minimum)+" GB VRAM." if minimum else " có VRAM đã xác định."))
        if rid.startswith("pixal3d") and hw.get("vram_gb",0)<24:warnings.append("Pixal3D: 24 GB là khuyến nghị, không bảo đảm chạy dưới mức này.")
        if rid in RESEARCH and r["use_case"]!="noncommercial-research":block("LICENSE_RESEARCH","Backend chỉ dành cho nghiên cứu phi thương mại.")
        if not r.get("accept_license"):block("PROVIDER_TERMS","Cần xác nhận điều khoản riêng của backend.")
        if family=="extra" and not r.get("trust_local_models"):block("MODEL_TRUST","Chỉ chạy model nguồn được tin cậy, cần xác nhận.")
        if not r.get("confirm_isolated_runtime"):block("ISOLATION","Chỉ chạy runtime đã chuẩn bị/cách ly; cần xác nhận.")
        if "python" not in pins:block("RUNTIME_REQUIRED","Cần Python backend riêng, đã cài và có quyền sử dụng.")
        if family=="primary":
            if not r.get("repo") or not r.get("model"):
                block("PREPARE_REQUIRED","Cần kho mã đã ghim và model đã chuẩn bị.")
                download.append({"provider":"pixal3d" if rid.startswith("pixal3d") else rid,"operation":"core image3d download-plan","profile":"multi" if rid.endswith("-mv") else "single","auto_execute":False})
        else:
            has_cache=rid in ("triposr","triposg") and r.get("cache")
            if has_cache and (r.get("model") or r.get("repo") or r.get("source_archive")):block("AMBIGUOUS_CACHE","Chọn cache kết hợp hoặc source+model, không cả hai.")
            if not has_cache and (not r.get("model") or bool(r.get("repo"))==bool(r.get("source_archive"))):
                block("PREPARE_REQUIRED","Cần model và đúng một nguồn code đã ghim, hoặc Tripo cache kết hợp.")
                download.append({"provider":rid,"operation":"image3d-extra prepare-plan" if rid in ("triposr","triposg") else "image3d-extra download-plan","auto_execute":False})
        if not any(b["code"] in {"INPUT_INVALID","PREPARE_REQUIRED","AMBIGUOUS_CACHE","BACKEND_NOT_INSTALLED"} for b in blocked):
            try:_preflight_package(rid,r)
            except (ValueError,OSError,KeyError,ImportError,TypeError) as e:
                block("MODEL_NOT_PREPARED",str(e))
                download.append({"provider":rid,"operation":"image3d-extra prepare-plan" if rid in {"triposr","triposg"} else "provider download/prepare-plan","auto_execute":False})
        warnings.append("Hardware khai báo và kiểm file/dung lượng phục vụ chọn route. Backend phải kiểm thiết bị thật, checksum, phụ thuộc và policy ngay trước run.")
    if rid=="factory-rig":
        if r.get("preset") not in ("male","variant","creature","real-female","real-male"):block("PRESET_REQUIRED","Chọn preset Factory đã đăng ký.")
        if "mesh" in r:block("RIG_MISMATCH","Factory không tự rig GLB tùy ý.")
        if r.get("rig_bones") not in (None,20,56,64,96,128,192,256):block("RIG_TIER","Chọn mức xương được Factory hỗ trợ; backend kiểm riêng.")
    if rid=="blender-review" or rid=="anime-character":
        if not r.get("blender"):warnings.append("Blender phải được cài đúng phiên bản; CLI sẽ tìm/kiểm local, không tự cài.")
    if rid in {"factory-rig","sprite-factory","sprite-master"}:
        missing=[m for m in ("numpy","PIL","pydantic","moderngl","glcontext","cv2") if importlib.util.find_spec(m) is None]
        if missing:block("FACTORY_DEPENDENCIES","Chuẩn bị runtime Factory local (không tự cài): "+", ".join(missing))
    if rid=="2d-module-masks" and importlib.util.find_spec("cv2") is None:
        block("MODULE_MASK_DEPENDENCIES","Thiếu cv2 cho module masks; không giả lập.")
    if family in {"primary","extra"} and rid=="charactergen" and r["use_case"]=="commercial":
        block("COMMERCIAL_UNVERIFIED","Quyền thương mại toàn tuyến CharacterGen chưa xác minh.")
    if r.get("aux") is not None:
        if not isinstance(r["aux"],dict) or not all(isinstance(k,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",k) for k in r["aux"]):
            block("AUX_INVALID","Aux phải là map nhãn hợp lệ đến đường dẫn cục bộ.")
        else:
            a={}
            for k,v in sorted(r["aux"].items()):
                try:q=_input(v);pins["aux:"+k]=q;a[k]=q["path"]
                except (ValueError,OSError) as e:block("AUX_INVALID",str(e))
            if len(a)==len(r["aux"]):r["aux"]=a
    if r.get("require_loop") is not None and (not isinstance(r["require_loop"],list) or len(r["require_loop"])>32 or any(not isinstance(v,str) or not v or len(v)>128 or v.startswith("-") for v in r["require_loop"])):
        block("ANIMATION_OPTIONS","require_loop cần danh sách tên track nội bộ hợp lệ.")
    if rid=="pixal3d-mv" and "views" in pins:
        try:
            from .image3d_bridge import check_views
            proof=check_views(r["views"]);pins["view-transforms"]=_input(str(Path(r["views"])/"transforms.json"))
            for i,image in enumerate(proof["views"]):pins["view:"+str(i)]=_input(image["path"])
            if len({pins["view:"+str(i)]["sha256"] for i in range(len(proof["views"]))})!=len(proof["views"]):raise ValueError("Không dùng trùng ảnh làm góc mới.")
        except (ValueError,OSError,ImportError) as e:block("VIEWS_INVALID",str(e))
    if rid=="charactergen" and r.get("views"):
        try:
            v=json.loads(Path(r["views"]).read_text())
            if not isinstance(v,dict) or len(v)!=4:raise ValueError("Cần bốn ảnh RGBA đã chuẩn bị theo CharacterGen.")
            for name,p in sorted(v.items()):
                if not isinstance(p,str) or not Path(p).is_absolute():raise ValueError("CharacterGen views phải trỏ tới ảnh cục bộ bằng đường dẫn tuyệt đối.")
                q=_input(p);pins["view:"+name]=q;_is_image(q["path"])
            if len({v["sha256"] for k,v in pins.items() if k.startswith("view:")})!=4:raise ValueError("Bốn góc phải là ảnh riêng biệt.")
        except (ValueError,OSError,TypeError) as e:block("VIEWS_INVALID",str(e))
    # Optional *actual* supported tool-to-tool handoff. Keep originals untouched.
    preprocess=r.get("preprocess")
    if family in ("extra","primary") and (r.get("mask") or r.get("key")) and preprocess is None:
        preprocess="cutout";r["preprocess"]=preprocess
    if preprocess not in (None,"none","cutout"):block("PREPROCESS_INVALID","Chỉ hỗ trợ cutout có nền đã xác định.")
    matte=preprocess=="cutout"
    if matte:
        if family not in ("extra","primary") or rid in {"charactergen","pixal3d-mv","hi3d"}:
            block("PREPROCESS_INCOMPATIBLE","Chỉ dùng cutout với backend ảnh đơn phù hợp, không tự sửa nhiều góc/ảnh refine.")
        elif not r.get("image") or "image" not in pins:
            block("PREPROCESS_INPUT","Cần ảnh hợp lệ.")
        elif all(r.get(k) for k in ("output","license","origin")):
            try:
                from . import optimal_flow_2d as adapter
                args={k:r[k] for k in ("image","key","mask","license","origin","output") if k in r}
                preview=adapter.plan("2d-cutout",**args)
                pins["matte_plan"]={"kind":"adapter","plan_sha256":preview["plan_sha256"]}
            except (ValueError,TypeError,ImportError,OSError,RuntimeError) as e:block("MATTE_PREFLIGHT",str(e))
    if family not in ("extra","primary") and r.get("review"):
        block("REVIEW_INCOMPATIBLE","Bật review bổ sung chỉ cho tuyến ảnh→GLB; chọn Blender review riêng cho GLB hiện có.")
    do_review=r.get("review",False)
    if do_review:
        if "GLB" not in rt["output"]:block("REVIEW_INCOMPATIBLE","Blender review bổ sung cần GLB, không tự đổi OBJ.")
        if not _available("blender-review"):block("REVIEW_NOT_INSTALLED","Thiếu tuyến Blender review trong gói.")
        if not r.get("blender"):
            import shutil
            blender=shutil.which("blender")
            if not blender:block("BLENDER_REQUIRED","Cài/chọn Blender cục bộ trước khi bật review.")
            else:
                p=Path(blender).resolve(strict=True);r["blender"]=str(p);pins["blender"]=_input(str(p))
    # Native input semantics: no hidden auto-rig or arbitrary stage substitution.
    # No second image-to-mesh engine, speculative enhancement or rig loss.
    unknown_stage_fields=set(r)-ALLOWED
    if unknown_stage_fields:raise ValueError("Invalid fields.")
    stages=[_stage("preflight","Kiểm tra input, quyền, phần cứng",[],"gate","cpu","preflight")]
    predecessor="preflight"
    if matte:
        stages.extend([_stage("matte","XCE 2D: tách nền đã xác định",["preflight"],"execute","cpu","run_matte"),
                       _stage("matte-gate","Kiểm receipt, hash và hợp lệ RGBA",["matte"],"gate","cpu","verify_matte")])
        predecessor="matte-gate"
    backend_title={
        "native-person-v10":"XCE HM08: identity → cage → mặt/thân → trang phục → GLB",
        "gnm-mesh":"GNM: xác minh recipe/NPZ → hình học → GLB",
        "humanoit-handoff":"Nhận GLB Humanoit: kiểm quyền + rig/material → portable GLB",
        "humanoit-period-fit":"R16/Petite chính xác: fit trang phục → kiểm replay SHA",
        "factory-rig":"Factory: preset → master → rig/animation → engine handoff",
        "sprite-master":"Character40: master đã khóa → sprite ZIP → đọc lại từng frame",
        "sprite-factory":"Factory master → render orbit → Character40 sprite ZIP",
        "blender-review":"Blender: nhập GLB → cảnh BLEND + ảnh duyệt",
        "animation-review":"XCE: đọc skin/track animation và báo cáo",
        "hi3d":"Hi3D: ảnh + GLB coarse → lưới mới (giữ nguồn)",
    }.get(rid,rt["title"]+": tạo đầu ra theo tuyến backend đã chọn")
    stages.append(_stage("backend",backend_title,[predecessor],"execute","gpu" if family in ("extra","primary") and r.get("device")=="cuda" else "cpu","run_backend",mutable=rid not in {"animation-review","blender-review"}))
    predecessor="backend"
    if do_review:
        stages.extend([_stage("geometry-gate","Khóa checksum GLB thật trước review",["backend"],"gate","cpu","review_gate"),
                       _stage("review","Blender: duyệt 3D, lưu cảnh BLEND (không sửa master)",["geometry-gate"],"execute","cpu","run_review")])
        predecessor="review"
    stages.extend([_stage("input-integrity","Kiểm tra đầu vào không đổi",[predecessor],"gate","cpu","verify_inputs"),
            _stage("output-integrity","Kiểm tra file thật và receipt",[predecessor],"gate","cpu","check_outputs"),
            _stage("receipt","Khóa kết quả và ghi giới hạn",["input-integrity","output-integrity"],"receipt","cpu","write_receipt")])
    if blocked:
        stages[0]["status"]="BLOCKED"
        for s in stages[1:]:s["status"]="WAITING"
    else:stages[0]["status"]="READY"
    rec={"schema":SCHEMA,"goal":goal,"route":rid,"status":"BLOCKED" if blocked else "READY","request":r,
         "backend":rt["backend"],"output_type":rt["output"],"inputs":pins,"blocked":blocked,"warnings":warnings,"download_plans":download,
         "stages":stages,"batches":batches(stages,cpu_slots=r["hardware"].get("cpu_threads",1),ram_gb=r["hardware"].get("ram_gb")),
         "scope":rt["scope"],"policy":{"one_backend":True,"no_automatic_download":True,"no_fallback":True,"immutable_input":True,
                     "parallelism":"At most two independent read-only verification stages; no concurrent GPU/geometry job.","art_approval":"NOT_REVIEWED"}}
    rec["plan_hash"]=hashlib.sha256(_canon(rec)).hexdigest()
    return rec

def verify(record):
    if not isinstance(record,dict) or record.get("schema")!=SCHEMA:raise ValueError("Chọn receipt optimal-flow hợp lệ.")
    fresh=plan(record.get("goal"),request=record.get("request"))
    if fresh!=record:raise ValueError("Kế hoạch/input đã thay đổi, lập kế hoạch lại.")
    return fresh

def _args_options(r,keys):
    out=[]
    for k in keys:
        if r.get(k) is not None:out+=["--"+k.replace("_","-"),str(r[k])]
    return out
def _dispatch_args(rec,root, *, verified_image=None):
    r=dict(rec["request"]);
    if verified_image is not None:
        if rec["request"].get("preprocess")!="cutout":raise ValueError("No validated matte stage.")
        r["image"]=verified_image
    rid=rec["route"];dest=str(root/"result");glb=str(root/"result.glb")
    if ROUTES[rid]["family"]=="primary":
        return ["core","image3d","run",rid,"--repo",r["repo"],"--python",r["python"],"--model",r["model"],"--output",glb,
                "--views" if rid=="pixal3d-mv" else "--image",r["views"] if rid=="pixal3d-mv" else r["image"],
                "--tier",r["tier"],"--seed",str(r["seed"]),"--confirm-isolated-runtime"]
    if ROUTES[rid]["family"]=="extra":
        a=["image3d-extra","run",rid,"--python",r["python"],"--image",r["image"],"--output",dest,"--tier",r["tier"],"--seed",str(r["seed"]),
           "--use-case",r["use_case"],"--accept-license","--trust-local-models","--confirm-isolated-runtime","--device",r["device"]]
        a+=["--cache",r["cache"]] if r.get("cache") and rid in ("triposr","triposg") else _args_options(r,("repo","source_archive","model"))
        a+=_args_options(r,("views","mesh"))
        for k,v in sorted(r.get("aux",{}).items()):a+=["--aux",k+"="+v]
        return a
    if rid=="native-person-v10":return ["core","native-person-v10","export",r["recipe"],glb,"--receipt",str(root/"native-receipt.json")]
    if rid=="gnm-mesh":return ["gnm","export",r["recipe"],"--model",r["model"],"--output",dest,"--confirm-run"]
    if rid=="anime-character":return ["anime","run",r["recipe"],"--cache",r["cache"],"--output",dest,"--confirm-run"]+_args_options(r,("blender",))
    if rid=="humanoit-handoff":
        return ["humanoit","handoff",r["mesh"],dest,"--origin","humanoit","--kind","animation-glb" if rec["goal"]=="rig-animation" else "posed-glb",
                "--accept-asset-terms"]+_args_options(r,("project",))
    if rid=="humanoit-period-fit":return ["humanoit","period-fit","--r16",r["r16"],"--native",r["mesh"],"--sha256",_private_fit_pins()[1],
                                           "--out",glb,"--accept-asset-terms","--confirm-run"]
    if rid=="blender-review":return ["anime-tools","review","--input",r["mesh"],"--output",dest,"--framing","body"]+_args_options(r,("blender",))
    if rid=="factory-rig":return ["core","produce",r["preset"],dest,"--delivery","3d","--fresh"]+_args_options(r,("rig_bones","animation_preset","edit","proportions","reference","config","models"))
    if rid=="animation-review":
        return ["core","review-animation",r["mesh"]]+sum((["--require-loop",x] for x in r.get("require_loop",[])),[])
    raise ValueError("Không có dispatcher cho route.")
def _same_inputs(rec):
    for k,p in rec["inputs"].items():
        if p.get("kind")=="adapter":continue
        if p.get("kind")=="directory":
            _path(p["path"],"dir")
        elif _input(p["path"])!=p:raise ValueError("Đầu vào đã đổi: "+k)
    return {"input_files_unchanged":True}
def _main_glb(rec,out):
    # Primary image routes write a single GLB. Extra routes report the exact path.
    p=out/"result.glb"
    if p.is_file():return p
    receipt=out/"result"/"receipt.json"
    if receipt.is_file():
        r=json.loads(receipt.read_text(encoding="utf8"));rel=r.get("output")
        if not isinstance(rel,str) or Path(rel).is_absolute() or ".." in Path(rel).parts:raise ValueError("Không có GLB được receipt xác nhận.")
        p=out/"result"/rel
        if p.suffix.lower()!=".glb":raise ValueError("Backend không xuất GLB để review.")
        _glb(p);return p
    raise ValueError("Không biết chính xác GLB backend nào để review.")

def _validated_matte(rec,out):
    from . import optimal_flow_2d as adapter
    r=rec["request"];args={k:r[k] for k in ("image","key","mask","license","origin") if k in r}
    # New local directory owned by this job. Exact original matte input is rechecked.
    args["output"]=str(out/"matte")
    mp=adapter.plan("2d-cutout",**args);mr=adapter.execute(mp)
    handoff=adapter.verify_cutout_handoff(mp,mr)
    if str(Path(handoff["image"]).parent)!=str(out/"matte") or _sha(handoff["image"])!=handoff["sha256"]:
        raise ValueError("Matte handoff không hợp lệ.")
    return mp,mr,handoff

def _validate_output(rec,out):
    # Real existing local files, not an invented result; ignore raw provider repo/cache.
    entries=[];glbs=[]
    for p in sorted(out.rglob("*")):
        rel=p.relative_to(out)
        if any(part in {"_repo",".git","__pycache__","node_modules"} for part in rel.parts):continue
        if p.is_symlink():raise ValueError("Symlink trong output không được công bố.")
        if not p.is_file():continue
        if p.suffix.lower() in {".glb",".blend",".png",".obj",".zip",".json",".csv",".abc"}:
            entries.append({"path":rel.as_posix(),"bytes":p.stat().st_size,"sha256":_sha(p)})
            if p.suffix.lower()==".glb":glbs.append({"path":rel.as_posix(),**_glb(p)})
        if len(entries)>20000:raise ValueError("Đầu ra quá nhiều tệp; cần review riêng.")
    rid=rec["route"];typ=rec["output_type"]
    if "GLB" in typ and not glbs:raise ValueError("Backend không tạo GLB đã yêu cầu.")
    if "rigged GLB" in typ and not any(g["skins"] for g in glbs):raise ValueError("GLB không có skin rig đã yêu cầu.")
    if rid=="factory-rig" and not any(g["skins"] and (not rec["request"].get("animation_preset") or g["animations"]) for g in glbs):raise ValueError("Factory output thiếu rig/animation đã yêu cầu.")
    if "PNG" in typ and not any(x["path"].lower().endswith(".png") for x in entries):raise ValueError("Không có PNG thật.")
    if "ZIP" in typ and not any(x["path"].lower().endswith(".zip") for x in entries):raise ValueError("Thiếu sprite ZIP.")
    if "OBJ" in typ and not any(x["path"].lower().endswith(".obj") for x in entries):raise ValueError("Thiếu OBJ.")
    if "BLEND" in typ and not any(x["path"].lower().endswith(".blend") for x in entries):raise ValueError("Thiếu BLEND thật.")
    if not entries:raise ValueError("Không có artifact kiểm được.")
    return {"artifacts":entries,"glb_inspections":glbs}
def execute(record, *, consent_token=None):
    rec=verify(record)
    if rec["status"]!="READY":raise ValueError("Kế hoạch đang BLOCKED, sửa điều kiện trước.")
    if consent_token!=rec["plan_hash"]:raise ValueError("Cần duyệt exact plan hash; không tự thực thi.")
    r=rec["request"];out=_path(r["output"]);lock=out.parent/("."+out.name+".xce-flow.lock")
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        os.close(fd)
        _same_inputs(rec)
        if out.exists():raise ValueError("Đầu ra đã tồn tại, không ghi đè.")
        if ROUTES[rec["route"]]["family"]=="2d":
            from . import optimal_flow_2d as adapter
            a={k:r[k] for k in ("output","license","origin","image","key","mask","labels","outfit","source","preset","pin","count","size") if k in r}
            result=adapter.execute(adapter.plan(rec["route"],**a))
            if isinstance(result,dict) and str(result.get("status","")).lower() in {"error","failed","blocked"}:raise ValueError("2D adapter failed.")
        else:
            out.mkdir(mode=0o700)
            matte_info=None;verified_image=None
            if r.get("preprocess")=="cutout":
                mp,mr,matte_info=_validated_matte(rec,out)
                # Independent recheck immediately before sending the actual cutout to the chosen backend.
                from . import optimal_flow_2d as adapter
                if adapter.verify_cutout_handoff(mp,mr)!=matte_info:raise ValueError("Matte artifact changed.")
                verified_image=matte_info["image"]
            cmd=[sys.executable,"-I",*(["-S"] if (ROOT/"manifest.json").is_file() else []),"-B",str(ROOT/"XCE.py"),*_dispatch_args(rec,out,verified_image=verified_image)]
            env={k:v for k,v in os.environ.items() if k.upper() not in {"PYTHONPATH","PYTHONHOME","PYTHONSTARTUP","PYTHONINSPECT","PYTHONUSERBASE","PYTHONBREAKPOINT"} and not k.upper().startswith(("HF_TOKEN","HUGGINGFACE","OPENAI","AWS_","WANDB_API_KEY"))}
            env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",WANDB_MODE="offline")
            # Backend exclusive GPU call. Bound native CPU thread pools; provider owns its own single-device gates.
            limit=str(min(4,max(1,r["hardware"].get("cpu_threads",2))))
            for k in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):env[k]=limit
            log=out/"backend.log"
            with log.open("xb") as stream:
                run=subprocess.run(cmd,cwd=ROOT,env=env,shell=False,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,timeout=7200,check=False)
            if run.returncode:raise RuntimeError("Backend thất bại; xem backend.log. Không dùng fallback.")
            result={"backend_returncode":run.returncode,"log":"backend.log"}
            if matte_info:
                from . import optimal_flow_2d as adapter
                if adapter.verify_cutout_handoff(mp,mr)!=matte_info:raise ValueError("Matte handoff changed during generation.")
                result["matte_handoff"]=matte_info
            if r.get("review"):
                p=_main_glb(rec,out);locked=_glb(p)
                review=[sys.executable,"-I",*(["-S"] if (ROOT/"manifest.json").is_file() else []),"-B",str(ROOT/"XCE.py"),"anime-tools","review","--input",str(p),"--output",str(out/"blender-review"),"--framing","body"]+_args_options(r,("blender",))
                with (out/"review.log").open("xb") as stream:
                    rv=subprocess.run(review,cwd=ROOT,env=env,shell=False,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,timeout=1800,check=False)
                if rv.returncode or _glb(p)!=locked or not (out/"blender-review"/"review.json").is_file() or not (out/"blender-review"/"character.blend").is_file():
                    raise ValueError("Review chưa xác nhận, hoặc GLB master đã thay đổi.")
                result["review"]={"master":locked,"receipt":"blender-review/review.json","art_approval":"NOT_REVIEWED"}
            if rec["route"]=="animation-review":
                raw=log.read_text(encoding="utf8")
                try:
                    actual=json.loads(raw)
                    with (out/"animation-review.json").open("x",encoding="utf8") as f:json.dump(actual,f,ensure_ascii=False)
                except (ValueError,OSError) as e:raise RuntimeError("Không xác minh được báo cáo animation.") from e
        parallel=any(set(batch)=={"input-integrity","output-integrity"} for batch in rec["batches"])
        if parallel:
            with ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(_same_inputs,rec);b=pool.submit(_validate_output,rec,out);unchanged,artifacts=a.result(),b.result()
        else:unchanged,artifacts=_same_inputs(rec),_validate_output(rec,out)
        receipt={"schema":"xce.optimal-flow-receipt/1","status":"COMPLETE","goal":rec["goal"],"route":rec["route"],"plan_hash":rec["plan_hash"],
                 "backend_result":result,"input_check":unchanged,"output_check":artifacts,"art_approval":"NOT_REVIEWED","scope":rec["scope"],
                 "parallel_readonly_checks":parallel,"published":False}
        with (out/"xce-optimal-flow-receipt.json").open("x",encoding="utf8") as f:json.dump(receipt,f,ensure_ascii=False,indent=2,allow_nan=False)
        return receipt
    except BaseException as e:
        if out.is_dir() and not out.is_symlink():
            fail=out/"xce-optimal-flow-failure.json"
            if not fail.exists():
                with fail.open("x",encoding="utf8") as f:json.dump({"status":"FAILED","plan_hash":rec["plan_hash"],"reason":str(e),"partial_output_not_approved":True},f,ensure_ascii=False)
        raise
    finally:
        lock.unlink(missing_ok=True)
