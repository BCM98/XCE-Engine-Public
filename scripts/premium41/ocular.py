"""XCE original room-light eyes; no web, Blender, third-party assets or image reference.
Coordinates match premium41: normalized body height, Y up, +Z faces camera.
Use only on the procedural head (fitted photos retain their own painted features).
"""
import numpy as np

def _ramp(a,b,x):
    s=np.clip((x-a)/(b-a),0.0,1.0)
    return s*s*(3.0-2.0*s)

def _rgb(iris):
    if isinstance(iris,str):
        if len(iris)!=7 or not iris.startswith('#'):raise ValueError('iris must be #RRGGBB')
        try:r=[int(iris[i:i+2],16) for i in (1,3,5)]
        except ValueError as e:raise ValueError('iris must be #RRGGBB') from e
    else:r=np.asarray(iris,dtype=float)
    if len(r)!=3 or not np.isfinite(r).all() or min(r)<0 or max(r)>255:raise ValueError('invalid iris')
    return np.array(r,dtype=np.float32)

def ocular_albedo(iris="#60422F", size=384, seed=9121):
    if not isinstance(size,int) or not 128<=size<=768:raise ValueError('invalid eye texture size')
    iris=_rgb(iris)
    u,v=np.meshgrid(np.linspace(0,2*np.pi,size,dtype=np.float32),np.linspace(.002,np.pi-.002,size,dtype=np.float32))
    x=np.sin(v)*np.sin(u); y=np.cos(v); z=np.sin(v)*np.cos(u)
    r=np.hypot(x,y);a=np.arctan2(y,x)
    sclera=np.empty((size,size,3),dtype=np.float32)
    sclera[:]=[223.,215.,205.]
    red=_ramp(.52,.99,r)*(.56+.44*np.cos(a*2+.6)**2)
    sclera+=red[...,None]*[-10,-30,-34]
    phase=np.random.default_rng(seed).uniform(0,2*np.pi,8)
    vein=np.maximum(0,np.cos(7*a+2.4*r+.30*np.sin(a*4+phase[0])))**24
    vein+=.41*np.maximum(0,np.cos(13*a-3.2*r+.31*np.sin(a*5+phase[1])))**31
    sclera+=(_ramp(.56,.98,r)*np.clip(vein,0,1))[...,None]*[4,-10,-12]
    noise=(.50*np.sin(47*a+3.8*r+.75*np.sin(11*a+phase[2]))+.36*np.sin(81*a-23*r+phase[3])+.14*np.sin(121*a+23*r+phase[4]))
    crypt=(.5+.5*np.sin(46*r+.4*np.sin(12*a+phase[5])))**4
    fib=0.92+.22*noise+.09*crypt
    ring=_ramp(.395,.482,r)
    mid=(fib[...,None]*iris+(1-_ramp(.26,.42,r))[...,None]*[13,6,1])
    mid=mid*(1-.66*ring[...,None])+np.array([36.,32.,30.])*ring[...,None]*.42
    iris_mix=(1-_ramp(.451,.478,r))*_ramp(.45,.85,z)
    rgb=sclera*(1-iris_mix[...,None])+mid*iris_mix[...,None]
    pupil=(1-_ramp(.192,.228,r))*_ramp(.65,.88,z)
    rgb=rgb*(1-pupil[...,None])+np.array([11.,10.,10.])*pupil[...,None]
    # Seam is identical ±theta, no fake catchlight; room/key light creates it.
    rgb[:,-1,:]=rgb[:,0,:]
    return np.uint8(np.clip(np.rint(rgb),0,255))

def _z_on_front(p,cx,cy):
    v=[]
    for row in p:
        z=row[:,2];x=row[:,0]
        near=z>=np.min(z)+.55*(np.max(z)-np.min(z))
        if np.count_nonzero(near)<3:continue
        a=x[near];q=z[near];order=np.argsort(a)
        if np.min(a)<=cx<=np.max(a):v.append((float(row[0,1]),float(np.interp(cx,a[order],q[order]))))
    if len(v)<4:raise ValueError('eye center outside usable front head width')
    v=sorted(v)
    yy,zz=map(np.asarray,zip(*v))
    if not yy[0]<cy<yy[-1] or np.median(zz)<0:raise ValueError('eye not on +Z front')
    return float(np.interp(cy,yy,zz))

