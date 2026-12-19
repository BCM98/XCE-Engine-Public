"""Opt-in neutral adult sculpt pass on the original CC0 XCE real-female head.

An original art direction only. No image, population template, target ratio,
fabricated scan or downloaded assets. Units: metres in XCE bind space.
"""
import io

import numpy as np
from scipy.ndimage import gaussian_filter1d, label

from .face_controls import check_face_surface
from .face_target_landmarks import _front_depth, apparent_eye_openings
from .identity_face import face_normals
from .realhuman import licensed

TRIAL_ID = "female-anatomical-study-v1"


def _bell(value, centre, sigma):
    return np.exp(-((value-centre)/sigma)**2)


def _gate(value, low, high):
    t=np.clip((value-low)/(high-low),0.,1.)
    return t*t*(3.-2.*t)


def _opening(skin, globe):
    """Get source upper/lower apparent lid margin splines, not clinical canthi."""
    p=np.asarray(globe["position"],float)
    step=.2
    q=1000*p
    x0,y0=q.min(0)[:2]-1
    x1,y1=q.max(0)[:2]+1
    xs=np.arange(x0,x1+step,step)
    ys=np.arange(y0,y1+step,step)
    f=_front_depth(1000*skin["position"].astype(float),skin["triangles"],xs,ys,step)
    e=_front_depth(q,globe["triangles"],xs,ys,step)
    regions,n=label(np.isfinite(e)&(e>f+1e-5))
    if not n:
        raise ValueError("Trial needs two visibly seated eyes")
    sizes=np.bincount(regions.ravel())
    sizes[0]=0
    opening=regions==int(np.argmax(sizes))
    cols=np.flatnonzero(opening.any(axis=0))
    top=[];low=[]
    for col in cols:
        i=np.flatnonzero(opening[:,col])
        low.append(ys[i.min()]);top.append(ys[i.max()])
    if len(cols)<20:
        raise ValueError("Insufficient eye opening support")
    return xs[cols]/1000., gaussian_filter1d(top,2.)/1000., gaussian_filter1d(low,2.)/1000.


def _lid_volume(p, skin, eye):
    x,y,z=p.T
    points=np.asarray(eye["position"],float)
    centre=(points.min(0)+points.max(0))/2
    radius=np.ptp(points,axis=0)/2
    rho=np.linalg.norm((p-centre)/radius,axis=-1)
    xs,up,down=_opening(skin,eye)
    inside=(x-xs[0])/(xs[-1]-xs[0])
    fade=_gate(inside,.02,.22)*(1.-_gate(inside,.78,.98))
    upper=y-np.interp(x,xs,up)
    lower=np.interp(x,xs,down)-y
    # Tissue lies outside the opening. Keep the immediate eyelid/contact ring
    # untouched radially; build rounded lip, then subtler supra-palpebral fold.
    globe_guard=_gate(rho,1.04,1.14)
    anterior=_gate(z,centre[2]+.0005,centre[2]+.012)
    upper_form=(
        .00095*_bell(upper,.0018,.0015)
        -.00055*_bell(upper,.0060,.0020)
        +.00085*_bell(upper,.0090,.0031)
    )*_gate(upper,.00015,.0013)
    lower_form=(.00055*_bell(lower,.0019,.0022)-.00035*_bell(lower,.0065,.0034))*_gate(lower,.0002,.0017)
    return fade*globe_guard*anterior*(upper_form+lower_form),rho


