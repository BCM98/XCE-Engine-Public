"""Reusable, opt-in high-detail Art Master from vetted CC0 static meshes only."""
from __future__ import annotations

import hashlib
import json
import struct
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import numpy as np

from .mesh import Character, glb
from .ocular import ocular_albedo
from .surface_maps import split_mirrored_corners, tangents_from_uv
from .uv_skin_art import paint_uv_skin

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "recipes" / "art-masters"
SCHEMA = "xce.female-art-head/1"
ID = "female-studio-art-head-v1"
TIERS = {"studio": 1, "high": 2}
SOURCE_URL = "https://download.blender.org/demo/asset-bundles/human-base-meshes/human-base-meshes-bundle-v1.4.1.zip"
SOURCE_ZIP_SHA256 = "811f43accbb31a88266d932f8f5563b2d13586fca0ba2693aad1f5fe582b3515"
SOURCE_BLEND_SHA256 = "3c121505651140ceb4d69fd1d8923f7788ffadd81672f5be14845a5f2c75c137"
MAX_ARCHIVE = 22_000_000
MAX_UNPACKED = 45_000_000
SUFFIX = ("position", "normal", "uv", "indices")
ARRAYS = set(SUFFIX) | {f"eye{eye}_{suffix}" for suffix in SUFFIX for eye in "LR"}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def approved_asset(quality):
    if quality not in TIERS:
        raise ValueError("choose studio (level 1) or high (level 2)")
    p = DATA / "female-studio-art-head-v1.json"
    spec = json.loads(p.read_bytes())
    if (spec["schema"] != SCHEMA or spec["id"] != ID or spec["version"] != "1.0"
            or spec["units"] != "metre_normalized" or spec["normalization_height_m"] != 1.7 or spec["license"] != "CC0-1.0" or spec["zip_sha256"] != SOURCE_ZIP_SHA256
            or spec["blend_sha256"] != SOURCE_BLEND_SHA256 or set(spec["levels"]) != set(TIERS)):
        raise ValueError("unapproved Art Master source")
    level = TIERS[quality]
    cfg = spec["levels"][quality]
    name = f"female_CC0_artist_L{level}.npz"
    if cfg["file"] != name or cfg["source_multires_level"] != level:
        raise ValueError("incorrect Art Master density mapping")
    asset = DATA / name
    if not asset.is_file() or asset.is_symlink() or asset.stat().st_size > MAX_ARCHIVE or sha(asset) != cfg["sha256"]:
        raise ValueError("missing or changed approved Art Master geometry")
    with zipfile.ZipFile(asset) as z:
        ls = z.infolist()
        if (len(ls) != len(ARRAYS) or {row.filename for row in ls} != {k+".npy" for k in ARRAYS}
                or sum(row.file_size for row in ls) > MAX_UNPACKED):
            raise ValueError("invalid Art Master source arrays")
    with np.load(asset,allow_pickle=False) as z:
        arrays = {k:np.array(z[k],copy=True) for k in ARRAYS}
    # Preserve the authored head in physical units. The packet uses positions /1.70.
    for key in ("position", "eyeL_position", "eyeR_position"):
        if arrays[key].dtype != np.float32:
            raise ValueError("unexpected Art Master coordinate type")
        arrays[key] *= np.float32(spec["normalization_height_m"])
    return cfg, arrays


def make_mesh(ch, name, src, material, shade):
    p,n,u,i = [src[k] for k in SUFFIX]
    max_positions = 200_000 if name == "Face" else 8_000
    max_triangles = 180_000 if name == "Face" else 15_000
    if (p.dtype != np.float32 or p.ndim != 2 or p.shape[1:] != (3,) or not 3 <= len(p) <= max_positions
            or n.dtype != np.float32 or n.shape != p.shape or u.dtype != np.float32 or u.shape != (len(p),2)
            or i.ndim != 2 or i.shape[1:] != (3,) or i.dtype != np.uint32 or not 1 <= len(i) <= max_triangles
            or i.max() >= len(p) or not all(np.isfinite(a).all() for a in (p,n,u))
            or np.max(np.abs(p)) > 3.0 or u.min() < 0 or u.max() > 1):
        raise ValueError(f"invalid bounded Art Master surface: {name}")
    weights = np.zeros((len(p),4),np.float32)
    weights[:,0] = 1
    mesh = {
        "name":name, "position":p, "normal":n, "uv":u, "triangles":i, "material":material,
        "source":"Blender Studio CC0 Art Head 1.4.1; real sculpt topology, only neck presentation cap",
        "joints":np.zeros((len(p),4),np.uint16), "weights":weights,
        "rgb":np.asarray(shade,dtype=float), "texture":None,
    }
    ch.meshes.append(mesh)
    return mesh


def attach_layers(face, centers, texture_size):
    paint, orm, detail, report = paint_uv_skin(face["position"],face["uv"],face["triangles"],centers,
                                              resolution=texture_size)
    face["texture"] = paint
    face["orm_tex"] = orm
    report["source_face_vertices"] = len(face["position"])
    try:
        report["tangent_seam_duplicates"] = split_mirrored_corners(face)
        face["tangent"] = tangents_from_uv(face["position"],face["normal"],face["uv"],face["triangles"])
    except ValueError:
        report["micro_normal"] = "NOT_APPLIED_UNVALIDATED_SOURCE_TANGENT"
    else:
        face["normal_tex"] = detail
        face["normal_strength"] = .24
        report["micro_normal"] = "APPLIED_TO_GLTF_AND_COMPATIBLE_PREVIEW"
    return report


