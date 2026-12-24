"""Offline V9 GLB registration. No reconstruction, external URI fetch or inferred rig.

A draw is a scene node instance and primitive; role assignments come from the
artist, never a guess from a node/material name. A baked/fused mesh remains
fused, including at the highest texture quality. Binary accessor payloads
are never rewritten by material/weight edits.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import struct
from pathlib import Path

TIERS = ("low", "medium", "high", "ultra")
ROLES = {"fused", "body", "face", "eyes", "teeth", "hair", "garment", "accessory", "other"}
MAX_GLB = 512 * 1024 * 1024
MAX_JSON = 2 * 1024 * 1024


def sha(b):
    return hashlib.sha256(b).hexdigest()


def _read(f, limit):
    f = Path(f)
    if f.is_symlink() or not f.is_file() or f.stat().st_size > limit:
        raise ValueError("Expected a local regular file within size limit")
    return f.read_bytes()


def _json(b):
    def pairs(items):
        out = dict(items)
        if len(out) != len(items):
            raise ValueError("Duplicate JSON key")
        return out
    def bad(s):
        raise ValueError("Non-finite JSON number")
    return json.loads(b, object_pairs_hook=pairs, parse_constant=bad)


def _dump(x):
    return (json.dumps(x, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _split(b):
    if len(b) < 28 or len(b) > MAX_GLB or b[:4] != b"glTF" or struct.unpack_from("<II", b, 4) != (2, len(b)):
        raise ValueError("Expected GLB version 2")
    pos, chunks = 12, []
    while pos < len(b):
        if pos + 8 > len(b):
            raise ValueError("Truncated chunk header")
        size, kind = struct.unpack_from("<I4s", b, pos)
        pos += 8
        if size % 4 or size > len(b) - pos:
            raise ValueError("Invalid GLB chunk extent")
        chunks.append((kind, b[pos:pos + size]))
        pos += size
    if [x[0] for x in chunks] != [b"JSON", b"BIN\0"]:
        raise ValueError("Only self-contained JSON+BIN GLB is supported")
    d = _json(chunks[0][1])
    buf = chunks[1][1]
    if not isinstance(d, dict) or d.get("asset", {}).get("version") != "2.0":
        raise ValueError("Expected glTF 2.0 document")
    if len(d.get("buffers", [])) != 1 or "uri" in d["buffers"][0]:
        raise ValueError("Only an embedded single buffer is allowed")
    n = d["buffers"][0].get("byteLength")
    if type(n) != int or not 0 <= len(buf) - n <= 3:
        raise ValueError("Invalid BIN extent")
    return d, buf


def _pack(d, buf):
    j = json.dumps(d, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    j += b" " * (-len(j) % 4)
    buf += b"\0" * (-len(buf) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28 + len(j) + len(buf), len(j), b"JSON")
            + j + struct.pack("<I4s", len(buf), b"BIN\0") + buf)


def _idx(arr, i, what):
    if type(i) != int or not 0 <= i < len(arr):
        raise ValueError("Invalid " + what + " index")
    return arr[i]


def _finite(v):
    return type(v) in (float, int) and math.isfinite(v)


def inspect_blob(blob):
    d, buf = _split(blob)
    views, acs, nodes = (d.get(k, []) for k in ("bufferViews", "accessors", "nodes"))
    meshes, mats, skins = (d.get(k, []) for k in ("meshes", "materials", "skins"))
    images, textures = (d.get(k, []) for k in ("images", "textures"))
    # Views, including sparse views, always address the original embedded buffer.
    logical = d["buffers"][0]["byteLength"]
    for v in views:
        o, n = v.get("byteOffset", 0), v.get("byteLength")
        if v.get("buffer") != 0 or type(o) != int or type(n) != int or o < 0 or n <= 0 or o+n > logical:
            raise ValueError("Invalid bufferView extent")
    sizes = {5120:1,5121:1,5122:2,5123:2,5125:4,5126:4}
    shapes = {"SCALAR":(1,1),"VEC2":(2,1),"VEC3":(3,1),"VEC4":(4,1),"MAT2":(2,2),"MAT3":(3,3),"MAT4":(4,4)}
    for a in acs:
        scalar, t, n = sizes.get(a.get("componentType")), shapes.get(a.get("type")), a.get("count")
        if not scalar or not t or type(n) != int or n < 1:
            raise ValueError("Invalid accessor")
        rows,cols = t
        elem = (scalar*rows if cols == 1 else (scalar*rows+3)//4*4) * cols
        def bounds(x, count, width, stridable):
            v = _idx(views, x.get("bufferView"), "accessor view")
            o = x.get("byteOffset", 0)
            stride = v.get("byteStride", width) if stridable else width
            if type(o) != int or type(stride) != int or o < 0 or stride < width or o+(count-1)*stride+width > v["byteLength"]:
                raise ValueError("Accessor exceeds bufferView")
        if "bufferView" in a:
            bounds(a,n,elem,True)
        if "sparse" in a:
            s = a["sparse"]; count = s["count"]; ind = s["indices"]
            if (type(count) != int or not 1 <= count <= n or ind.get("componentType") not in (5121,5123,5125)):
                raise ValueError("Invalid sparse accessor")
            stride = sizes[ind["componentType"]]
            bounds(ind,count,stride,False); bounds(s["values"],count,elem,False)
            vw = views[ind["bufferView"]]; off = vw.get("byteOffset",0)+ind.get("byteOffset",0)
            fmt = {1:"B",2:"H",4:"I"}[stride]
            prev = -1
            for (ix,) in struct.iter_unpack("<"+fmt,memoryview(buf)[off:off+count*stride]):
                if not prev < ix < n: raise ValueError("Invalid sparse index order/range")
                prev = ix
    img = []
    for i in images:
        if "uri" in i: raise ValueError("External and data image URIs are unsupported")
        v = _idx(views,i.get("bufferView"),"image bufferView")
        o = v.get("byteOffset",0); n = v["byteLength"]
        img.append({"mime":i.get("mimeType"),"bytes":n,"sha256":sha(memoryview(buf)[o:o+n])})
    for tex in textures:
        if "source" in tex: _idx(images,tex["source"],"image")
    for tex in textures:
        if "sampler" in tex: _idx(d.get("samplers",[]), tex["sampler"], "sampler")
        for ext in ("KHR_texture_basisu", "EXT_texture_webp", "MSFT_texture_dds"):
            if ext in tex.get("extensions",{}):
                _idx(images,tex["extensions"][ext].get("source"),"extension image")
    def texture_slots(item):
        found=[]
        for key,val in item.items():
            if not isinstance(val,dict): continue
            if key.endswith("Texture") and "index" in val:
                _idx(textures,val["index"],"material texture")
                found.append({"slot":key,"texture":val["index"],"texcoord":val.get("extensions",{}).get("KHR_texture_transform",{}).get("texCoord",val.get("texCoord",0))})
            else: found.extend(texture_slots(val))
        return found
    slots=[texture_slots(m) for m in mats]
    scenes = d.get("scenes",[])
    s = d.get("scene",0)
    root = _idx(scenes,s,"active scene").get("nodes",[])
    active = []
    stack = list(reversed(root))
    seen = set()
    while stack:
        i = stack.pop(); node = _idx(nodes,i,"scene node")
        if i in seen: raise ValueError("Cycle or repeated node in active scene")
        seen.add(i); active.append(i); stack.extend(reversed(node.get("children",[])))
    draws = {}
    for i in active:
        node = nodes[i]
        if "mesh" not in node: continue
        mi = node["mesh"]; mesh = _idx(meshes,mi,"mesh")
        si = node.get("skin")
        if si is not None:
            sk = _idx(skins,si,"skin")
            for j in sk["joints"]: _idx(nodes,j,"skin joint")
            if "inverseBindMatrices" in sk: _idx(acs,sk["inverseBindMatrices"],"inverse bind matrices")
        for pi, p in enumerate(mesh["primitives"]):
            attrs = p["attributes"]
            for a in attrs.values(): _idx(acs,a,"attribute")
            a = _idx(acs,attrs.get("POSITION"),"position")
            vi = a["count"]; count = _idx(acs,p["indices"],"indices")["count"] if "indices" in p else vi
            mode = p.get("mode",4)
            targets = p.get("targets",[])
            for target in targets:
                for ix in target.values(): _idx(acs,ix,"morph accessor")
            names = mesh.get("extras",{}).get("targetNames",[])
            if len(names)!=len(targets) or any(not isinstance(k,str) or not k for k in names) or len(set(names))!=len(names):
                names = []
            m = _idx(mats,p["material"],"material") if "material" in p else {}
            draws[f"n{i}/p{pi}"] = {"node":i,"mesh":mi,"primitive":pi,"name":node.get("name",""),"material":p.get("material"),
                "skin":si,"mode":mode,"vertices":vi,"triangles":count//3 if mode==4 else max(0,count-2) if mode in (5,6) else 0,
                "attributes":sorted(attrs),"morph_count":len(targets),"named_morphs":names,"alpha_mode":m.get("alphaMode","OPAQUE")}
    if not draws: raise ValueError("No active character draws")
    graph={str(i):{k:nodes[i][k] for k in ("matrix","translation","rotation","scale","children","mesh","skin","weights") if k in nodes[i]} for i in active}
    for anim in d.get("animations",[]):
        for sampler in anim["samplers"]:
            _idx(acs,sampler.get("input"),"animation input")
            _idx(acs,sampler.get("output"),"animation output")
        for c in anim["channels"]:
            _idx(anim["samplers"],c.get("sampler"),"animation sampler")
            if "node" in c["target"]: _idx(nodes,c["target"]["node"],"animation target")
    return {"scene_graph":graph,"material_textures":slots,"skin_joints":[sk["joints"] for sk in skins],
        "schema":"xce.authored-inspection/9","source_sha256":sha(blob),"scene":s,"active_nodes":active,"draws":draws,
        "embedded_images":img,"materials":len(mats),"skins":len(skins),"animations":len(d.get("animations",[])),
        "note":"Counts report active node instances; mapping editable roles requires an artist. Not a Khronos conformance certificate."}


def mapped(blob, mapping):
    report = inspect_blob(blob)
    if not isinstance(mapping,dict) or set(mapping) != {"source_sha256","license","origin","roles"}:
        raise ValueError("Mapping needs source_sha256, license, origin, roles")
    if mapping["source_sha256"] != sha(blob) or not all(isinstance(mapping[k],str) and mapping[k].strip() for k in ("license","origin")):
        raise ValueError("Missing or mismatched source provenance")
    roles = mapping["roles"]
    if not isinstance(roles,dict) or set(roles)!=set(report["draws"]) or any(not isinstance(v,str) or v not in ROLES for v in roles.values()):
        raise ValueError("Map each active draw exactly once to an explicit role")
    return report


def register(source, directory, mapping):
    blob = _read(source,MAX_GLB); report = mapped(blob,mapping)
    directory = Path(directory)
    directory.mkdir()
    with (directory/"source.glb").open("xb") as f: f.write(blob)
    with (directory/"mapping.json").open("xb") as f: f.write(_dump(mapping))
    record = {"schema":"xce.authored-registration/9","source_sha256":sha(blob),"mapping_sha256":sha(_dump(mapping)),"draws":report["draws"]}
    with (directory/"manifest.json").open("xb") as f: f.write(_dump(record))
    return record


def replay(directory, recipe=None, quality=None):
    directory = Path(directory)
    if directory.is_symlink(): raise ValueError("Symlinks not allowed")
    b = _read(directory/"source.glb",MAX_GLB)
    raw = _read(directory/"mapping.json",MAX_JSON); mapping = _json(raw)
    manifest = _json(_read(directory/"manifest.json",MAX_JSON))
    if manifest.get("schema")!="xce.authored-registration/9" or manifest.get("source_sha256")!=sha(b) or manifest.get("mapping_sha256")!=sha(raw):
        raise ValueError("Registration bytes differ from manifest")
    report = mapped(b,mapping)
    if report["draws"] != manifest.get("draws"):
        raise ValueError("Registered scene inventory changed")
    r = {} if recipe is None else recipe
    if not isinstance(r,dict) or set(r)-{"colors","weights"}: raise ValueError("Unknown authored recipe field")
    colors, weights = r.get("colors",{}), r.get("weights",{})
    if not isinstance(colors,dict) or not isinstance(weights,dict): raise ValueError("Expected object edits")
    src_sha = sha(b)
    if colors or weights:
        d,buf = _split(b); dup = {}
        for addr,color in sorted(colors.items()):
            draw = report["draws"].get(addr)
            # No separate skin, face or textile sliders on a fused scan.
            if not draw or mapping["roles"][addr] in ("fused","other") or draw["material"] is None:
                raise ValueError("No isolated editable material on draw "+addr)
            if not isinstance(color,list) or len(color)!=3 or not all(_finite(c) and 0<=c<=1 for c in color):
                raise ValueError("Color is three linear RGB factors in [0,1]")
            ni = draw["node"]
            if ni not in dup:
                mi = len(d["meshes"]); d["meshes"].append(copy.deepcopy(d["meshes"][draw["mesh"]]))
                d["nodes"][ni]["mesh"]=mi; dup[ni]=mi
            p = d["meshes"][dup[ni]]["primitives"][draw["primitive"]]
            m = copy.deepcopy(d["materials"][p["material"]]); pbr = m.setdefault("pbrMetallicRoughness",{})
            old = pbr.get("baseColorFactor",[1,1,1,1]); pbr["baseColorFactor"] = [*color,old[3]]
            p["material"] = len(d["materials"]); d["materials"].append(m)
        for node_key, edits in sorted(weights.items()):
            selected = [v for k,v in report["draws"].items() if k.split("/")[0]==node_key]
            if not selected or not isinstance(edits,dict) or not edits: raise ValueError("Unknown or empty morph node")
            names = selected[0]["named_morphs"]
            if not names or any(x["named_morphs"] != names for x in selected): raise ValueError("No named aligned morph targets")
            ni = selected[0]["node"]; no = d["nodes"][ni]; me = d["meshes"][no["mesh"]]
            w = list(no.get("weights",me.get("weights",[0.0]*len(names))))
            if len(w)!=len(names): raise ValueError("Wrong morph weight count")
            for k,x in edits.items():
                if k not in names or not _finite(x) or not -1<=x<=1: raise ValueError("Invalid morph name or weight")
                w[names.index(k)] = x
            no["weights"]=w
        b = _pack(d,buf)
    q = None
    if quality is not None:
        from .workshop_authored_quality_v9 import apply_authored_quality
        b,q = apply_authored_quality(b,quality)
    return b,{"schema":"xce.authored-replay/9","source_sha256":src_sha,"output_sha256":sha(b),
              "source_byte_exact":sha(b)==src_sha,"recipe":r,"quality_receipt":q}


def add_parsers(sub):
    auth = sub.add_parser("authored-character",help="Inspect, register and replay an artist-authored self-contained GLB").add_subparsers(dest="op",required=True)
    auth.add_parser("inspect").add_argument("source",type=Path)
    reg = auth.add_parser("register"); reg.add_argument("source",type=Path); reg.add_argument("directory",type=Path); reg.add_argument("--mapping",type=Path,required=True)
    rep = auth.add_parser("replay"); rep.add_argument("directory",type=Path); rep.add_argument("output",type=Path); rep.add_argument("--recipe",type=Path); rep.add_argument("--quality",choices=TIERS)
    native = sub.add_parser("native-person",help="Build the opt-in XCE V9 character").add_subparsers(dest="op",required=True)
    native.add_parser("spec"); native.add_parser("preset").add_argument("--quality",choices=TIERS)
    exp = native.add_parser("export"); exp.add_argument("recipe",type=Path); exp.add_argument("output",type=Path)


def dispatch_v9(a):
    if a.action == "authored-character":
        if a.op=="inspect": return inspect_blob(_read(a.source,MAX_GLB))
        if a.op=="register": return register(a.source,a.directory,_json(_read(a.mapping,MAX_JSON)))
        b,record = replay(a.directory,_json(_read(a.recipe,MAX_JSON)) if a.recipe else None,a.quality)
    else:
        from . import workshop_native_sample_v9 as native
        if a.op=="spec": return {"levels":list(TIERS),"default_recipe":native.normalize(copy.deepcopy(native.DEFAULT))}
        if a.op=="preset":
            recipe = copy.deepcopy(native.DEFAULT)
            if a.quality: recipe["quality"]=a.quality
            return native.normalize(recipe)
        b,record = native.build_native_sample(_json(_read(a.recipe,MAX_JSON)))
    with a.output.open("xb") as f: f.write(b)
    return record
