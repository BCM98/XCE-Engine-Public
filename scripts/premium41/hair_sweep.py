"""Native XCE swept 3D hair tresses. Original procedural geometry and pigment.
Existing caller retains Tress names, attachment points and Head/HairRoot/HairTip weights.
"""
import numpy as np
from scipy.interpolate import PchipInterpolator

_LEVELS={0:(42,16,192,384),1:(26,12,128,256),2:(14,8,96,192)}

def _level(lod):
    if type(lod) is not int or lod not in _LEVELS:raise ValueError("hair lod must be 0/1/2")
    return _LEVELS[lod]

def _seed(index):
    if type(index) is not int or not 0<=index<=255:raise ValueError("hair index out of range")
    return 12389+193*index

def sweep_tress(rows,index,*,female=False,lod=0):
    """LOD mesh as premium41.Character.surface's (ring,around,XYZ) shape.
    rows are existing (t,center_x,center_z,radius_x,radius_z), normalized height.
    PCHIP passes the existing control rings. Curl/cross-ellipse (not a flat card)
    stays between root and tip; existing hair physics weights still apply.
    """
    steps,sides,_,_=_level(lod)
    rng=np.random.default_rng(_seed(index))
    a=np.asarray(rows,dtype=np.float64)
    if (a.ndim!=2 or a.shape[1]!=5 or len(a)<3 or not np.isfinite(a).all()
        or np.min(a[:,0])<0 or np.max(a[:,0])>1 or np.any(np.diff(a[:,0])<=0) or np.min(a[:,3:])<=0):
        raise ValueError("invalid or collapsed hair control rings")
    phi,v=np.meshgrid(np.linspace(-np.pi,np.pi,sides+1),np.linspace(0,1,steps+1))
    t=a[0,0]+(a[-1,0]-a[0,0])*v
    x,z,rx,rz=(PchipInterpolator(a[:,0],c)(t) for c in a[:,1:].T)
    ph=rng.uniform(-np.pi,np.pi,7)
    amplitude=.0060 if female else .0035
    env=np.sin(np.pi*v)**1.5
    x+=amplitude*env*(.74*np.sin(2.4*np.pi*v+ph[0])+.26*np.sin(4.6*np.pi*v+ph[1]))
    z+=amplitude*.52*env*(.63*np.sin(2.1*np.pi*v+ph[2])+.37*np.sin(5.0*np.pi*v+ph[3]))
    twist=(.39 if female else .28)*env*(.59*np.sin(4.0*v+ph[4])+.41*np.cos(5.7*v+ph[5]))
    p=phi+twist
    fluting=1+env*(.055*np.cos(3*p+v*4.5+ph[0])+.036*np.cos(5*p-v*3.5+ph[6]))
    q=np.stack([x+rx*np.sin(p)*fluting,1-t,z+rz*np.cos(p)*fluting],axis=2)
    # Covariant ring seam; exporter uses a separate UV vertex on each end.
    q[:,-1,:]=q[:,0,:]
    return np.asarray(q,dtype=np.float32)

def strand_albedo(base,index,*,female=False,lod=0):
    """Thin irregular fibers follow longitudinal UV. No fake strip highlight."""
    _,_,W,H=_level(lod)
    rng=np.random.default_rng(_seed(index)+30933)
    b=np.asarray(base,dtype=float)
    if b.shape!=(3,) or not np.isfinite(b).all() or np.min(b)<0 or np.max(b)>255:
        raise ValueError("hair base must be 3 finite sRGB bytes")
    p=rng.uniform(-np.pi,np.pi,11)
    u,t=np.meshgrid(np.linspace(-np.pi,np.pi,W),np.linspace(0,1,H))
    bend=u+(.13 if female else .075)*np.sin(2.95*t+p[1])+.029*np.sin(11.4*t+p[2])
    fine=1.9*np.sin(65*bend+1.5*np.sin(3*t+p[3]))+1.8*np.cos(42*bend-1.3*t+p[4])
    thin=2.3*(.5+.5*np.cos(26*bend-.32*np.sin(5*t+p[5])))**11
    clump=2.65*np.sin(9*bend+.69*np.sin(5*t+p[6]))+1.7*np.cos(5*u-p[7])
    fading=2.1*np.sin(2.9*t+p[8])+1.5*(t-.4)
    warm=1.65*np.cos(12*bend+2.5*t+p[10])
    tex=b[None,None,:]+(thin+fine+clump+fading)[...,None]*[1.0,.85,.76]+warm[...,None]*[1,.35,.1]
    tex[:,-1,:]=tex[:,0,:]
    return np.uint8(np.clip(np.rint(tex),2,255))