def character(cfg, arrays, size):
    # One constant camera frame for every tested source tier. Vertex positions stay in authored metres.
    # Height is used for the preview camera only; zero skin data go into the Art GLB.
    ch = Character(1.725)
    ch.look = "studio-soft"
    ch.bone("ArtOrigin",None,[0.,0.,0.])
    face = make_mesh(ch,"Face",arrays,"skin",[1.,1.,1.])
    if len(face["position"]) != cfg["face_vertices"] or len(face["triangles"]) != cfg["face_triangles"]:
        raise ValueError("Art Master density changed from the authorized source")
    eyes = [make_mesh(ch,"Ocular"+eye,{k:arrays["eye"+eye+"_"+k] for k in SUFFIX},"eye",[.86,.87,.81])
            for eye in "LR"]
    centers = np.stack([(o["position"].min(axis=0)+o["position"].max(axis=0))*.5 for o in eyes])
    if not .035 <= float(np.linalg.norm(centers[0]-centers[1])) <= .09:
        raise ValueError("eyes are outside the portrait alignment guard")
    for e,c in zip(eyes,centers):
        local = e["position"] - c
        radii = np.maximum(np.abs(local).max(axis=0),1e-5)
        v = local / radii
        v /= np.maximum(1e-8, np.linalg.norm(v,axis=1,keepdims=True))
        e["uv"] = np.float32(np.column_stack(((np.arctan2(v[:,0],v[:,2])+np.pi)/(2*np.pi),
                                             np.arccos(np.clip(v[:,1],-1,1))/np.pi)))
        e["rgb"] = np.ones(3)
        e["texture"] = np.roll(ocular_albedo("#634b3a",size=256),128,axis=1)
    layers = attach_layers(face,centers,size)
    return ch,layers


def check_static_glb(path):
    with path.open("rb") as f:
        magic,version,total,size,kind = struct.unpack("<4sIIII",f.read(20))
        if (magic,version,total,kind)!=(b"glTF",2,path.stat().st_size,0x4E4F534A) or not 1 <= size <= 2_000_000:
            raise ValueError("wrong Art Master GLB header")
        doc=json.loads(f.read(size))
    mesh = doc["meshes"]
    if (len(mesh)!=3 or {"skins","animations"} & doc.keys()
            or any("skin" in node for node in doc["nodes"])
            or any("uri" in image for image in doc["images"])
            or any("JOINTS_0" in part["attributes"] for item in mesh for part in item["primitives"])):
        raise ValueError("Art Master should be static and completely self-contained")
    return doc


def preview(ch, stage, size):
    from .render import View

    renderer = View(ch, size=min(512,size))
    try:
        for angle,name in ((0,"front"),(32,"three-quarter"),(87,"profile")):
            renderer.shot(size,size,angle,portrait=True).save(stage/f"{name}.png")
        return str(renderer.ctx.info["GL_RENDERER"])
    finally:
        renderer.close()


def peak_rss():
    if sys.platform == "linux":
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024
    return None


def build(output, quality="high", *, with_preview=False, preview_size=640):
    output = Path(output).absolute()
    if output.exists() or output.is_symlink() or not output.parent.is_dir() or not 256 <= preview_size <= 1536:
        raise ValueError("choose an unused Art Master folder and a preview size 256–1536")
    stamp = time.perf_counter()
    cfg,data = approved_asset(quality)
    texture_size=2048 if quality=="high" else 1024
    ch,materials=character(cfg,data,texture_size)
    modeled=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix=".xce-art-",dir=output.parent) as work:
        stage=Path(work)/"master"
        stage.mkdir()
        target=stage/"art-master.glb"
        glb(ch,target,static=True)
        document=check_static_glb(target)
        exported={item["name"]: document["accessors"][item["primitives"][0]["indices"]]["count"]//3
                  for item in document["meshes"]}
        if exported != {m["name"]:len(m["triangles"]) for m in ch.meshes}:
            raise ValueError("Art Master GLB did not retain exact submitted triangles")
        verified=time.perf_counter()
        renderer=preview(ch,stage,preview_size) if with_preview else None
        report={
            "id":ID, "version":"1.0", "quality":quality, "source_level":cfg["source_multires_level"],
            "scope":"static head-only artist asset, not a body swap, rig, animation, or photo reconstruction",
            "source_preparation":"authored shape, common orientation and +22 mm Y placement, neckline crop and cap, UV repack",
            "render_frame":"v2-neutral-portrait-01",
            "art":"ART_REVIEW_REQUIRED","sha256":sha(target),"bytes":target.stat().st_size,
            "art_master_triangles_preserved":True,"exported_triangles":exported,"decimated":False,
            "body_compatibility":"NOT_CERTIFIED","rig":"NOT_PRESENT","animation":"NOT_PRESENT",
            "source_url":SOURCE_URL,"source_zip_sha256":SOURCE_ZIP_SHA256,"license":"CC0-1.0",
            "mesh_sha256":cfg["sha256"], "meshes":ch.qa(), "texture_size":texture_size,
            "materials":materials, "texture_images_embedded":len(document["images"]),
            "renderer":renderer,"preview_pixels":preview_size if renderer else None,
            "time_s":{"geometry_and_textures":round(modeled-stamp,3),"write_and_read_back_glb":round(verified-modeled,3),
                      "total":round(time.perf_counter()-stamp,3)},
            "peak_rss_bytes_on_linux":peak_rss(),
        }
        (stage/"art-master.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        if output.exists() or output.is_symlink():
            raise FileExistsError("Art Master output already exists")
        stage.rename(output)
    return report
