"""XCE offline GLB -> editable .blend + repeatable orthographic review.

Run: python xce_blender_review.py --input sample.glb --output new_folder
Or:  blender -b --factory-startup --disable-autoexec --python-exit-code 2 --python xce_blender_review.py -- [arguments]
No installation, download, re-authoring of a rig or external texture loading.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

VERSION='xce.blender.review/1'
DEFAULT_ANGLES='0,30,45,60,90,-30,-45,-60,-90'
MAX_BYTES=512*1024*1024
def sha(data):
    return hashlib.sha256(data).hexdigest()

def parse_angles(t):
    try:
        items=[int(x) for x in t.split(',')]
    except (ValueError,AttributeError) as e:
        raise ValueError('angles must be comma-separated integer degrees') from e
    if not 1<=len(items)<=18 or any(abs(x)>180 for x in items) or len({x%360 for x in items})!=len(items):
        raise ValueError('use 1–18 distinct camera angles between -180 and 180')
    return items

def read_embedded_glb(path):
    """Only inspect the user's explicit, single-file GLB. No resource resolution."""
    p=Path(path)
    if p.suffix.lower()!='.glb' or p.is_symlink() or not p.is_file(): raise ValueError('choose a regular local .glb (not symlink)')
    if not 32<=p.stat().st_size<=MAX_BYTES:raise ValueError('GLB outside supported size range (512 MiB max)')
    blob=p.read_bytes()
    if len(blob)>MAX_BYTES:raise ValueError('GLB exceeds local size limit')
    magic,version,total,njson,tag=struct.unpack_from('<4s4I',blob)
    if (magic,version,tag)!=(b'glTF',2,0x4e4f534a) or total!=len(blob) or njson%4 or njson>32*1024*1024 or 28+njson>len(blob):
        raise ValueError('expected a GLB 2.0 JSON+BIN container')
    nbin,btag=struct.unpack_from('<2I',blob,20+njson)
    if btag!=0x004e4942 or nbin%4 or 28+njson+nbin!=len(blob):raise ValueError('expected one embedded BIN chunk')
    doc=json.loads(blob[20:20+njson]);buffers=doc.get('buffers',[])
    if doc.get('asset',{}).get('version')!='2.0' or len(buffers)!=1 or not 0<=nbin-int(buffers[0].get('byteLength',-10))<=3:raise ValueError('GLB must use a single embedded buffer')
    # The importer is never passed an external URI, including optional extension
    # resources. Asset metadata is not interpreted as commands.
    def reject_links(x):
        if isinstance(x,dict):
            for k,v in x.items():
                if k=='uri':raise ValueError('external or inline URI resources are not supported; pack the GLB first')
                if k not in ('extras',):reject_links(v)
        elif isinstance(x,list):
            for v in x:reject_links(v)
    reject_links(doc)
    views=doc.get('bufferViews',[])
    for v in views:
        off=v.get('byteOffset',0);size=v.get('byteLength');lim=buffers[0]['byteLength']
        if v.get('buffer',0)!=0 or type(off)!=int or type(size)!=int or off<0 or size<=0 or off+size>lim:raise ValueError('invalid embedded bufferView')
    for im in doc.get('images',[]):
        ix=im.get('bufferView')
        if type(ix)!=int or not 0<=ix<len(views)or im.get('mimeType')not in ('image/png','image/jpeg','image/webp'):
            raise ValueError('review requires embedded PNG/JPEG/WebP images')
    if not doc.get('meshes'):raise ValueError('GLB has no meshes to review')
    return blob,doc

