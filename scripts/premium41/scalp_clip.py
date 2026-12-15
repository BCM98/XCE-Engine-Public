"""Cut a skinned scalp's visible front edge at the real hairline, without alpha."""
import numpy as np

def clip_scalp(p,n,u,tri,scalar):
    """Single linearly-interpolated threshold (scalar >= 0) in each indexed face."""
    p,n,u,s=[np.asarray(x,dtype=np.float64) for x in (p,n,u,scalar)]
    t=np.asarray(tri)
    if (p.ndim!=2 or p.shape[1]!=3 or n.shape!=p.shape or u.shape!=(len(p),2)
        or s.shape!=(len(p),) or t.ndim!=2 or t.shape[1]!=3 or not np.issubdtype(t.dtype,np.integer)
        or len(t)==0 or t.min()<0 or t.max()>=len(p) or not all(np.isfinite(v).all() for v in (p,n,u,s))):
        raise ValueError("invalid scalp clip fields")
    # Snap exactly-on-edge points so neighboring faces share an intersection.
    s[np.abs(s)<1e-9]=0.0
    P=list(p);N=list(n);U=list(u);out=[];ids={}
    def intersect(i,j):
        a,b=(i,j) if i<j else (j,i)
        if s[a]==0:return a
        if s[b]==0:return b
        key=(a,b)
        if key not in ids:
            w=s[a]/(s[a]-s[b])
            ids[key]=len(P)
            P.append(p[a]+w*(p[b]-p[a]))
            N.append(n[a]+w*(n[b]-n[a]))
            U.append(u[a]+w*(u[b]-u[a]))
        return ids[key]
    for row in t:
        poly=[]
        for i,j in zip(row,np.roll(row,-1)):
            if s[i]>=0:
                if not poly or poly[-1]!=i:poly.append(int(i))
            if (s[i]>=0)!=(s[j]>=0):
                z=intersect(i,j)
                if not poly or poly[-1]!=z:poly.append(z)
        if len(poly)>1 and poly[0]==poly[-1]:poly.pop()
        for k in range(1,len(poly)-1):
            a,b,c=poly[0],poly[k],poly[k+1]
            if len({a,b,c})==3 and np.dot(np.cross(P[b]-P[a],P[c]-P[a]),np.cross(P[b]-P[a],P[c]-P[a]))>1e-20:
                out.append((a,b,c))
    if len(out)==0:raise ValueError("no scalp remains")
    tir=np.asarray(out,dtype=np.int32)
    ids_used=np.unique(tir)
    remap=np.zeros(len(P),dtype="<u4");remap[ids_used]=np.arange(len(ids_used),dtype="<u4")
    pp,nn,uu=[np.array(v,dtype=np.float32)[ids_used] for v in (P,N,U)]
    norm=np.linalg.norm(nn,axis=1,keepdims=True)
    if np.min(norm)<1e-6:raise ValueError("degenerate scalp normal")
    nn/=norm
    return pp,nn,uu,remap[tir]
