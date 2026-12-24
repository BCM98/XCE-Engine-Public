"""Additive XCE Image3D tool library, source/weight plans and typed routing."""
from __future__ import annotations
import importlib
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.request
import urllib.parse
import zipfile
import stat

TRIPO_IDS=('triposr','triposg')
IDS=('charactergen','humannova','pshuman','hi3d','supratex','anigen',*TRIPO_IDS)
USES=('personal','noncommercial-research','commercial')
TIERS=('low','medium','high','ultra')
MAX_ARCHIVE_BYTES=1024**3
MAX_UNPACK_BYTES=3*1024**3

def get_provider(pid):
    if pid not in IDS:raise ValueError('Unknown Image3D provider')
    return importlib.import_module('providers.'+pid)

def spec(pid):
    raw=dict(get_provider(pid).spec())
    if raw.get('id')!=pid or not re.fullmatch('[a-f0-9]{40}',raw.get('commit','')):raise ValueError('Invalid provider metadata: '+pid)
    return raw

def catalog():
    from xce.image3d_tools import catalog as previous
    return {'schema':'xce.image3d-extra-library/1','providers':[spec(p) for p in IDS],
            'legacy':previous(),'notice':'New optional adapters; no GPU inference verified here. No installer or driver changes.'}

def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def token(x):return hashlib.sha256(canon(x)).hexdigest()
def safe_path(p,kind=None):
    p=Path(p).expanduser().absolute()
    if '..' in p.parts or any(q.is_symlink() for q in (p,*p.parents)):raise ValueError('Symlink or traversal not allowed: '+str(p))
    if kind=='file' and not p.is_file():raise ValueError('Missing file: '+str(p))
    if kind=='dir' and not p.is_dir():raise ValueError('Missing directory: '+str(p))
    return p

def relative(name):
    p=Path(name)
    if not isinstance(name,str) or '\\' in name or ':' in name or p.is_absolute() or not p.parts or '..' in p.parts:raise ValueError('Unsafe library path')
    return p
def _url_allowed(url):
    p=urllib.parse.urlparse(url);host=p.hostname or ''
    return p.scheme=='https' and p.port in (443,None) and not p.username and not p.password and (host=='codeload.github.com' or host=='huggingface.co' or host=='hf.co' or host.endswith(('.huggingface.co','.hf.co')))
