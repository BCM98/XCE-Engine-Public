
from __future__ import annotations
import gzip, hashlib, json, shutil, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
if len(sys.argv)!=3:raise SystemExit("usage: rebuild_licensed_arrays.py PINNED_INPUT_DIR NEW_OUTPUT_DIR")
root=Path(sys.argv[2]).resolve()
if root.exists():raise SystemExit("output folder already exists")
root.mkdir()
def require(path,sha):
    b=path.read_bytes()
    if hashlib.sha256(b).hexdigest()!=sha:
        raise ValueError(f"unexpected SHA-256 for {path.name}")
    return b
assets=Path(sys.argv[1]).resolve()
asset_path=root/'recipes/real-human'
asset_path.mkdir(parents=True)
files={k:None for k in ('male','female')}
original=require(assets/'base.obj','8e761e6624b8f54536409135d1636da63b32486a90d4897f84e121d144f6fb4c')
morphs={
'female': ('ee17da733288434e5b6fa120497f1fa6e72bf7faad5d694b0431d7275139170d',4.5940,.051,.167,[225,177,151],(.275717,5.793917,1.101550),(.13615,.12265,.13165)),
'male': ('0928ed8b9f08f60afb9884cf9e9f33a939ed3a85d7f136de9ccc88a76981d6d7',5.7860,.055,.170,[219,168,141],(.293119,7.019875,1.182356),(.14615,.13765,.15515)),
}
coords=[];tex=[]; faces=[]; g=""
for line in original.decode('utf-8').splitlines():
    if line.startswith("v "): coords.append([float(x) for x in line.split()[1:4]])
    elif line.startswith("vt "): tex.append([float(x) for x in line.split()[1:3]])
    elif line.startswith("g "): g=line.split()[1]
    elif g=="body" and line.startswith("f "):
        if len(line.split())!=5: raise ValueError("nonquad source body")
        faces.append([tuple(int(z)-1 for z in v.split('/')[:2]) for v in line.split()[1:]])