def make_parser():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--input',required=True,type=Path,help='local GLB with all textures embedded')
    p.add_argument('--output',required=True,type=Path,help='new directory only; existing content is never overwritten')
    p.add_argument('--framing',choices=('body','face'),default='body')
    p.add_argument('--head-object',help='exact imported mesh name for face framing when not an XCE R4 head')
    p.add_argument('--front',choices=('+Z','-Z','+X','-X'),default='+Z',help='forward direction in source glTF coordinates')
    p.add_argument('--angles',default=DEFAULT_ANGLES,help='signed glTF azimuths relative to front (use --angles=... for leading minus)')
    p.add_argument('--size',type=int,default=600);p.add_argument('--samples',type=int,default=24);p.add_argument('--threads',type=int,default=2)
    p.add_argument('--blender',help='specific installed Blender executable; never downloaded')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--expression-key','--expression',dest='expression_key',help='exact existing facial shape key name')
    group.add_argument('--expression-action',help='exact imported facial animation action name; bound facial bones or shape-key channels only')
    p.add_argument('--frame',type=int,default=None,help='authored expression action frame (default: midpoint)')
    p.add_argument('--weight',type=float,default=1.0,help='optional native facial shape key weight in [0,1]')
    return p
def check(a):
    aa=parse_angles(a.angles)
    if not(240<=a.size<=2048 and 1<=a.samples<=128 and 1<=a.threads<=16):raise ValueError('size 240..2048, samples 1..128, threads 1..16')
    if not math.isfinite(a.weight)or not 0<=a.weight<=1:raise ValueError('expression weight range is 0..1')
    if a.frame is not None and not a.expression_action:raise ValueError('--frame is only for --expression-action')
    if a.head_object and a.framing!='face':raise ValueError('--head-object requires --framing face')
    if a.output.exists() or a.output.is_symlink() or not a.output.parent.is_dir():raise ValueError('output must be a new directory with an existing parent')
    return aa

def _face_name(n):
    return bool(re.search(r'(jaw|blink|squint|eyelid|eyebrow|brow|smil|frown|lip|mouth|cheek|tongue|grin|puff|sneer|facial|eye.look|viseme|au[0-9]|phoneme)',n,flags=re.IGNORECASE))
def _source_origin(doc):
    return {'generator':doc['asset'].get('generator'),'copyright':doc['asset'].get('copyright'),
            'meshes':len(doc['meshes']),'skins':len(doc.get('skins',[])),'animations':len(doc.get('animations',[]))}
def _bounds(objects,Vector):
    vs=[o.matrix_world@Vector(v) for o in objects for v in o.bound_box]
    if not vs:raise ValueError('no visible bounds for the requested framing')
    mn=Vector(tuple(min(v[i]for v in vs)for i in range(3)));mx=Vector(tuple(max(v[i]for v in vs)for i in range(3)))
    if not all(math.isfinite(k) for k in (*mn,*mx))or (mx-mn).length<=1e-6:raise ValueError('invalid scene bounds')
    return mn,mx