class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not _url_allowed(newurl):raise ValueError('Blocked download redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def item_fields(row,name):
    n=row.get('bytes');h=row.get('sha256');url=row.get('url')
    if type(n) is not int or n<=0 or not isinstance(h,str) or not re.fullmatch('[a-f0-9]{64}',h) or not isinstance(url,str) or not _url_allowed(url):raise ValueError('No verified download pin for '+str(name))
    relative(name);return {'path':name,'bytes':n,'sha256':h,'url':url}
def plan(pid,kind,cache,use_case='personal'):
    if use_case not in USES:raise ValueError('Unknown usage context')
    s=spec(pid);root=safe_path(cache);dest=root/pid/s['commit']/kind
    if kind=='source':
        src=s.get('source') or {}
        allowed=src.get('allow_download') is True
        if allowed:items=[item_fields(src,'source.zip')]
        else:items=[]
        reason=src.get('reason','Source pinned; local acquisition only')
    elif kind=='weights':
        allowed=s.get('weights_download_allowed') is True
        if use_case=='commercial' and s.get('license',{}).get('commercial_allowed') is not True:allowed=False
        if s.get('allowed_uses') and use_case not in s['allowed_uses']:allowed=False
        raw=[w for w in s.get('weights',[]) if isinstance(w,dict) and w.get('path') and w.get('bytes') and w.get('sha256') and w.get('allow_download',True)]
        items=[item_fields(w,w['path']) for w in raw] if allowed else []
        allowed=allowed and bool(items)
        reason=s.get('weights_reason','Only exact public pinned model files; separately licensed dependencies excluded')
    else:raise ValueError('Choose source or weights')
    base={'schema':'xce.image3d-extra-download/1','provider':pid,'kind':kind,'commit':s['commit'],'destination':str(dest),
          'use_case':use_case,'license':s.get('license',{}),'allowed':allowed,'reason':reason,'files':items,
          'total_bytes':sum(r['bytes'] for r in items)}
    states=[]
    for r in items:
        p=safe_path(dest/relative(r['path']))
        state='missing' if not p.exists() else ('verified' if p.is_file() and p.stat().st_size==r['bytes'] and sha(p)==r['sha256'] else 'conflict')
        states.append({'path':r['path'],'state':state})
    parent=dest
    while not parent.exists():parent=parent.parent
    pending=sum(r['bytes'] for r,st in zip(items,states) if st['state']=='missing')
    return dict(base,plan_sha256=token(base),observation={'files':states,'pending_bytes':pending,'free_bytes':shutil.disk_usage(parent).free})

def download(pid,kind,cache,accept,use_case='personal',offline=None,accept_license=False):
    p=plan(pid,kind,cache,use_case)
    if not accept_license or accept!=p['plan_sha256']:raise ValueError('Explicit exact download plan and license consent required')
    if not p['allowed']:raise ValueError(p['reason'])
    if any(x['state']=='conflict' for x in p['observation']['files']):raise ValueError('Existing file conflict; no overwrite')
    if p['observation']['pending_bytes']>p['observation']['free_bytes']:raise ValueError('Insufficient disk space')
    dest=Path(p['destination']);dest.mkdir(parents=True,exist_ok=True)
    lock=dest/'.download-lock'
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    try:
        for item in p['files']:
            target=safe_path(dest/relative(item['path']))
            if target.exists():
                if not target.is_file() or sha(target)!=item['sha256']:raise ValueError('File changed during download')
                continue
            target.parent.mkdir(parents=True,exist_ok=True)
            tmp=None
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent,delete=False,prefix='.part-') as f:
                    tmp=Path(f.name);n=0;h=hashlib.sha256()
                    if offline is not None:
                        src=safe_path(Path(offline)/relative(item['path']),'file').open('rb')
                    else:
                        req=urllib.request.Request(item['url'],headers={'Accept-Encoding':'identity','User-Agent':'XCE-Image3D-Extra/1'})
                        src=urllib.request.build_opener(_Redirect).open(req,timeout=90)
                    with src:
                        while chunk:=src.read(1024*1024):
                            n+=len(chunk)
                            if n>item['bytes']:raise ValueError('Download size exceeded')
                            f.write(chunk);h.update(chunk)
                    if n!=item['bytes'] or h.hexdigest()!=item['sha256']:raise ValueError('Download hash or size mismatch')
                if target.exists():raise ValueError('File appeared during download')
                os.link(tmp,target);tmp.unlink();tmp=None
            finally:
                if tmp:tmp.unlink(missing_ok=True)
        verify=plan(pid,kind,cache,use_case)
        if any(x['state']!='verified' for x in verify['observation']['files']):raise ValueError('Incomplete download')
        return {'schema':'xce.image3d-extra-download-receipt/1','provider':pid,'kind':kind,'verified':len(p['files']),'bytes':p['total_bytes'],'destination':str(dest),'executed':False}
    finally:lock.unlink(missing_ok=True)

def prepare_plan(pid,cache,use_case='personal'):
    """One explicit immutable approval for both exact source and model files.

    The approval hash deliberately excludes live cache observations. Repeat
    the same approved plan to resume missing bytes, never overwrite conflicts,
    and do not silently accept a different revision or use case.
    """
    if pid not in TRIPO_IDS:raise ValueError('Combined preparation supports TripoSR and TripoSG')
    subplans=[plan(pid,kind,cache,use_case) for kind in ('source','weights')]
    # Include all immutable sub-plan fields and exact per-kind approval hashes.
    packages=[{k:v for k,v in p.items() if k!='observation'} for p in subplans]
    base={'schema':'xce.image3d-tripo-prepare/1','provider':pid,'use_case':use_case,
          'cache':str(safe_path(cache)),'packages':packages,
          'allowed':all(p['allowed'] for p in subplans),
          'total_bytes':sum(p['total_bytes'] for p in packages),
          'notice':'One consent for the exact source and weights listed. No Python/pip, drivers, execution, or data uploads. Reuse this same token to resume verified downloads.'}
    observations=[p['observation'] for p in subplans]
    pending=sum(o['pending_bytes'] for o in observations)
    free=min(o['free_bytes'] for o in observations)
    conflict=any(f['state']=='conflict' for o in observations for f in o['files'])
    return dict(base,plan_sha256=token(base),observation={
      'packages':dict(zip(('source','weights'),observations)),
      'pending_bytes':pending,'free_bytes':free,'conflict':conflict,
      'ready':base['allowed'] and not conflict and pending==0})

