"""Read actual GLB binary mesh/skin buffers; a skeleton node label is not a rig.

This intentionally checks AniGen's triangle-list, uncompressed local export,
not every valid variant of glTF. Blender rig/movement quality is separate.
"""
from __future__ import annotations
import hashlib
import math
import struct
from xce_extra_runner import inspect_glb

def require(ok,message):
    if not ok:raise ValueError('AniGen rig validation: '+message)
def integer(i,ceiling):
    return type(i) is int and 0<=i<ceiling

def validate_rig(path):
    b,d=inspect_glb(path);J=struct.unpack_from('<I',b,12)[0];at=20+J
    require(at+8<=len(b),'missing BIN')
    n,t=struct.unpack_from('<II',b,at);require(t==0x004e4942 and at+8+n==len(b),'invalid embedded BIN')
    buf=memoryview(b)[at+8:];views=d.get('bufferViews',[]);ac=d.get('accessors',[])
    buffers=d.get('buffers',[]);require(len(buffers)==1 and 0<buffers[0]['byteLength']<=n,'embedded buffer length')
    def accessor(i,kind,allowed):
        require(integer(i,len(ac)),'accessor index');a=ac[i];v_id=a.get('bufferView')
        require('sparse' not in a and integer(v_id,len(views)) and a.get('type')==kind,'accessor type')
        v=views[v_id];k=a.get('componentType');require(k in allowed and v.get('buffer')==0,'component format')
        typ={5121:'B',5123:'H',5125:'I',5126:'f'}[k];dims={'VEC4':4,'VEC3':3,'MAT4':16,'SCALAR':1}[kind]
        fmt=struct.Struct('<'+typ*dims)
        count=a.get('count');offset=a.get('byteOffset',0);base=v.get('byteOffset',0);size=v.get('byteLength');step=v.get('byteStride',fmt.size)
        require(integer(count,10000001) and count>0 and integer(base,n) and type(size) is int and size>0 and base+size<=buffers[0]['byteLength'] and integer(offset,size) and type(step) is int and fmt.size<=step<=252 and offset+(count-1)*step+fmt.size<=size,'accessor bounds')
        return count,k,a.get('normalized',False),(fmt.unpack_from(buf,base+offset+ix*step) for ix in range(count))
    nodes=d.get('nodes',[]);meshes=d.get('meshes',[]);skins=d.get('skins',[])
    scenes=d.get('scenes',[]);scene=d.get('scene',0)
    require(integer(scene,len(scenes)) and len(nodes)<=65536 and len(meshes)<=65536,'invalid scene')
    root_nodes=scenes[scene].get('nodes',[]);seen=set();stack=list(root_nodes)
    while stack:
        i=stack.pop();require(integer(i,len(nodes)) and i not in seen,'invalid scene node/hierarchy');seen.add(i);stack.extend(nodes[i].get('children',[]))
    total=0;bound=0;w_joints=set();n_skin=set();links=0;triangles=0;maxdev=0.0
    for ni in seen:
        node=nodes[ni]
        if 'skin' not in node:continue
        si=node['skin'];mi=node.get('mesh')
        require(integer(si,len(skins)) and integer(mi,len(meshes)),'skinned node lacks mesh or skin')
        skin=skins[si];joints=skin.get('joints',[]);require(2<=len(joints)<=65535 and len(set(joints))==len(joints) and all(i in seen for i in joints),'invalid or disconnected joints')
        js=set(joints);edges=sum(c in js for i in js for c in nodes[i].get('children',[]))
        require(edges>0,'no articulated joint chain')
        if 'inverseBindMatrices' in skin:
            cn,_,_,mats=accessor(skin['inverseBindMatrices'],'MAT4',(5126,));require(cn==len(joints),'inverse bind count')
            for mat in mats:require(all(math.isfinite(v) for v in mat),'nonfinite bind matrix')
        n_skin.add(si);bound+=1;links+=edges
        for prim in meshes[mi].get('primitives',[]):
            require(prim.get('mode',4)==4,'expected triangles')
            a=prim['attributes'];cn,_,_,positions=accessor(a.get('POSITION'),'VEC3',(5126,));require(cn>=3,'minimum triangle vertex count')
            for pos in positions:require(all(math.isfinite(v) for v in pos),'nonfinite vertex')
            if 'indices' in prim:
                nc,_,_,idx=accessor(prim['indices'],'SCALAR',(5121,5123,5125))
                require(nc%3==0 and all(0<=k[0]<cn for k in idx),'out-of-range triangle index')
            else:nc=cn;require(nc%3==0,'triangle count')
            triangles+=nc//3; require(not any(k.startswith(('JOINTS_','WEIGHTS_')) and k not in ('JOINTS_0','WEIGHTS_0') for k in a),'unexpected additional skin set for AniGen')
            nj,_,norm,jd=accessor(a.get('JOINTS_0'),'VEC4',(5121,5123));nw,wt,normw,wd=accessor(a.get('WEIGHTS_0'),'VEC4',(5121,5123,5126))
            require(cn==nj==nw and not norm and normw==(wt!=5126),'joint/weight count or normalization')
            denom={5121:255,5123:65535,5126:1}[wt]
            for jo,weights in zip(jd,wd):
                require(all(0<=i<len(joints) for i in jo),'joint index outside palette')
                w=[v/denom for v in weights];require(all(math.isfinite(v) and 0<=v<=1.0001 for v in w),'invalid skin weights')
                dev=abs(sum(w)-1);require(dev<=.012,'vertex has no normalized skin influence');maxdev=max(dev,maxdev)
                w_joints.update(joints[i] for i,x in zip(jo,w) if x>1e-5)
            total+=cn
    require(bound>0 and total>=3 and triangles>=1 and len(w_joints)>=2,'mesh lacks positive influences from at least two joints')
    return {'schema':'xce.anigen-rig-check/1','sha256':hashlib.sha256(b).hexdigest(),'skinned_mesh_nodes':bound,'skins':len(n_skin),'skinned_vertices':total,'triangles':triangles,'joint_edges':links,'distinct_influencing_joints':len(w_joints),'largest_weight_sum_error':round(maxdev,8),'quality':'structural; no animation, likeness or game-retarget quality asserted'}