assert len(coords)==19158 and len(faces)==13378
tex=np.float64(tex)
for prefix,(hash_in,cut,width,stature,tone,eye,radii) in morphs.items():
    p=np.asarray(coords,dtype=np.float64).copy()
    delta=require(assets/(prefix+'.gz'),hash_in)
    for line in gzip.decompress(delta).decode('ascii').splitlines():
        if line.strip() and not line.lstrip().startswith('#'):
            v,*d=line.split()
            if not 0<=int(v)<len(p) or len(d)!=3: raise ValueError("target row")
            p[int(v)]+=list(map(float,d))
    body=[q for q in faces if all(p[v,1]>=cut for v,uv in q)]
    actual={v for q in body for v,uv in q}
    vals=p[sorted(actual)]
    sx=width/max(abs(vals[:,0])); sy=stature/(vals[:,1].max()-vals[:,1].min())
    sz=.126/(vals[:,2].max()-vals[:,2].min())
    off=np.array([0,1.004-vals[:,1].max()*sy,.064-vals[:,2].max()*sz])
    scale=np.array([sx,sy,sz])
    out=p*scale+off
    qid={}; vid=[]; tid=[]; tris=[]; tid0=[]
    for quad in body:
        ids=[]
        for v,uv in quad:
            if (v,uv) not in qid:
                qid[v,uv]=len(vid)
                vid.append(v);tid.append(uv)
            ids.append(qid[v,uv])
        tris.extend([[ids[0],ids[1],ids[2]],[ids[0],ids[2],ids[3]]])
        raw=[a for a,b in quad]
        tid0.extend([[raw[0],raw[1],raw[2]],[raw[0],raw[2],raw[3]]])
    # Smooth normals across original OBJ UV seams, preserving the real face contours.
    a,b,c=np.array(tid0).T
    normal=np.zeros_like(out)
    cross=np.cross(out[b]-out[a],out[c]-out[a])
    for ix in (a,b,c):np.add.at(normal,ix,cross)
    ln=np.linalg.norm(normal,axis=1)
    normals=normal[vid]/ln[vid,None]
    uv=tex[tid].copy()
    # glTF texture origin at upper-left. Existing runtime renderer uses the same pixel convention.
    uv[:,1]=1-uv[:,1]
    uv=np.clip(uv,0,1)
    pos=out[vid].astype(np.float32)
    triangles=np.asarray(tris,dtype=np.uint32)
    assert 8000 < len(tris) < 8750 and np.isfinite(normals).all()
    assert np.all(np.linalg.norm(np.cross(pos[triangles[:,1]]-pos[triangles[:,0]],pos[triangles[:,2]]-pos[triangles[:,0]]),axis=1)>1e-10)
    # Original pigment field reprojection to the licensed UV islands; no external portrait.
    xyz=pos.astype(float)
    x,y,z=xyz.T
    eyes=np.array([np.array([-eye[0],eye[1],eye[2]]),eye])*scale+off
    yc=eyes[1,1]; ec=eyes[1,0]
    nose_z=np.quantile(z,.96)
    front=np.clip((z-.005)/.035,0,1)
    cheek=np.exp(-(((abs(x)-ec*1.23)/.015)**2+((y-yc+.027)/.023)**2))*front
    temple=np.exp(-(((abs(x)-ec*1.9)/.010)**2+((y-yc-.005)/.022)**2))
    brow=np.exp(-(((y-yc-.014-.003*np.cos((abs(x)-ec)/.008))/.004)**2+((abs(x)-ec)/.013)**2))*front
    lip_y=yc-.0480 if prefix=="female" else yc-.0540
    lip=np.exp(-((y-lip_y)/.0042)**2-(x/.020)**4)*front
    pigment=(np.asarray(tone)[None,:]+cheek[:,None]*[7,-10,-11]+temple[:,None]*[2,-7,-7])
    pigment=pigment*(1-.55*brow[:,None])+np.array([61,46,43])*(.55*brow[:,None])
    pigment=pigment*(1-.48*lip[:,None])+np.array([172,79,76])*(.48*lip[:,None])
    pigment+= (np.sin(4600*x+4300*y)+np.sin(7100*z-4090*x))[:,None]*1.1
    img=Image.new('RGB',(768,768),tuple(tone));draw=ImageDraw.Draw(img)
    rgb=np.clip(np.round(pigment[triangles].mean(1)),0,255).astype(np.uint8)
    pix=np.rint(uv*767).astype(int)
    for t,col in zip(pix[triangles],rgb):draw.polygon([tuple(q) for q in t],fill=tuple(int(z) for z in col))
    img=img.filter(ImageFilter.GaussianBlur(.62))
    texture=np.asarray(img,dtype=np.uint8)
    data=asset_path/(prefix+'.npz')
    np.savez_compressed(data,position=pos,normal=normals.astype(np.float32),uv=uv.astype(np.float32),
                        indices=triangles,eyes=eyes.astype(np.float32),eye_scale=(np.asarray(radii)*scale).astype(np.float32),
                        base_color=texture)
    files[prefix]={'file':data.name,'sha256':hashlib.sha256(data.read_bytes()).hexdigest(),
                   'morph_sha256':hash_in,'triangles':len(tris),'bounds':[pos.min(0).tolist(),pos.max(0).tolist()]}
    print(prefix,files[prefix],eyes.tolist(),flush=True)
shutil.copy2(assets/'LICENSE.ASSETS.md',asset_path/'LICENSE.md')
manifest={'schema':'xce.real-human.1','license':'CC0-1.0 core MPFB geometry and adult targets; XCE original textures/outfit/motions Apache-2.0',
          'upstream':'https://github.com/makehumancommunity/mpfb2/tree/232321450cb8f1090efb30dd70465c6749dc94d6',
          'source_sha256': hashlib.sha256(original).hexdigest(),'files':files,'scope':'adult head/neck + original XCE body, body clip retarget not inferred from photo'}
(asset_path/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n', encoding='utf-8')