def prepare(pid,cache,accept,use_case='personal',offline=None,accept_license=False):
    p=prepare_plan(pid,cache,use_case)
    if accept_license is not True or accept!=p['plan_sha256']:
        raise ValueError('Explicit exact combined preparation plan and license consent required')
    if not p['allowed']:raise ValueError('Unavailable source or weights package for selected use')
    if p['observation']['conflict']:raise ValueError('Existing cache file conflict; no overwrite')
    if p['observation']['pending_bytes']>p['observation']['free_bytes']:
        raise ValueError('Insufficient disk space for complete preparation')
    if offline is not None:
        offline=safe_path(offline,'dir')
        # Validate both offline package directories before touching the cache.
        for pkg in p['packages']:
            for row in pkg['files']:
                target=safe_path(Path(pkg['destination'])/relative(row['path']))
                if target.exists():continue
                f=safe_path(offline/pkg['kind']/relative(row['path']),'file')
                if f.stat().st_size!=row['bytes'] or sha(f)!=row['sha256']:
                    raise ValueError('Offline bundle differs from exact download pins')
    receipts=[]
    for pkg in p['packages']:
        src=offline/pkg['kind'] if offline is not None else None
        receipts.append(download(pid,pkg['kind'],cache,pkg['plan_sha256'],use_case,src,True))
    fresh=prepare_plan(pid,cache,use_case)
    if not fresh['observation']['ready'] or fresh['plan_sha256']!=accept:
        raise ValueError('Preparation changed or is incomplete; no readiness claimed')
    return {'schema':'xce.image3d-tripo-prepare-receipt/1','provider':pid,'use_case':use_case,
            'plan_sha256':accept,'verified':True,'packages':receipts,
            'source_archive':str(Path(p['packages'][0]['destination'])/'source.zip'),
            'model':p['packages'][1]['destination'],'executed':False,
            'notice':'Local source and model verified. Install trusted runtime dependencies separately; run offline.'}

def prepared_paths(pid,cache,use_case='personal'):
    p=prepare_plan(pid,cache,use_case)
    if not p['observation']['ready']:
        raise ValueError('Preparation missing/conflicted/not allowed. Use prepare-plan then approve prepare; run never downloads.')
    return {'source_archive':safe_path(Path(p['packages'][0]['destination'])/'source.zip','file'),
            'model':safe_path(p['packages'][1]['destination'],'dir'),
            'prepared_plan_sha256':p['plan_sha256']}

def extract_pinned_archive(archive,dest,source):
    archive=safe_path(archive,'file')
    if archive.stat().st_size!=source['bytes'] or sha(archive)!=source['sha256'] or archive.stat().st_size>MAX_ARCHIVE_BYTES:raise ValueError('Source archive failed pin')
    dest=Path(dest)
    if dest.exists():raise ValueError('Stage source must be new')
    with zipfile.ZipFile(archive) as z:
        rows=z.infolist()
        if not rows or len(rows)>20000 or sum(r.file_size for r in rows)>MAX_UNPACK_BYTES:raise ValueError('Source archive out of bounds')
        prefixes=set();seen=set();valid=[]
        for r in rows:
            p=relative(r.filename.rstrip('/'));prefixes.add(p.parts[0])
            if stat.S_ISLNK(r.external_attr>>16) or r.flag_bits&1:raise ValueError('Unsafe source archive entry')
            if len(p.parts)==1:
                if not r.is_dir():raise ValueError('Expected repository root')
                continue
            name=Path(*p.parts[1:]);key=name.as_posix().casefold()
            if key in seen:raise ValueError('Source archive duplicate/case collision')
            seen.add(key);valid.append((r,name))
        if len(prefixes)!=1:raise ValueError('Archive must contain one source root')
        dest.mkdir()
        for r,name in valid:
            target=dest/name
            if r.is_dir():target.mkdir(parents=True,exist_ok=True)
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(r) as src,target.open('xb') as out:shutil.copyfileobj(src,out)
    return dest