def _studio(bpy,Vector,scene,meshes,args):
    objects=meshes;mode='whole active imported model'
    if args.framing=='face':
        if args.head_object:objects=[o for o in meshes if o.name==args.head_object]
        else:
            known={'XCE_R4_Independent_Mint_Head','Face','Head','head'}
            objects=[o for o in meshes if o.name in known or o.data.name in known]
        if len(objects)!=1:raise ValueError('cannot identify one independent head mesh; inspect object names or use body framing')
        mode='bounds of '+objects[0].name
    mn,mx=_bounds(objects,Vector);target=(mn+mx)*.5
    # Project AABB corners for every requested azimuth; identical square camera
    # gate and target across angles. Include small fixed margin.
    front={'+Z':0.,'-Z':180.,'+X':90.,'-X':-90.}[args.front]
    aa=parse_angles(args.angles)
    horizontal=max(abs(math.cos(math.radians(front+a)))*(mx.x-mn.x)+abs(math.sin(math.radians(front+a)))*(mx.y-mn.y)for a in aa)
    scale=max(horizontal,mx.z-mn.z)*1.12
    def aim(o,p):o.rotation_euler=(p-o.location).to_track_quat('-Z','Y').to_euler()
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=args.samples;scene.cycles.seed=11;scene.cycles.use_denoising=False
    scene.render.threads_mode='FIXED';scene.render.threads=args.threads
    scene.render.resolution_x=args.size;scene.render.resolution_y=args.size;scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGB'
    scene.view_settings.view_transform='AgX'
    scene.world=bpy.data.worlds.new('XCE Neutral Review World');scene.world.use_nodes=True
    bg=scene.world.node_tree.nodes.get('Background');bg.inputs[0].default_value=(.21,.24,.29,1.);bg.inputs[1].default_value=.45
    col=bpy.data.collections.new('XCE Review Studio');scene.collection.children.link(col)
    # Retain but exclude preexisting lights from this controlled light rig.
    lights_disabled=[]
    for ob in list(scene.objects):
        if ob.type=='LIGHT':lights_disabled.append(ob.name);ob.hide_render=True
    # Size rig from physical whole model for same lighting under two framing modes.
    aa_min,aa_max=_bounds(meshes,Vector);h=max((aa_max-aa_min).z,.04);unit=h/1.70
    focus=(aa_min+aa_max)*.5;focus.z=aa_min.z+h*.73
    for name,xyz,power,size,color in [('Key',(-1.9,-2.9,3.35),340,2.4,(1.,.96,.91)),('Fill',(2.4,-1.9,2.35),160,2.8,(.87,.93,1.)),('Rim',(1.2,2.5,3.1),240,2.2,(1.,.92,.84))]:
        d=bpy.data.lights.new('XCE '+name,'AREA');d.energy=power*unit**2;d.shape='DISK';d.size=size*unit;d.color=color
        o=bpy.data.objects.new('XCE '+name,d);col.objects.link(o);o.location=Vector((focus.x,focus.y,aa_min.z))+Vector(xyz)*unit;aim(o,focus)
    d=bpy.data.cameras.new('XCE Review Camera');cam=bpy.data.objects.new('XCE Review Camera',d);col.objects.link(cam);scene.camera=cam
    far=max(3*unit,scale*2.5);d.type='ORTHO';d.ortho_scale=scale;d.clip_start=max(.00001,h*.0001);d.clip_end=max(100*unit,far+10*h)
    def set_pose(az):
        rad=math.radians(front+az);cam.location=target+Vector((far*math.sin(rad),-far*math.cos(rad),0));aim(cam,target)
        return {'angle_deg':az,'location_xyz_blender_m':list(cam.location),'target_xyz_blender_m':list(target),'ortho_scale':scale}
    return set_pose,{'mode':mode,'bounds_min_blender':list(mn),'bounds_max_blender':list(mx),'front_glTF':args.front,'lighting':'3 fixed area lights, neutral world, Cycles CPU, AgX','disabled_source_review_lights':lights_disabled}

def _positions(meshes,bpy,scope):
    dep=bpy.context.evaluated_depsgraph_get();points=[]
    for ob in meshes:
        ev=ob.evaluated_get(dep);me=ev.to_mesh()
        try:
            for v in me.vertices:
                p=ev.matrix_world@v.co
                points.append((p.x,p.y,p.z))
        finally:ev.to_mesh_clear()
    return points

