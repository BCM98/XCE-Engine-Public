"""Audit visible leg-through-robe clipping in an XCE-exported animation GLB.

Uses orthographic mesh-ID and depth passes, not a depth-envelope approximation.
Defaults: all baked keyframes, four cardinal views, 400x640. Open-hem
projection overlap is reported separately from unexplained exposure. A ray is
only exempted if it intersects a virtual cap of the actual posed rim before
the visible leg. This is a
sampled visibility screen, not a continuous collision or fabric simulation.
"""

import argparse
import hashlib
import json
import struct
from copy import copy
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.spatial.transform import Rotation, Slerp

from premium41.mesh import Character


def penetration_mask(objects, depth, robe_objects, robe_depth, legs, inset=4, depth_lsb=2):
    """Candidate leg in front of isolated robe, inside its screen-space silhouette."""
    arrays = tuple(np.asarray(x) for x in (objects, depth, robe_objects, robe_depth))
    if len({x.shape for x in arrays}) != 1 or arrays[0].ndim != 2 or not legs:
        raise ValueError("inconsistent robe projection")
    visible, z, robe, ref = arrays
    # Pad a rim of empty pixels so distances to frame edges are well-defined.
    interior = distance_transform_edt(np.pad(robe > 0, 1))[1:-1, 1:-1] > inset
    return np.isin(visible, legs) & interior & (z.astype(np.int32) + depth_lsb < ref)


def classify_hem(mask, hem_top_px):
    """Split strict above-rim exposure from overlap at or below the open hem."""
    if not np.isfinite(hem_top_px) or mask.ndim != 2 or mask.dtype != np.bool_:
        raise ValueError("invalid hem projection or exposure mask")
    above = np.arange(mask.shape[0])[:,None]+0.5 < hem_top_px
    return mask & above, mask & ~above


def open_hem_rays(mask, depth, rim_xyz, angle_deg, center_y, span, depth_lsb=2):
    """Confirm rays aimed through a triangulated posed hem opening, ahead of the leg."""
    y,x = np.nonzero(mask)
    out = np.zeros_like(mask,dtype=bool)
    if not len(y):
        return out
    rows,cols = mask.shape
    c,s = np.cos(np.deg2rad(angle_deg)),np.sin(np.deg2rad(angle_deg))
    rim = rim_xyz.astype(np.float64).copy()
    rim[:,0] = c*rim_xyz[:,0]+s*rim_xyz[:,2]
    rim[:,2] = -s*rim_xyz[:,0]+c*rim_xyz[:,2]
    center = rim.mean(axis=0)
    a,b = rim-center,np.roll(rim,-1,axis=0)-center
    determinant = a[:,0]*b[:,1]-a[:,1]*b[:,0]
    qx = ((x+.5)/cols-.5)*span*cols/rows-center[0]
    qy = center_y+(.5-(y+.5)/rows)*span-center[1]
    with np.errstate(divide="ignore",invalid="ignore"):
        t = (qx[:,None]*b[:,1]-qy[:,None]*b[:,0])/determinant
        u = (a[:,0]*qy[:,None]-a[:,1]*qx[:,None])/determinant
        cap_depth = (.5-.25*(center[2]+t*a[:,2]+u*b[:,2]))*65535
    valid = (abs(determinant)>1e-12)&(t>=-1e-9)&(u>=-1e-9)&(t+u<=1+1e-9)
    nearest_cap = np.where(valid,cap_depth,np.inf).min(axis=1)
    out[y,x] = nearest_cap+depth_lsb < np.asarray(depth)[y,x].astype(np.int32)
    return out


