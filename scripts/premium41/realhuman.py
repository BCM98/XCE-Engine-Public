
"""Licensed, pinned anatomical head/neck + original XCE rig and garments.

No input photo, hosted AI, extension or network access. Both profiles generate
the same trusted local handoff contract as the original procedural examples.
"""
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .face_controls import FeatureWarp, check_face_surface, validate_features
from .identity_face import FaceWarp, face_normals
from .mesh import egg
from .ocular import ocular_albedo
from .scalp_clip import clip_scalp

DATA = Path(__file__).resolve().parents[2] / "recipes" / "real-human"
REAL_PROFILES = ("real-female", "real-male")


def licensed(profile):
    if profile not in REAL_PROFILES:
        raise ValueError("unknown adult profile")
    info = json.loads((DATA / "manifest.json").read_text(encoding="utf8"))
    record = info["files"][profile.removeprefix("real-")]
    name = profile.removeprefix("real-") + ".npz"
    if record["file"] != name:
        raise ValueError("unknown local head asset")
    raw = (DATA / name).read_bytes()
    if not 0 < len(raw) < 2_000_000 or hashlib.sha256(raw).hexdigest() != record["sha256"]:
        raise ValueError("anatomical asset digest mismatch")
    return raw, {
        "mode": "NO AI",
        "license": info["license"],
        "upstream": info["upstream"],
        "source_sha256": info["source_sha256"],
        "morph_sha256": record["morph_sha256"],
        "head_asset_sha256": record["sha256"],
        "scope": info["scope"],
        "approved": False,
    }


def indexed(ch, name, p, n, uv, triangles, texture, material, source):
    coordinates = np.asarray(p, dtype=np.float32)
    if coordinates.ndim != 2 or coordinates.shape[1:] != (3,) or not len(triangles):
        raise ValueError("invalid licensed mesh")
    j = np.zeros((len(coordinates), 4), np.uint16)
    j[:, 0] = list(ch.joints).index("Head")
    w = np.zeros((len(coordinates), 4), np.float32)
    w[:, 0] = 1
    if len(uv) != len(p) or len(n) != len(p) or np.max(triangles) >= len(p):
        raise ValueError("invalid corner attributes")
    ch.meshes.append({
        "name": name, "material": material, "source": source,
        "rgb": np.ones(3), "texture": texture,
        "position": coordinates * np.float32(ch.height), "normal": np.asarray(n, dtype=np.float32),
        "uv": np.asarray(uv, dtype=np.float32), "triangles": np.asarray(triangles, dtype="<u4"),
        "joints": j, "weights": w,
    })


def shape(ch, profile, raw, *, identity=None, features=None):
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        arrays=("position","normal","uv","indices","eyes","eye_scale","base_color")
        if set(data.files) != set(arrays):
            raise ValueError("invalid anatomical asset layout")
        p,n,u,tri,eyes,eye_radii,albedo=(data[k] for k in arrays)
    if not 8000 < len(tri) < 8800 or len(p)>7800 or albedo.shape!=(768,768,3):
        raise ValueError("anatomical geometry outside budget")
    base_p = p
    features = validate_features(features)
    warp = FaceWarp(profile, identity, eyes, eye_radii) if identity is not None else None
    if warp is not None:
        p, n = warp.skin(base_p, tri)
    edit = None
    if features:
        fitted_eyes = warp.points(eyes) if warp is not None else eyes
        edit = FeatureWarp(profile, features, fitted_eyes, eye_radii)
        candidate = edit.points(p).astype(np.float32)
        check_face_surface(p, candidate, tri)
        p = candidate
        n = face_normals(base_p, p, tri)
    ch.meshes[:]=[m for m in ch.meshes if m["name"] not in {"Face", "NeckBase"}]
    indexed(ch,"Face",p,n,u,tri,albedo,"skin","MPFB adult anatomy CC0; original XCE pigment")
    skin=ch.meshes[-1]
    t=np.clip((base_p[:,1]-.838)/.045,0,1)
    t=t*t*(3-2*t)
    skin["joints"][:,1]=list(ch.joints).index("Neck")
    skin["weights"][:,0]=t
    skin["weights"][:,1]=1-t
    skin["normal_tex"] = detail_normal(256, "skin")
    # Scalp surface follows the existing 3D cranial shape, not pigment painted on the skin.
    # The vertex contour sweeps asymmetrically into the unchanged animated back tresses.
    eye_y=float(eyes[1,1])
    front=np.clip((base_p[:,2]+.028)/.090,0,1)
    hairline=eye_y-.050+.095*front**.65+.005*np.sin(48*base_p[:,0]+.65)
    scalp_p, scalp_n, scalp_uv, scalp_tri=clip_scalp(p,n,u,tri,(base_p[:,1]-hairline).copy())
    rich_hair=np.zeros((272,320,3),dtype=float)
    y,x=np.mgrid[:272,:320]; grain=np.sin(.41*x+.071*y+1.3*np.sin(y*.025))
    sheen=4*np.exp(-((y-120-18*np.sin(.025*x))/48)**2)
    palette=np.array([36,29,32] if profile=="real-female" else [27,25,30])
    rich_hair[:]=palette
    rich_hair+= (grain*5+sheen)[...,None]
    indexed(ch,"Scalp_Swept",scalp_p+.0015*scalp_n,scalp_n,scalp_uv,scalp_tri,
            np.uint8(np.clip(rich_hair,0,255)),"hair","Original root-cap design on MPFB CC0 head")
    ch.meshes[-1]["normal_tex"] = detail_normal(256,"hair")
    # Sphere mesh uses -pi..pi; texture function origin is 0..2*pi. Align visible iris to +Z.
    irises=np.roll(ocular_albedo("#674832" if profile=="real-female" else "#50382F", size=256),128,axis=1)
    irises[:,0]=irises[:,-1]
    for suffix,location in zip(("L","R"),eyes):
        globe = egg(location,eye_radii,18,30)
        if warp is not None:
            globe = warp.points(globe)
        if edit is not None:
            globe = edit.points(globe, globe=True)
        ch.surface("Ocular"+suffix,globe,[255,255,255],
                   "Head",irises,"eye","XCE original 3D eyes fitted to morphed MPFB sockets")
    for m in ch.meshes:
        if m["material"]=="silk" and m["texture"] is not None:
            m["normal_tex"]=detail_normal(256,"silk")
        if m["name"].startswith("Tress"):
            m["normal_tex"]=detail_normal(256,"hair")
    garment_seams(ch, profile)
    ch.look="studio-soft"