def _expression(args,scene,meshes,bpy,render):
    if not args.expression_key and not args.expression_action:return {'status':'NOT_REQUESTED'}
    tag=(args.expression_key or args.expression_action)
    report={'request':tag,'kind':'shape_key' if args.expression_key else 'existing_action'}
    def unsupported(reason):return {**report,'status':'UNSUPPORTED','reason':reason}
    if not _face_name(tag) and args.expression_key:
        return unsupported('The requested key is not recognized as a facial channel; no synthetic expression rendered.')
    if args.expression_key:
        targets=[]
        for o in meshes:
            ks=o.data.shape_keys
            if ks and args.expression_key in ks.key_blocks and ks.key_blocks.find(args.expression_key)>0: targets.append(o)
        if not targets:return unsupported('No such imported facial shape key. A painted eye or mouth is not a rig.')
        val=[]
        for o in targets:
            k=o.data.shape_keys.key_blocks[args.expression_key]
            if not k.slider_min<=args.weight<=k.slider_max:return unsupported('Requested value outside imported channel range')
            if not o.data.shape_keys.use_relative:return unsupported('Absolute-key timelines require a registered native action')
            val.append(k.value)
        # Do not override an action or a driver in order to fake a successful test.
        if any(o.data.shape_keys.animation_data is not None and (o.data.shape_keys.animation_data.action or len(o.data.shape_keys.animation_data.drivers))for o in targets):
            return unsupported('Shape channel has animation/driver state; use its existing imported facial action')
        before=_positions(targets,bpy,None)
        try:
            for o in targets:o.data.shape_keys.key_blocks[args.expression_key].value=args.weight
            bpy.context.view_layer.update();after=_positions(targets,bpy,None)
            return _movement(report,before,after,render,{'mesh_objects':[o.name for o in targets],'weight':args.weight})
        finally:
            for o,w in zip(targets,val):o.data.shape_keys.key_blocks[args.expression_key].value=w
            bpy.context.view_layer.update()
    action=bpy.data.actions.get(tag)
    if not action:return unsupported('No imported action of this exact name')
    curves=getattr(action,'fcurves',None)
    if curves is None:return unsupported('No inspectable facial channels in this Blender action format')
    paths=[f.data_path for f in curves]
    if not paths or not all((('pose.bones[' in p or 'key_blocks[' in p)and _face_name(p)) for p in paths):
        return unsupported('Only isolated imported facial actions are eligible; whole-body/root motion is excluded')
    targets=[]
    for owner in list(bpy.data.objects)+list(bpy.data.shape_keys):
        ad=owner.animation_data
        if not ad:continue
        from_owner=ad.action==action or any(strip.action==action for tr in ad.nla_tracks for strip in tr.strips)
        if from_owner:targets.append((owner,ad,ad.action,ad.use_nla))
    if not targets:return unsupported('Action is not bound to an imported armature or shape-key owner')
    nf=args.frame if args.frame is not None else int(round((action.frame_range.x+action.frame_range.y)/2))
    if not action.frame_range.x<=nf<=action.frame_range.y:return unsupported('Frame outside original action range')
    before=_positions(meshes,bpy,None);oldframe=scene.frame_current
    try:
        for owner,ad,prev,nla in targets:ad.use_nla=False;ad.action=action
        scene.frame_set(nf);bpy.context.view_layer.update();after=_positions(meshes,bpy,None)
        return _movement(report,before,after,render,{'owners':[o.name for o,_,_,_ in targets],'authored_frame':nf,'channels':paths})
    finally:
        for owner,ad,prev,nla in targets:ad.action=prev;ad.use_nla=nla
        scene.frame_set(oldframe);bpy.context.view_layer.update()
def _movement(r,b,a,render,detail):
    if len(b)!=len(a):return {**r,'status':'UNSUPPORTED','reason':'Evaluated topology count changed'}
    maxd=0.;moved=0
    for p,q in zip(b,a):
        d=math.dist(p,q)
        if d>1e-6:moved+=1
        maxd=max(d,maxd)
    if not moved:return {**r,'status':'UNSUPPORTED','reason':'Native channel produced no measurable vertex movement in the requested state',**detail}
    view=render(0,'expression-front.png')
    return {**r,'status':'RENDERED_EXISTING_CONTROL','moved_vertices':moved,'max_displacement_scene_units':maxd,**detail,'review':view}