def load_xce_clip(raw, profile_height, title):
    """Read the exact joints, skins, and baked channels consumed from an XCE GLB."""
    magic, version, size, n, tag = struct.unpack_from("<4sIII4s", raw)
    if (magic, version, size, tag) != (b"glTF", 2, len(raw), b"JSON"):
        raise ValueError("invalid GLB header")
    doc = json.loads(raw[20:20+n])
    total, tag = struct.unpack_from("<I4s", raw, 20+n)
    payload = memoryview(raw)[28+n:]
    if tag != b"BIN\0" or len(payload) != total or len(doc["skins"]) != 1:
        raise ValueError("expected a single self-contained XCE skin")
    kinds = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
    dtypes = {5123: "<u2", 5125: "<u4", 5126: "<f4"}

    def read(index, kind=None):
        a = doc["accessors"][index]
        bv = doc["bufferViews"][a["bufferView"]]
        if (
            (kind is not None and a["type"] != kind)
            or bv["buffer"] != 0 or "byteStride" in bv
            or a.get("normalized") or "sparse" in a
        ):
            raise ValueError("unsupported packed accessor")
        cols, dtype = kinds[a["type"]], dtypes[a["componentType"]]
        start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        length = a["count"] * cols * np.dtype(dtype).itemsize
        if start < 0 or start + length > min(len(payload), bv.get("byteOffset", 0) + bv["byteLength"]):
            raise ValueError("invalid accessor byte range")
        return np.frombuffer(payload, dtype=dtype, count=a["count"]*cols, offset=start).reshape(-1,cols)

    if not np.isfinite(profile_height) or profile_height <= 0:
        raise ValueError("invalid character height")
    ch = Character(profile_height)
    skin = doc["skins"][0]
    nodes, indices = doc["nodes"], skin["joints"]
    local_ids = set(indices)
    names = {i: nodes[i]["name"] for i in indices}
    parents = {c:i for i in indices for c in nodes[i].get("children", []) if c in local_ids}
    inv = read(skin["inverseBindMatrices"],"MAT4").reshape(-1,4,4)
    if not np.isfinite(inv).all() or not np.allclose(inv[:,:3], np.eye(4)[:3]) or not (inv[:,3,3]==1).all():
        raise ValueError("expected translation-only XCE inverse binds")
    pivots = -inv[:,3,:3]
    if list(names.values()).count("Pelvis") != 1 or len(set(names.values())) != len(indices):
        raise ValueError("expected the XCE humanoid bone names")
    for i, p in zip(indices, pivots, strict=True):
        owner = names[parents[i]] if i in parents else None
        if owner is not None and owner not in ch.joints:
            raise ValueError("expected parent-first skin order")
        local = p if owner is None else p-ch.joints[owner][1]
        if any(k in nodes[i] for k in ("matrix","scale","rotation")) or not np.allclose(
            nodes[i]["translation"],local,rtol=0,atol=1e-6
        ):
            raise ValueError("skin and node translations disagree")
        ch.joints[names[i]] = owner,p.copy()

    scene_roots = set(doc["scenes"][doc["scene"]]["nodes"])
    mesh_nodes = [(i,n) for i,n in enumerate(nodes) if "mesh" in n]
    if (
        {n["mesh"] for _,n in mesh_nodes} != set(range(len(doc["meshes"])))
        or len(mesh_nodes) != len(doc["meshes"])
        or any(
            i not in scene_roots or n.get("skin")!=0
            or any(k in n for k in ("matrix","translation","scale","rotation"))
            for i,n in mesh_nodes
        )
    ):
        raise ValueError("expected one identity-transformed skinned node per mesh")
    names_seen = set()
    for m in doc["meshes"]:
        if m["name"] in names_seen or len(m["primitives"]) != 1:
            raise ValueError("unexpected mesh layout")
        names_seen.add(m["name"])
        primitive = m["primitives"][0]
        if primitive.get("mode",4) != 4 or primitive.get("targets"):
            raise ValueError("unsupported primitive with non-triangle or morph data")
        attributes = primitive["attributes"]
        material = doc["materials"][primitive["material"]]
        base = material["pbrMetallicRoughness"]["baseColorFactor"][:3]
        ch.meshes.append({
            "name": m["name"], "material": material["name"].split(".")[-1],
            "position": read(attributes["POSITION"],"VEC3"),
            "normal": read(attributes["NORMAL"],"VEC3"),
            "uv": read(attributes["TEXCOORD_0"],"VEC2"),
            "joints": read(attributes["JOINTS_0"],"VEC4"),
            "weights": read(attributes["WEIGHTS_0"],"VEC4"),
            "triangles": read(primitive["indices"],"SCALAR").reshape(-1,3),
            "rgb": np.power(base,1/2.2), "texture": None,
        })
    if not {"OuterRobe","LegL","LegR"} <= names_seen:
        raise ValueError("robe and leg surfaces not found")

    [animation] = [a for a in doc["animations"] if a["name"]==title]
    tracks, time, offset = {},None,None
    for c in animation["channels"]:
        s = animation["samplers"][c["sampler"]]
        target = c["target"]
        if s.get("interpolation","LINEAR")!="LINEAR" or target["node"] not in names:
            raise ValueError("unsupported clip track")
        t = read(s["input"],"SCALAR").ravel()
        if time is not None and not np.array_equal(t,time):
            raise ValueError("mismatched key times")
        time = t
        k = names[target["node"]]
        if target["path"]=="rotation" and k not in tracks:
            tracks[k] = read(s["output"],"VEC4")
        elif target["path"]=="translation" and k=="Pelvis" and offset is None:
            offset = read(s["output"],"VEC3")-ch.joints[k][1]
        else:
            raise ValueError("unsupported or duplicate transform channel")
    if time is None or len(time)<2 or not np.isfinite(time).all() or (np.diff(time)<=0).any():
        raise ValueError("invalid clip timing")
    ch.clips[title] = {"time":time,"channels":tracks}
    if offset is not None:
        ch.clips[title]["root_delta"] = offset
    return ch