def seat_eyes(head, *, eye_x=.0184, eye_y=.92225, radius=.00805, lid_height=.00264):
    """Return a COPY of the head with subtle concave sockets and two eye centers.
    Does not touch UVs, skeleton, joints, ref portrait or render settings.
    """
    p=np.array(head,copy=True)
    if p.ndim!=3 or p.shape[2]!=3 or p.shape[0]<48 or p.shape[1]<64 or not np.isfinite(p).all():
        raise ValueError('expected high resolution finite analytic head grid')
    if not (.010<eye_x<.031 and .88<eye_y<.95 and .006<radius<.010 and .0016<lid_height<.004):
        raise ValueError('unsafe eye parameters')
    x,y,z=p.transpose(2,0,1)
    centers=[]
    for sign in (1,-1):
        centerX=sign*eye_x
        front=_z_on_front(head,centerX,eye_y)
        dx=x-centerX;dy=y-eye_y-.105*sign*dx
        q=np.sqrt((dx/(radius*.87))**2+(dy/lid_height)**2)
        cz=front-radius*.89
        flat_to=max(.014,front-.024)
        w=(1-_ramp(.72,1.17,q))*_ramp(flat_to,flat_to+.008,z)
        depression=max(.0038,radius*.61)
        z-=w*depression
        # A low lid fold catches color and room light; no thick markup.
        top=_ramp(0,lid_height*.32,dy)
        ridge=np.exp(-((q-1.11)/.22)**2)*top*_ramp(flat_to,flat_to+.008,z)
        z+=.00028*ridge
        if not np.count_nonzero(w>.35)>=5:raise ValueError('eye socket under-resolved by head grid')
        centers.append((centerX,eye_y,cz))
    return p,tuple(centers)

def add_eyes(ch, *, female=False, head_center=None, head_scale=1.0, centers=None,
             egg_factory=None, iris="#60422F", lod=0, texture_size=None):
    """Native ocular insert. head_center is the front corneal plane midpoint, normalized XYZ.
    For a licensed anatomical input use explicit normalized (left,right) eyeball centers.
    Use seat_eyes() first for the current analytic Face; for anatomical mesh keep existing sockets.
    """
    if 'Head' not in ch.joints or not .75<=head_scale<=1.25:
        raise ValueError('valid Head bone and local head scale required')
    geom={0:(24,42,384),1:(16,28,256),2:(12,18,128)}
    if type(lod) is not int or lod not in geom:raise ValueError('lod must be 0, 1, or 2')
    steps,sides,sz=geom[lod]
    radius=.00805*head_scale
    if centers is None:
        mid=np.asarray(head_center,dtype=float)
        if mid.shape!=(3,) or not np.isfinite(mid).all():raise ValueError('invalid head_center')
        dx=(.0182 if female else .0184)*head_scale
        centers=[mid+[dx,0,-radius*.89],mid+[-dx,0,-radius*.89]]
    pair=np.array(centers,dtype=float)
    if pair.shape!=(2,3) or not np.isfinite(pair).all() or not .025*head_scale<=np.linalg.norm(pair[0]-pair[1])<=.053*head_scale:
        raise ValueError('invalid interocular centers')
    if egg_factory is None:
        from .mesh import egg as egg_factory
    tx=ocular_albedo(iris,texture_size if texture_size is not None else sz)
    for suffix,p in zip(('L','R'),pair):
        ch.surface('Ocular'+suffix,egg_factory(p,[radius,radius,radius],steps,sides),
                   [255,255,255],'Head',tx,material='eye',source='original xce procedural eyes v1')
    return dict(lod=lod,eyes=2,triangles_per_eye=steps*sides*2,radius_normalized=radius)