def inside(args,aa):
    import bpy
    from mathutils import Vector
    blob,doc=read_embedded_glb(args.input);digest=sha(blob)
    # Reserve the destination before writing any output, even on a race.
    out=args.output.absolute();out.mkdir(exist_ok=False)
    # Only our fresh, empty leaf directory is eligible for cleanup on failure.
    try:
        with tempfile.TemporaryDirectory(prefix='xce-source-')as td:
            tmp=Path(td)/'input.glb';tmp.write_bytes(blob)
            bpy.ops.wm.read_factory_settings(use_empty=True);bpy.context.preferences.filepaths.use_scripts_auto_execute=False
            if bpy.app.version<(4,1,0):raise ValueError('Blender 4.1+ is required for the review setup')
            status=bpy.ops.import_scene.gltf(filepath=str(tmp))
            if 'FINISHED' not in status:raise ValueError('Blender glTF importer did not finish')
            scene=bpy.context.scene;meshes=[o for o in scene.objects if o.type=='MESH' and not o.hide_render]
            if not meshes:raise ValueError('No visible imported mesh objects')
            bpy.ops.file.pack_all()
            pictures=[im for im in bpy.data.images if im.source=='FILE' and im.users>0]
            unbound=[im.name for im in pictures if not im.packed_file]
            if unbound:raise ValueError('Could not pack all source texture images: '+', '.join(unbound[:3]))
            initial={'mesh_objects':len(meshes),'mesh_vertices':sum(len(o.data.vertices) for o in meshes),
                     'armatures':[o.name for o in scene.objects if o.type=='ARMATURE'],
                     'nonbasis_shape_keys':sorted({k.name for o in meshes if o.data.shape_keys for k in list(o.data.shape_keys.key_blocks)[1:]}),
                     'action_names':sorted(a.name for a in bpy.data.actions),'packed_images':len(pictures)}
            set_pose,framing=_studio(bpy,Vector,scene,meshes,args);set_pose(0)
            bpy.ops.object.select_all(action='DESELECT')
            if args.framing=='face':
                named=next((o for o in meshes if ('bounds of '+o.name)==framing['mode']),None)
            else:named=None
            selected=named or max(meshes,key=lambda o:len(o.data.vertices));selected.select_set(True);bpy.context.view_layer.objects.active=selected
            # The editable file is saved before any diagnostic animation change.
            blend=out/'character.blend';bpy.context.preferences.filepaths.save_version=0
            if 'FINISHED'not in bpy.ops.wm.save_as_mainfile(filepath=str(blend),check_existing=True,relative_remap=True,compress=True):
                raise ValueError('Could not save self-contained Blender project')
            def render(az,label):
                cam=set_pose(az);p=out/label;scene.render.filepath=str(p)
                if 'FINISHED'not in bpy.ops.render.render(write_still=True)or not p.is_file():raise ValueError('Missing render: '+label)
                return {**cam,'file':p.name,'sha256':sha(p.read_bytes())}
            views=[render(v,'view-'+('m' if v<0 else 'p')+str(abs(v)).zfill(3)+'.png') for v in aa]
            ex=_expression(args,scene,meshes,bpy,render)
            if sha(args.input.read_bytes())!=digest:raise ValueError('Source changed during review; result not accepted')
            receipt={'schema':VERSION,'source_file':args.input.name,'source_sha256':digest,'source_size':len(blob),
                     'source_unchanged':True,'source':_source_origin(doc),'imported':initial,'blender':bpy.app.version_string,
                     'blend':{'file':blend.name,'sha256':sha(blend.read_bytes()),'saved_before_expression_test':True},
                     'framing':framing,'view_size':[args.size]*2,'samples':args.samples,'views':views,'expression':ex,
                     'scope':'Local Blender review of actual imported meshes, source materials and controls. No reconstruction, rig generation, new topology or pixel-equivalence guarantee across platforms.'}
            (out/'review.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            print('XCE Blender review:',out/'review.json')
    except BaseException:
        # No pre-existing content here: this invocation exclusively created out.
        # Keep the reservation if an unrelated file appeared; never delete it.
        for p in out.iterdir():
            if p.is_file() and not p.is_symlink() and (p.name in {'character.blend','review.json','expression-front.png'} or re.fullmatch(r'view-[mp]\d{3}\.png',p.name)):
                p.unlink()
        try:out.rmdir()
        except OSError:pass
        raise

def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    in_blender='--'in argv and any(x in argv for x in ('--python','-P'))
    if in_blender:argv=argv[argv.index('--')+1:]
    args=make_parser().parse_args(argv);aa=check(args)
    if in_blender:
        if '--disable-autoexec'not in sys.argv:raise ValueError('launch Blender with --disable-autoexec')
        return inside(args,aa)
    prog=args.blender or shutil.which('blender')
    if not prog:raise SystemExit('Blender not found. Select your installed executable using --blender.')
    cmd=[str(prog),'--background','--factory-startup','--disable-autoexec','--threads',str(args.threads),
         '--python-exit-code','2','--python',str(Path(__file__).resolve()),'--',*argv]
    return subprocess.run(cmd,check=True,shell=False).returncode
if __name__=='__main__':main()