def linear_samples(clip, substeps):
    """Evaluate glTF LINEAR quaternion SLERP and translation LERP between baked keys."""
    if type(substeps) is not int or not 1 <= substeps <= 8:
        raise ValueError("substeps must be an integer from 1 to 8")
    if substeps == 1:
        return clip
    keys = np.asarray(clip["time"],dtype=np.float64)
    key_fractions = np.arange((len(keys)-1)*substeps+1,dtype=np.float64)/substeps
    times = np.interp(key_fractions,np.arange(len(keys)),keys)
    tracks = {}
    for name, source in clip["channels"].items():
        track = Slerp(keys,Rotation.from_quat(source))(times).as_quat()
        track[::substeps] = source
        tracks[name] = track
    result = {**clip,"time":times,"channels":tracks}
    if "root_delta" in clip:
        shifts = clip["root_delta"]
        result["root_delta"] = np.column_stack([np.interp(times,keys,row) for row in shifts.T])
    return result


def measure_robe(ch, clip="Walk", angles=(0,90,180,270), frames=None, width=400, height=640,
                 substeps=1):
    """Check requested baked keys and evenly spaced samples until the next key."""
    keys = ch.clips[clip]["time"]
    frames = tuple(range(len(keys))) if frames is None else tuple(frames)
    if not frames or any(not 0 <= i < len(keys) for i in frames) or not angles:
        raise ValueError("invalid render sample")
    rig = copy(ch)
    sampled = linear_samples(ch.clips[clip],substeps)
    rig.clips = {**ch.clips,clip:sampled}
    from premium41.motion import skin
    from premium41.render import View

    v = View(rig,size=640,aa=False)
    all_parts = v.parts
    try:
        legs = [i for i, (_,_,m) in enumerate(all_parts,1) if m["name"] in ("LegL","LegR")]
        robe = [p for p in all_parts if p[2]["name"]=="OuterRobe"]
        if len(legs)!=2 or len(robe)!=1:
            raise ValueError("required leg and robe surfaces missing")
        silhouette = robe[0][2]
        hem = silhouette["uv"][:,1] == 1
        if np.count_nonzero(hem) < 3:
            raise ValueError("no bottom UV ring to separate the open hem")
        samples = []
        indices = [
            (i,j) for i in frames
            for j in range(substeps if i<len(keys)-1 else 1)
        ]
        for i,j in indices:
            at = i*substeps+j
            pose = rig.matrices(clip,at)
            rim = skin(silhouette,pose,hem)
            if not np.allclose(rim[0],rim[-1],atol=1e-5,rtol=0):
                raise ValueError("expected a closed, ordered hem rim with a UV seam")
            rim = rim[:-1]
            hem_y = float(rim[:,1].max())
            for angle in angles:
                v.parts = all_parts
                _,_,objects,depth = v.shot(width,height,angle,clip,at,passes=True)
                v.parts = robe
                _,_,robe_obj,robe_z = v.shot(width,height,angle,clip,at,passes=True)
                mask = penetration_mask(objects,depth,robe_obj,robe_z,legs)
                span = v.shader["span"].value
                center_y = v.shader["centerY"].value
                hem_top_px = height*(0.5-(hem_y-center_y)/span)
                above, at_or_below = classify_hem(mask,hem_top_px)
                opening = open_hem_rays(at_or_below,depth,rim,angle,center_y,span)
                unexplained = mask & ~opening
                samples.append({
                    "key":i,"fraction_of_next_key":j/substeps,
                    "time_s":float(sampled["time"][at]),"angle_deg":angle,
                    "exposed_leg_px":int(unexplained.sum()),
                    "above_hem_exposed_leg_px":int(above.sum()),
                    "projected_overlap_px":int(mask.sum()),
                    "at_or_below_hem_px":int(at_or_below.sum()),
                    "open_hem_ray_px":int(opening.sum()),"hem_top_y_px":hem_top_px,
                })
    finally:
        v.parts = all_parts
        v.close()
    worst = max(samples,key=lambda d:d["exposed_leg_px"])
    return {"width":width,"height":height,"interior_inset_px":4,"depth_margin_lsb":2,
            "bone_count":len(ch.joints),"clip":clip,"substeps":substeps,"worst":worst,"samples":samples,
            "nonzero_samples":sum(x["exposed_leg_px"]>0 for x in samples),
            "nonzero_projected_overlap_samples":sum(x["projected_overlap_px"]>0 for x in samples),
            "max_at_or_below_hem_px":max(x["at_or_below_hem_px"] for x in samples),
            "max_open_hem_ray_px":max(x["open_hem_ray_px"] for x in samples)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("master",type=Path,help="produced master.json with adjacent master.glb")
    p.add_argument("--clip",default="Walk")
    p.add_argument("--angles",nargs="+",type=int,default=[0,90,180,270])
    p.add_argument("--frames",nargs="+",type=int)
    p.add_argument("--substeps",type=int,default=1,help="2 also checks each halfway LINEAR pose")
    p.add_argument("--max-pixels",type=int,help="fail above this maximum exposure not explained by verified open-hem rays")
    a=p.parse_args()
    manifest=json.loads(a.master.read_bytes())
    raw=a.master.with_name("master.glb").read_bytes()
    pin=hashlib.sha256(raw).hexdigest()
    if pin!=manifest["glb"]:
        raise ValueError("master GLB changed")
    rig=load_xce_clip(raw,float(manifest["dna"]["height"]),a.clip)
    result=measure_robe(rig,a.clip,angles=a.angles,frames=a.frames,substeps=a.substeps)
    result.update(glb_sha256=pin,profile=manifest["character_id"])
    print(json.dumps(result,indent=2,allow_nan=False))
    if a.max_pixels is not None and result["worst"]["exposed_leg_px"]>a.max_pixels:
        raise SystemExit(1)


if __name__=="__main__":
    main()
