"""Opt-in offline Humanoit/XCE GLB handoff. No browser, server, CDN or external URI.

A self-contained GLB is a render/rig asset, not an editable Humanoit project.
The project reader checks the native container and attachment hashes, not
every editor setting and not whether local/licensed character packages exist.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[2]
if str(ROOT/'src') not in sys.path:sys.path.insert(0,str(ROOT/'src'))
from xce.workshop_authored_v9 import _split, inspect_blob
from xce.image3d_bridge import portable_glb

PIN='7c9c8984a696cb7cc65d9bc0a5bf421b79cc6da4'
ORIGINS=('humanoit','xce-gnm','other','unspecified')
LIMIT=256_000_000
MEMBERS={'project.json':2_700_000, 'faces.json':48_000_000,'lips.json':25_000_000,
         'wardrobe.json':32_000_000,'thumbnail.jpg':512_000}
LIBRARIES={'faceLibraryHash':'faces.json','lipLibraryHash':'lips.json','wardrobeHash':'wardrobe.json'}
CRITICAL=('asset','scene','scenes','nodes','meshes','skins','animations','accessors','materials','samplers','cameras')


def contract():
    url='https://github.com/azakhary/humanoit/blob/'+PIN+'/'
    return {'schema':'xce.humanoit-interchange/1','humanoit_commit':PIN,
            'project':{'suffix':'.humanoit','container':'ZIP; project.json plus integrity-checked optional libraries and assets',
                   'purpose':'Reopen and edit with Humanoit and its required local packages; XCE does not turn this ZIP into a mesh.'},
            'to_xce':{'mesh':'.glb','export_choices':['Rigged model (current pose and visible wardrobe)',
                    'Export animation rig (built skeleton + selected clips)'],'offline':True,'may_lack':['live cloth simulation','source groom guides','editable sculpt settings']},
            'gnm_to_humanoit':{'native_controls_supported':False,'automatic_gnm_import_verified':False,
                    'finding':'File import normally routes a GLB to garment import; some Epic/custom mesh or OBJ fitting paths exist. These do not establish native GNM topology, coefficients or controls.'},
            'evidence':{k:url+k for k in ['src/platform/project-file.js','src/app/dialogs.js','src/app/export.js','src/studio/rig-export.js','src/app/storage.js','docs/editor.md']}}


def _safe(path):
    p=Path(path).expanduser().absolute()
    if '..' in p.parts or any(q.is_symlink() for q in (p,*p.parents)):
        raise ValueError('Unsafe local path')
    return p


def _read(path,ext):
    p=_safe(path)
    if p.suffix.lower()!=ext or not p.is_file() or p.stat().st_size>LIMIT:
        raise ValueError(f'Select a regular local {ext} file, no larger than 256 MB')
    with p.open('rb') as f:b=f.read(LIMIT+1)
    if len(b)>LIMIT or not b:raise ValueError('Empty or oversized input')
    return b


def _hash(b):return hashlib.sha256(b).hexdigest()


def _parse_json(b):
    def obj(items):
        d=dict(items)
        if len(d)!=len(items):raise ValueError('Duplicate JSON key')
        return d
    def bad(k):raise ValueError('Nonfinite JSON number')
    try:return json.loads(b.decode('utf-8'),object_pairs_hook=obj,parse_constant=bad)
    except (RecursionError,UnicodeError) as exc:raise ValueError('Unusable project manifest JSON') from exc


def _project(data):
    def check_id(x):return type(x) is str and re.fullmatch('[0-9a-f]{64}',x) is not None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            rows=archive.infolist()
            if not 1<=len(rows)<=256 or sum(r.file_size for r in rows)>350_000_000:
                raise ValueError('Invalid project archive size/count')
            names=set();hashes={};doc=None
            for i in rows:
                n=i.filename
                if n in names or n!=i.orig_filename or i.is_dir() or i.flag_bits&1 or i.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
                    raise ValueError('Invalid or duplicate project member')
                ftype=stat.S_IFMT(i.external_attr>>16)
                if ftype not in (0,stat.S_IFREG):raise ValueError('Not a regular project member')
                names.add(n)
                if n not in MEMBERS and not re.fullmatch('assets/[0-9a-f]{64}',n):
                    raise ValueError('Unsupported project entry; no project files extracted')
                if i.file_size>MEMBERS.get(n,350_000_000):raise ValueError('Project member too large')
                sha=hashlib.sha256();count=0;prefix=b'';manifest=bytearray()
                with archive.open(i) as f:
                    for block in iter(lambda:f.read(131072),b''):
                        count+=len(block)
                        if count>i.file_size:raise ValueError('Invalid expanded size')
                        if not prefix:prefix=block[:2]
                        sha.update(block)
                        if n=='project.json':manifest.extend(block)
                if count!=i.file_size:raise ValueError('Truncated project member')
                hashes[n]=sha.hexdigest()
                if n.startswith('assets/') and n[7:]!=hashes[n]:raise ValueError('Asset content differs from its identifier')
                if n=='thumbnail.jpg' and prefix!=b'\xff\xd8':raise ValueError('Invalid JPEG thumbnail')
                if n=='project.json':doc=_parse_json(manifest)
            if type(doc) is not dict or not (isinstance(doc.get('preset'),str) and doc['preset'] or isinstance(doc.get('targets'),dict)):
                raise ValueError('No supported Humanoit preset or targets in project.json')
            for field,member in LIBRARIES.items():
                if field in doc or member in hashes:
                    if not check_id(doc.get(field)) or hashes.get(member)!=doc[field]:raise ValueError('Project library checksum mismatch')
            at=doc.get('attachments',{})
            if type(at)is not dict:raise ValueError('Invalid project attachments table')
            for obj in at.values():
                if type(obj)is not dict or not check_id(obj.get('id')) or hashes.get('assets/'+obj['id'])!=obj['id']:
                    raise ValueError('Project attachment missing or invalid')
    except (zipfile.BadZipFile,NotImplementedError,RuntimeError,EOFError,struct.error) as e:
        raise ValueError('Malformed Humanoit archive') from e
    return {'schema':'xce.humanoit-project-inspection/1','sha256':_hash(data),'bytes':len(data),
            'members':len(names),'attachments':len(at),'embedded_assets':sum(k.startswith('assets/') for k in names),
            'libraries':[s for s in LIBRARIES.values() if s in names],'has_thumbnail':'thumbnail.jpg' in names,
            'state':'container-and-hashes-verified','editor_reopen_verified':False,'contents_extracted':False}


def inspect_project(path):return _project(_read(path,'.humanoit'))


def _glb(blob):
    try:
        if len(blob)<20 or struct.unpack_from('<I',blob,12)[0]>16*1024**2:raise ValueError('Unexpected GLB JSON size')
        d,buf=_split(blob)
        for im in d.get('images',[]):
            if im.get('mimeType') not in ('image/png','image/jpeg','image/webp'):
                raise ValueError('Unsupported texture encoding for this bridge; export embedded PNG/JPEG/WebP')
        # No fetches, no data URIs. Unknown optional extras are not interpreted as data.
        def uri(q):
            if isinstance(q,dict):return 'uri' in q or any(uri(v) for k,v in q.items() if k!='extras')
            return isinstance(q,list) and any(uri(x) for x in q)
        if uri(d):raise ValueError('Only self-contained GLBs with no URI references are supported')
        bad=set(d.get('extensionsRequired',[])) & {'EXT_meshopt_compression','KHR_draco_mesh_compression','KHR_texture_basisu','MSFT_texture_dds'}
        if bad:raise ValueError('Decode compressed geometry/textures before the portable handoff: '+','.join(sorted(bad)))
        info=inspect_blob(blob)
        from PIL import Image
        image_info=[];pixels=0
        for im in d.get('images',[]):
            view=d['bufferViews'][im['bufferView']];start=view.get('byteOffset',0)
            payload=memoryview(buf)[start:start+view['byteLength']]
            with Image.open(io.BytesIO(payload)) as bitmap:
                pixels+=bitmap.width*bitmap.height
                if (bitmap.format!={'image/png':'PNG','image/jpeg':'JPEG','image/webp':'WEBP'}[im['mimeType']] or
                    max(bitmap.size)>8192 or pixels>160_000_000 or getattr(bitmap,'n_frames',1)!=1):
                    raise ValueError('Invalid, animated or oversized embedded texture')
                image_info.append({'mime_type':im['mimeType'],'size':list(bitmap.size),'sha256':_hash(payload)})
                bitmap.verify()
        active=set(info['active_nodes']);nodes=d['nodes'];skins=d.get('skins',[]);meshes=d.get('meshes',[])
        per=[max((len(p.get('targets',[])) for p in m['primitives']),default=0) for m in meshes]
        tris=sum(p['triangles'] for p in info['draws'].values())
        if tris<1:raise ValueError('GLB contains no drawable triangles')
        summary={'sha256':_hash(blob),'bytes':len(blob),'meshes':len(meshes),'active_mesh_nodes':sum('mesh' in nodes[i] for i in active),
                 'skinned_mesh_nodes':sum('mesh' in nodes[i] and 'skin' in nodes[i] for i in active),
                 'skins':len(skins),'joints':len({j for s in skins for j in s['joints']}),'joints_per_skin':[len(s['joints']) for s in skins],
                 'animations':len(d.get('animations',[])),'animation_channels':sum(len(a['channels']) for a in d.get('animations',[])),
                 'morph_targets':sum(per),'morph_counts_by_mesh':per,'materials':len(d.get('materials',[])),
                 'images':len(d.get('images',[])),'image_details':image_info,'textures':len(d.get('textures',[])),'triangles':tris,
                 'required_extensions':d.get('extensionsRequired',[]),'structural_check_only':True}
        return d,buf,summary
    except (KeyError,TypeError,IndexError,struct.error,RecursionError) as e:raise ValueError('Malformed or unsupported GLB') from e


def inspect_glb(path):return _glb(_read(path,'.glb'))[2]


def handoff(source,output,*,origin='unspecified',project=None,accept_asset_terms=False,expected_source_sha256=None):
    if origin not in ORIGINS:raise ValueError('Unknown declared origin')
    if (origin=='humanoit' or project is not None) and accept_asset_terms is not True:
        raise ValueError('Review the licenses/usage rights of the selected Humanoit assets first')
    dest=_safe(output)
    if dest.exists() or not dest.parent.is_dir():raise ValueError('Select a new private output directory with existing parent')
    b=_read(source,'.glb'); d,buf,info=_glb(b)
    if expected_source_sha256 is not None and expected_source_sha256!=info['sha256']:
        raise ValueError('The source GLB changed since preflight; nothing was staged')
    if origin=='humanoit' and str(d.get('asset',{}).get('generator','')).startswith('XCE GNM'):
        raise ValueError('This is an XCE GNM export, not a Humanoit export; declare xce-gnm or unspecified')
    if project is not None:
        project_bytes=_read(project,'.humanoit');pi=_project(project_bytes)
    else:project_bytes=None;pi=None
    converted,fix=portable_glb(b);new,newbuf,final=_glb(converted)
    # Byte-for-byte vertex/index/UV/morph/skin/animation payloads must survive.
    # On WebP conversion, existing views/BIN stay in place; only PNG views append.
    oldlen=d['buffers'][0]['byteLength']
    if (any(d.get(k)!=new.get(k) for k in CRITICAL) or
        d.get('bufferViews',[])!=new.get('bufferViews',[])[:len(d.get('bufferViews',[]))] or
        buf[:oldlen]!=newbuf[:oldlen]):
        raise ValueError('Portable handoff would change original geometry, rig, morphs, animation or materials')
    if not fix['converted_webp'] and any(im.get('mimeType')=='image/webp' for im in new.get('images',[])):
        raise ValueError('WebP conversion incomplete')
    receipt={'schema':'xce.humanoit-handoff/1','source_origin_declared':origin,'origin_authenticated':False,
             'files':{'source':'source.glb','portable':'xce-portable.glb','project':'character.humanoit' if pi else None},
             'source':info,'portable':final,'project':pi,'file_exact':b==converted,
             'rig_morph_animation_accessor_bytes_preserved':True,'converted_webp':fix['converted_webp'],
             'editor_reopen_verified':False,'gnm_coefficients_imported_into_humanoit':False,
             'project_mesh_pairing_verified':False,'notice':'Project and GLB independently selected; exporter provenance and model likeness are not inferred.'}
    files={'source.glb':b,'xce-portable.glb':converted,'receipt.json':(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode()}
    if project_bytes is not None:files['character.humanoit']=project_bytes
    dest.mkdir(mode=0o700);created=[]
    try:
        for name,content in files.items():
            p=dest/name
            with p.open('xb') as f:created.append(p);f.write(content)
    except BaseException:
        for p in created:p.unlink(missing_ok=True)
        if not any(dest.iterdir()):dest.rmdir()
        raise
    return receipt
