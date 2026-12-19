"""Bind coarse reference neighborhood samples to the licensed XCE head."""
from functools import lru_cache
import io
import numpy as np
from .realhuman import licensed


def _ray(p, tri, x, y):
    a,b,c = p[tri].transpose(1,0,2)
    ab,ac = b-a,c-a
    dx,dy = x-a[:,0],y-a[:,1]
    det = ab[:,0]*ac[:,1]-ab[:,1]*ac[:,0]
    with np.errstate(divide="ignore",invalid="ignore"):
        u = (dx*ac[:,1]-dy*ac[:,0])/det
        v = (ab[:,0]*dy-ab[:,1]*dx)/det
    idx = np.flatnonzero((abs(det)>1e-12)&(u>=-1e-7)&(v>=-1e-7)&(u+v<=1+1e-7))
    if not len(idx):
        return None
    i = idx[np.argmax(a[idx,2]+ab[idx,2]*u[idx]+ac[idx,2]*v[idx])]
    weight = np.clip([1-u[i]-v[i],u[i],v[i]],0,1)
    return tri[i],weight/weight.sum()


@lru_cache(maxsize=2)
def _reference(profile):
    raw, provenance = licensed(profile)
    with np.load(io.BytesIO(raw),allow_pickle=False) as d:
        p,tri,eye = d["position"].astype(float),d["indices"],d["eyes"]
    ex,ey = abs(float(eye[0,0])),float(eye[0,1])
    x,y,z = p.T
    mid = np.flatnonzero((abs(x)<.003)&(y>ey-.039)&(y<ey-.009))
    tip = y[mid[np.argmax(z[mid])]]
    samples = {
        "nasal_bridge":_ray(p,tri,0,ey+.003),
        "subnasal_patch":_ray(p,tri,0,tip-.015),
    }
    for side,sign in (("L",1),("R",-1)):
        ear = np.flatnonzero((sign*x>.041)&(z<.001)&(z>-.031)&(abs(y-ey+.015)<.028))
        if len(ear):
            for name,axis,direction in (("upper",1,1),("lower",1,-1),("front",2,1),("rear",2,-1)):
                idx = ear[np.argmax(direction*p[ear,axis])]
                samples[f"ear_{name}_{side}"] = (np.array([idx]),np.array([1.]))
        for name,xx,yy in (
            ("orbital_outer",ex+.013,ey),("orbital_inner",ex-.011,ey),
            ("alar_patch",.011,tip-.008),("lip_patch",.017,tip-.031),
            ("upper_lip_patch",.005,tip-.025),("lower_lip_patch",.005,tip-.037),
        ):
            samples[f"{name}_{side}"] = _ray(p,tri,sign*xx,yy)
    return {k:v for k,v in samples.items() if v is not None},tri,len(p),provenance["head_asset_sha256"]


def reference_points(ch, profile):
    samples,tri,count,source = _reference(profile)
    m = next((m for m in ch.meshes if m["name"]=="Face"),None)
    if m is None:
        raise ValueError("face target report needs actual XCE skin geometry")
    p = np.asarray(m["position"],dtype=float)
    if p.shape!=(count,3) or not np.array_equal(m["triangles"],tri):
        raise ValueError("face target report requires pinned XCE face topology")
    if not np.isfinite(p).all() or np.ptp(p)>3 or not .08 < np.ptp(p[:,1]) < .35:
        raise ValueError("face positions must use finite XCE bind-space metres")
    return p,{key:w @ p[idx] for key,(idx,w) in samples.items()},source


def _front_depth(p, triangles, xs, ys, step):
    out = np.full((len(ys),len(xs)),-np.inf)
    for a,b,c in p[triangles]:
        box = np.array([a,b,c])
        x0,y0 = np.maximum(np.ceil((box.min(axis=0)[:2]-[xs[0],ys[0]])/step).astype(int),0)
        x1,y1 = np.minimum(np.floor((box.max(axis=0)[:2]-[xs[0],ys[0]])/step).astype(int)+1,
                           (len(xs),len(ys)))
        if x0>=x1 or y0>=y1:
            continue
        e,f = b-a,c-a
        det = e[0]*f[1]-e[1]*f[0]
        if abs(det)<1e-10:
            continue
        dx = xs[None,x0:x1]-a[0]
        dy = ys[y0:y1,None]-a[1]
        u = (dx*f[1]-dy*f[0])/det
        v = (e[0]*dy-e[1]*dx)/det
        valid = (u>=-1e-8)&(v>=-1e-8)&(u+v<=1+1e-8)
        dst = out[y0:y1,x0:x1]
        np.maximum(dst,np.where(valid,a[2]+u*e[2]+v*f[2],-np.inf),out=dst)
    return out


def apparent_eye_openings(ch, face_id="Face"):
    """Both actual integrated eye meshes; no guess about left/right symmetry."""
    from scipy.ndimage import label

    by_name = {m["name"]: m for m in ch.meshes}
    skin = by_name[face_id]
    skin_mm = np.asarray(skin["position"],float)*1000
    step = .2
    x_edges = {}
    dimensions = {}
    for suffix in ("L","R"):
        eye = by_name.get("Ocular"+suffix)
        if eye is None:
            return {}
        p = np.asarray(eye["position"],float)*1000
        if p.ndim!=2 or p.shape[1]!=3 or not np.isfinite(p).all() or not 3<np.ptp(p[:,0])<65 or not 3<np.ptp(p[:,1])<65:
            return {}
        side = "L" if float(np.mean(p[:,0])) > 0 else "R"
        if side in x_edges:
            return {}
        x0,y0 = p.min(0)[:2]-1
        x1,y1 = p.max(0)[:2]+1
        xs = np.arange(x0,x1+step,step)
        ys = np.arange(y0,y1+step,step)
        front = _front_depth(skin_mm,skin["triangles"],xs,ys,step)
        globe = _front_depth(p,eye["triangles"],xs,ys,step)
        regions,n = label(np.isfinite(globe)&(globe>front+1e-5))
        if not n:
            return {}
        counts = np.bincount(regions.ravel())
        counts[0]=0
        yy,xx = np.nonzero(regions==counts.argmax())
        if len(yy)<25:
            return {}
        x_edges[side] = (xs[xx.min()]-step*.5,xs[xx.max()]+step*.5)
        dimensions[side] = ((xx.max()-xx.min()+1)*step,(yy.max()-yy.min()+1)*step)
    gap = max(x_edges["L"][0]-x_edges["R"][1],0)
    return {
        "eye_width_mm":{s:v[0] for s,v in dimensions.items()},
        "eye_height_mm":{s:v[1] for s,v in dimensions.items()},
        "inner_eye_gap_mm":{"mid":gap},
    }