def sculpt(ch):
    """Modify only known female Face positions/normals, preserving rig and UVs."""
    mesh={m["name"]:m for m in ch.meshes}
    skin=mesh["Face"]; p=np.asarray(skin["position"],float);tri=skin["triangles"]
    raw, provenance=licensed("real-female")
    with np.load(io.BytesIO(raw),allow_pickle=False) as source:
        canonical=source["position"]
        if not np.array_equal(tri,source["indices"]) or p.shape!=canonical.shape or not np.array_equal(skin["uv"],source["uv"]):
            raise ValueError("Opt-in female study requires its canonical XCE surface")
    if not 1.5<ch.height<2.0 or any(k not in mesh for k in ("OcularL","OcularR")):
        raise ValueError("Expected real-female skinned geometry")
    if not np.isfinite(p).all():
        raise ValueError("Expected a finite XCE bind mesh")
    x,y,z=p.T
    yc=np.mean([mesh["Ocular"+side]["position"][:,1].mean() for side in ("L","R")])
    level=y-yc
    side=np.abs(x)
    L,rr_l=_lid_volume(p,skin,mesh["OcularL"])
    R,rr_r=_lid_volume(p,skin,mesh["OcularR"])
    eye_guard=_gate(np.minimum(rr_l,rr_r),1.08,1.34)
    # Malar projection and a restrained sub-malar recess shape true shadows;
    # zygoma support is broad instead of moving a single smooth jaw profile.
    malar=.0026*_bell(side,.047,.023)*_bell(level,-.038,.023)*_gate(z,.021,.065)
    malar_recess=-.00135*_bell(side,.055,.020)*_bell(level,-.067,.023)*_gate(z,.031,.074)
    # Nose tip slightly softer, bridge and subnasal columns stay continuous.
    bridge=.00085*_bell(x,0.,.015)*_bell(level,-.020,.017)*_gate(z,.046,.094)
    tip=-.0021*_bell(x,0.,.016)*_bell(level,-.044,.016)*_gate(z,.065,.105)
    # Lowered transition at philtrum/sublabiale, shallow lips and chin volume.
    cupid=.0012*_bell(side,.007,.009)*_bell(level,-.080,.008)*_gate(z,.069,.091)
    lower_lip=.00145*_bell(x,0.,.019)*_bell(level,-.093,.009)*_gate(z,.072,.09)
    labiomental=-.0008*_bell(x,0.,.024)*_bell(level,-.108,.012)*_gate(z,.057,.089)
    chin=.00125*_bell(x,0.,.027)*_bell(level,-.118,.018)*_gate(z,.041,.078)
    jaw_tuck=-np.sign(x)*.0015*_bell(side,.055,.021)*_bell(level,-.090,.020)*_gate(z,.012,.063)
    ownership=np.array([name=="Head" or name.startswith("HeadSurface") for name in ch.joints])
    rigid_head=np.sum(skin["weights"]*~ownership[skin["joints"]],axis=1)<1e-7
    neck_gate=_gate(canonical[:,1],.873,.905)*rigid_head
    delta=np.stack([jaw_tuck*eye_guard,np.zeros(len(p)),
        L+R+eye_guard*(malar+malar_recess+bridge+tip+cupid+lower_lip+labiomental+chin)],axis=1)*neck_gate[:,None]
    q=np.float32(p+delta)
    # UV duplicate vertices share the same geometric result; triangle
    # orientation and area are checked without resizing or re-meshing.
    check_face_surface(p,q,tri)
    before=apparent_eye_openings(ch)
    old_skin=skin["position"]; old_normal=skin["normal"]
    new_normal=face_normals(canonical,q,tri)
    moved=np.any(q!=old_skin,axis=1)
    adjacent=np.unique(tri[moved[tri].any(axis=1)])
    keep=np.zeros(len(p),dtype=bool)
    keep[adjacent]=True
    _,weld=np.unique(canonical,axis=0,return_inverse=True)
    keep=np.isin(weld,weld[keep]) & rigid_head
    updates=old_normal.copy()
    updates[keep]=new_normal[keep]
    skin["position"]=q
    skin["normal"]=updates
    after=apparent_eye_openings(ch)
    if (not before or not after or any(abs(after[k][side]-before[k][side])>1.2
         for k in before for side in before[k])):
        skin["position"]=old_skin
        skin["normal"]=old_normal
        raise ValueError("Anatomical pass edited the eye aperture outside the trial guard")
    shift=np.linalg.norm(q-old_skin,axis=1)*1000
    return {
        "id": TRIAL_ID, "scope": "opt-in visual study of one neutral fictional adult; not a scan",
        "head_asset_sha256":provenance["head_asset_sha256"],
        "unchanged": ["topology","indices","uv","textures","ocular geometry","body","joints","skin weights","animations"],
        "face_vertices":len(p),"face_triangles":len(tri),
        "vertices_moved_over_tenth_mm":int(np.count_nonzero(shift>.1)),
        "maximum_face_shift_mm":float(shift.max()),
        "non_head_vertices_moved":int(np.count_nonzero(shift[~rigid_head])),
        "source_apparent_eye_openings_mm":before,"trial_apparent_eye_openings_mm":after,
    }