def detail_normal(size,kind):
    # Unlit tangent-space microsurface. Constant map ID per fabric generation is deduplicated later.
    y,x=np.mgrid[:size,:size]
    rng=np.random.default_rng(88)
    if kind=="skin":
        h=np.asarray(Image.fromarray(np.uint8(rng.uniform(5,250,(size,size)))).filter(
            ImageFilter.GaussianBlur(.78)),dtype=float)/255
        strength=.12
    elif kind=="hair":
        h=.4*np.sin(2*np.pi*x/8+.39*np.sin(2*np.pi*y/size))+.08*np.sin(2*np.pi*x/19)
        strength=.21
    else:
        h=.28*np.sin(2*np.pi*x/8)*np.cos(2*np.pi*y/8)+.11*np.sin(2*np.pi*x/16+2*np.pi*y/24)
        strength=.24
    dy,dx=np.gradient(h)
    n=np.stack((-strength*dx,strength*dy,np.ones_like(h)),axis=-1)
    n/=np.linalg.norm(n,axis=-1,keepdims=True)
    return np.uint8(np.clip(np.rint((n*.5+.5)*255),0,255))

def garment_seams(ch, profile):
    # Two narrow overlapping woven lapels, UV-fixed to the authored garment.
    # Sample the exact robe parametric grid; don't add collision or simulate cloth.
    robe=next(m for m in ch.meshes if m["name"]=="OuterRobe")
    body=(robe["position"].reshape(111,129,3)/ch.height).astype(float)
    angles=np.linspace(-np.pi,np.pi,129)
    rows=body[:,64,1]
    from .forms import torso_binding
    binding = torso_binding() + [("Drape", .75)]
    female=profile=="real-female"
    for s in (-1,1):
        tt=np.linspace(0,1,54)
        across=np.linspace(-1,1,7)
        y=.844-tt*(.175+.028*(s>0))
        fold=np.power(tt,.78)
        curve=s*(.42-.67*fold)+(s>0)*.07
        w=(.032+.072*np.sin(np.pi*(tt*.89+.07)))*(1-.62*tt**4)
        p=np.empty((len(tt),len(across),3))
        for i in range(len(tt)):
            upper=np.searchsorted(-rows,-y[i])
            upper=int(np.clip(upper,1,len(rows)-1));lower=upper-1
            frac=(rows[lower]-y[i])/(rows[lower]-rows[upper])
            line=body[lower]*(1-frac)+body[upper]*frac
            a=curve[i]+w[i]*across
            for axis in range(3):p[i,:,axis]=np.interp(a,angles,line[:,axis])
            p[i,:,2]+=.0014+.00028*(s>0)+.00026*np.cos(across*np.pi)
        h,width=256,64
        yy,xx=np.mgrid[:h,:width]
        palette=np.asarray([146,158,180] if female else [76,71,74],dtype=float)
        gold=np.asarray([192,159,108],dtype=float)
        seam=(np.abs(xx-5)<1.3)|(np.abs(xx-width+6)<1.5)
        fig=(np.abs(xx-width*.49-8*np.sin(yy*.17))<1.15)
        mix=.86*seam+.28*fig
        variation=1+.025*np.sin(xx*.64+yy*.42)+.018*np.cos(xx*.77-yy*.43)
        texture=np.uint8(np.clip((palette[None,None,:]*(1-mix[...,None])+gold[None,None,:]*mix[...,None])*variation[...,None],0,255))
        ch.surface("WovenLapel"+("L" if s>0 else "R"),p,[255,255,255],binding,texture,"silk","Original XCE garment; 3D overlap on main robe")
        ch.meshes[-1]["normal_tex"]=detail_normal(256,"silk")
