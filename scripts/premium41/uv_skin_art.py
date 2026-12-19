"""Procedural adult portrait skin, baked in the actual XCE UV frame.

No photograph, downloaded image, path lookup or model is required. Maps are
original artistic parameters; they are not measured skin or baked occlusion.
"""
import numpy as np


def _ramp(lo, hi, arg):
    t = np.clip((arg-lo)/(hi-lo), 0., 1.)
    return t*t*(3.-2.*t)


def _regions(positions, eyes):
    center=eyes.mean(0)
    scale=np.linalg.norm(eyes[0]-eyes[1])/.062
    x,y,z=((positions-center)/scale).T
    # XCE axes: x horizontal, y height, z anterior. Keep pigments off the back.
    front=_ramp(-.010,.023,z)
    gauss=lambda a,b:np.exp(-a*a-b*b)
    nose=gauss(x/.012,(y+.024)/.026)*front
    cheek=gauss((np.abs(x)-.035)/.022,(y+.020)/.024)*front
    forehead=gauss(x/.042,(y-.028)/.034)*front
    temple=gauss((np.abs(x)-.066)/.022,(y-.010)/.029)*front
    mouth=gauss(x/.023,(y+.051-.003*(1.-abs(x)/.025))/.0056)*front
    dip=np.zeros_like(x)
    brows=np.zeros_like(x)
    for center in ((eyes-eyes.mean(0))/scale):
        sx=1. if center[0]>=0 else -1.
        d=(x-center[0])*sx
        t=np.clip((d+.016)/.033,0,1)
        bow=center[1]+.0158 + .004*np.sin(2.9*t) - .0017*t
        taper=_ramp(-.017,-.012,d)*(1.-_ramp(.014,.020,d))
        hairs=.43+.55*np.power((.5+.5*np.sin(690*d+190*(y-bow))) ,1.7)
        bows=gauss(np.zeros_like(x),(y-bow)/(.0013+.00036*np.sin(np.pi*t))) * taper * hairs
        brows=np.maximum(brows,bows)
        dip=np.maximum(dip,gauss((x-center[0])/.018,(y-center[1])/.010))
    brows*=.58*front
    rough=np.clip(.527-.139*nose-.061*forehead+.037*cheek+.029*temple-.046*mouth-.017*dip*front,.34,.62)
    skin=np.tile([176.,130.,108.],(len(x),1))
    skin+=cheek[:,None]*[5.,-6.,-3.]
    skin+=forehead[:,None]*[6.,7.,8.]
    skin+=nose[:,None]*[-.5,-3.,-3.]
    skin+=dip[:,None]*front[:,None]*[-7.,-9.,-7.]
    skin+=mouth[:,None]*[3.,-26.,-23.]
    skin+=temple[:,None]*[-6.,-5.,-2.]
    mot=np.sin(131*x+46*y+21*z)*np.sin(97*y-45*z)+.34*np.sin(353*x+222*y-87*z)
    skin+=mot[:,None]*np.array([1.8,1.45,1.28])[None,:]
    skin*=(1-brows[:,None])
    skin+=brows[:,None]*[65.,41.,32.]
    return np.rint(np.clip(skin,0,255)).astype(np.uint8), np.rint(rough*255).astype(np.uint8)


def _pad(atlas, used, count=8):
    """Small opaque dilation around UV islands, never wrap across tile edges."""
    for _ in range(count):
        nxt=used.copy()
        for dy,dx in ((0,1),(0,-1),(1,0),(-1,0)):
            sy=slice(max(0,-dy), used.shape[0]-max(0,dy)); sx=slice(max(0,-dx),used.shape[1]-max(0,dx))
            ty=slice(max(0,dy), used.shape[0]-max(0,-dy)); tx=slice(max(0,dx),used.shape[1]-max(0,-dx))
            mask=used[sy,sx]&~nxt[ty,tx]
            atlas[ty,tx][mask]=atlas[sy,sx][mask]
            nxt[ty,tx]|=mask
        used=nxt


def paint_uv_skin(positions, uv, triangles, eye_centers, *, resolution=1024):
    """Return (sRGB artistic base color, RGB ORM map, tangent normal, report)."""
    p=np.asarray(positions,dtype=np.float64); uv=np.asarray(uv,dtype=np.float64)
    tris=np.asarray(triangles); eyes=np.asarray(eye_centers,dtype=np.float64)
    if type(resolution) is not int or not 512<=resolution<=2048:
        raise ValueError("Unsupported portrait texture resolution")
    if (p.ndim!=2 or p.shape[1]!=3 or uv.shape!=(len(p),2)
            or tris.ndim!=2 or tris.shape[1]!=3 or not np.issubdtype(tris.dtype,np.integer)
            or not 4 <=len(p)<=180000 or not 2<=len(tris)<=240000
            or np.min(tris)<0 or np.max(tris)>=len(p)
            or not np.isfinite(p).all() or not np.isfinite(uv).all()
            or np.min(uv)<-.002 or np.max(uv)>1.002
            or eyes.shape!=(2,3) or not np.isfinite(eyes).all()
            or not .035<=np.linalg.norm(eyes[0]-eyes[1])<=.085):
        raise ValueError("Use a finite UV-mapped portrait in metres with two real ocular anchors")
    u=uv*resolution-.5
    xyz=np.zeros((resolution,resolution,3),dtype=np.float32)
    used=np.zeros((resolution,resolution),dtype=bool)
    overlaps=0
    for ids in tris:
        a,b,c=u[ids]
        lo=np.maximum(np.ceil(np.minimum(np.minimum(a,b),c)).astype(int),0)
        hi=np.minimum(np.floor(np.maximum(np.maximum(a,b),c)).astype(int),resolution-1)
        if np.any(hi<lo):
            continue
        ab=b-a; ac=c-a; det=ab[0]*ac[1]-ab[1]*ac[0]
        if abs(det)<1.e-8:
            continue
        xx=np.arange(lo[0],hi[0]+1)[None,:]-a[0]
        yy=np.arange(lo[1],hi[1]+1)[:,None]-a[1]
        t=(xx*ac[1]-yy*ac[0])/det; w=(ab[0]*yy-ab[1]*xx)/det
        inside=(t>=-1e-6)&(w>=-1e-6)&(t+w<=1+1e-6)
        if not np.any(inside):
            continue
        target=(slice(lo[1],hi[1]+1),slice(lo[0],hi[0]+1))
        painted=used[target]
        samples=p[ids[0]]+t[inside,None]*(p[ids[1]]-p[ids[0]])+w[inside,None]*(p[ids[2]]-p[ids[0]])
        prior=painted[inside]
        if np.any(prior):
            overlaps+=np.count_nonzero(np.linalg.norm(xyz[target][inside][prior]-samples[prior],axis=1)>.006)
        xyz[target][inside]=samples
        painted[inside]=True
    n=int(used.sum())
    if n<resolution*resolution*.006 or overlaps>max(48,n*.025):
        raise ValueError(f"Portrait UV islands are underresolved or materially overlapping: {n}, {overlaps}")
    rgb,rough=_regions(xyz[used],eyes)
    atlas=np.zeros((resolution,resolution,4),np.uint8)
    atlas[:]=[176,130,108,132]
    atlas[used]=np.column_stack((rgb,rough))
    _pad(atlas,used)
    orm=np.zeros((resolution,resolution,3),dtype=np.uint8)
    orm[:,:,0]=255  # No claimed AO bake.
    orm[:,:,1]=atlas[:,:,3]
    # Sparse fine procedural tangent-space relief. No source-image identity.
    rng=np.random.default_rng(73123)
    h=rng.standard_normal((resolution,resolution)).astype(np.float32)
    h=(h+np.roll(h,1,0)+np.roll(h,1,1))*.3333333
    dy,dx=np.gradient(h)
    nrm=np.stack((-.12*dx,-.12*dy,np.ones_like(h)),-1)
    nrm/=np.linalg.norm(nrm,axis=-1,keepdims=True)
    normal=np.uint8(np.clip(np.rint((nrm*.5+.5)*255),0,255))
    return np.ascontiguousarray(atlas[:,:,:3]), orm, normal, {
        "schema":"xce.generated-skin-uv/2","resolution":[resolution,resolution],
        "covered_pixels":n,"material_overlap_pixels":int(overlaps),
        "roughness_u8":[int(rough.min()),int(rough.max())],"ao":"neutral_no_bake",
        "metallic":0,"source_photo":False,"geometry_centers_m":eyes.tolist(),
        "diffuse_stddev_srgb":np.round(rgb.std(axis=0),3).tolist(),
    }
