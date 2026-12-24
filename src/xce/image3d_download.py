"""Consent-bound, on-demand download to the user's local XCE library.

No tokens, model loading, shell, package management or archive extraction.
A missing file is published only after both size and SHA-256 match; prior files
are never replaced, even when they do not match the registered snapshot.
"""
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import shutil
import ssl
import stat
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import build_opener, Request, HTTPRedirectHandler

from .image3d_primary_pins import ROOT, provider_contract
SOURCE_PINS = '102976fcaa19e26d016f1b5b147e7adc9d0c7990c1ed0cc2c3eae97286d1fb1c'
SOURCES_FILE=Path('recipes/image3d-providers/source-archives.json')
SCOPE='Primary model weights/configs only; not a runnable installation. No auxiliary dependencies, third-party gates or drivers will be installed.'
ARCHIVE_SCOPE='Pinned source ZIP only. No installation, extraction, code execution, recursive submodules or model weights.'
BLOCK=1024*1024

def _sources(root):
    b=(Path(root)/SOURCES_FILE).read_bytes()
    if hashlib.sha256(b).hexdigest()!=SOURCE_PINS:raise ValueError('Source archive manifest hash mismatch')
    return json.loads(b)

def _approved_host(url):
    u=urlparse(url)
    if u.scheme!='https' or u.username or u.password or u.port not in (443,None):return False
    h=u.hostname or ''
    return h in ('huggingface.co','codeload.github.com','hf.co') or h.endswith(('.huggingface.co','.hf.co'))

class _Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not _approved_host(newurl):raise ValueError('Blocked redirect outside the registered HTTPS origins')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def _open_remote(url):
    if not _approved_host(url):raise ValueError('Refused nonregistered URL')
    req=Request(url,headers={'User-Agent':'XCE-Image3D-Library/1','Accept-Encoding':'identity'})
    # No auth handler, cookies or implicit model-library helper.
    return build_opener(_Redirect).open(req,timeout=60)

def _canonical_dest(dest):
    if not str(dest).strip():raise ValueError('A destination is required')
    p=Path(dest).expanduser().absolute()
    if '..' in p.parts or p==p.parent:raise ValueError('Choose a dedicated local library directory')
    for part in (p,*p.parents):
        if part.is_symlink():raise ValueError('Refusing symlinked download destination')
        if part.exists() and not part.is_dir():raise ValueError('Download destination path is not a directory')
    return p

def _path(folder,name):
    f=Path(name)
    if len(f.parts)<1 or f.is_absolute() or '..' in f.parts:raise ValueError('Invalid relative library path')
    p=folder.joinpath(f)
    for q in (p,*p.parents):
        if q.is_symlink():raise ValueError('Refusing symlink in destination')
        if q==folder:break
    return p

def _content_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(4*BLOCK),b''):h.update(chunk)
    return h.hexdigest()

def _status(p,item):
    if not p.exists():return 'missing'
    s=p.stat()
    if not stat.S_ISREG(s.st_mode) or s.st_size!=item['bytes']:return 'conflict'
    return 'verified' if _content_hash(p)==item['sha256'] else 'conflict'

def _base(provider,profile,destination,root):
    folder=_canonical_dest(destination)
    if profile=='source':
        s=_sources(root).get(provider)
        if s is None:raise ValueError('Unregistered source provider')
        files=[{'name':s['filename'],'url':s['url'],'bytes':s['bytes'],'sha256':s['sha256']}]
        rev=s['commit'];repo=s['repo'];lic=s['license'];scope=ARCHIVE_SCOPE;external=[];eligible=s['production_download_allowed'];terms=s['license_url']
    else:
        s=provider_contract(provider,root=root)
        if profile not in s['profiles']:raise ValueError('Unknown download profile')
        rev=s['model_revision'];repo=s['model_repo'];lic=s['primary_model_license'];scope=SCOPE;external=s['extra_components'];eligible=True;terms=repo+'/blob/'+rev+'/README.md'
        files=[dict(name=k,url=f'{repo}/resolve/{rev}/{k}',**s['files'][k]) for k in s['profiles'][profile]['primary_files']]
    return {'schema':'xce.image3d-download-plan/1','provider':provider,'profile':profile,'revision':rev,
            'source':repo,'license':lic,'license_url':terms,'download_allowed':eligible,'scope':scope,'separate_dependencies':external,'destination':str(folder),
            'files':files,'total_bytes':sum(x['bytes'] for x in files)}

def _token(base):
    return hashlib.sha256(json.dumps(base,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()

def _space(p):
    while not p.exists():p=p.parent
    return shutil.disk_usage(p).free

def make_plan(provider,profile,destination,*,root=ROOT):
    """Read-only plan. profile: single / multi for weights, source for ZIP."""
    base=_base(provider,profile,destination,root);folder=Path(base['destination']);obs=[]
    for item in base['files']:
        path=_path(folder,item['name']);obs.append({'name':item['name'],'status':_status(path,item)})
    pending=sum(item['bytes'] for item,s in zip(base['files'],obs) if s['status']=='missing'); free=_space(folder)
    return dict(base,plan_sha256=_token(base),observation={'files':obs,'missing_bytes':pending,
                'free_bytes':free,'enough_space':free>=pending,'conflict':any(s['status']=='conflict' for s in obs)})

def _transient(e):
    if isinstance(e,HTTPError):return e.code in (408,429,500,502,503,504)
    if isinstance(e,URLError):
        return isinstance(e.reason,(TimeoutError,ConnectionError)) and not isinstance(e.reason,ssl.SSLError)
    return isinstance(e,(TimeoutError,ConnectionResetError,ConnectionAbortedError,http.client.IncompleteRead,ConnectionRefusedError))

def _stage(item,folder,report=None):
    p=_path(folder,item['name'])
    p.parent.mkdir(parents=True,exist_ok=True)
    _path(folder,item['name'])
    for attempt in range(2):
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=p.parent,suffix='.part',prefix='.xce-',delete=False) as f:
                tmp=Path(f.name)
                with _open_remote(item['url']) as resp:
                    length=resp.headers.get('Content-Length')
                    if length is not None and int(length)!=item['bytes']:raise ValueError('Remote length mismatch: '+item['name'])
                    h=hashlib.sha256();count=0;last_count=0;last_t=time.monotonic()
                    if report:report(0,attempt+1)
                    while count<=item['bytes']:
                        data=resp.read(min(BLOCK,item['bytes']-count+1))
                        if not data:break
                        count+=len(data)
                        if count>item['bytes']:raise ValueError('Too many bytes: '+item['name'])
                        f.write(data);h.update(data)
                        if report and (count-last_count>=8*BLOCK or time.monotonic()-last_t>=.25):
                            report(count,attempt+1);last_count=count;last_t=time.monotonic()
                    if count!=item['bytes'] or not hmac.compare_digest(h.hexdigest(),item['sha256']):
                        raise ValueError('Download size/hash mismatch: '+item['name'])
                f.flush();os.fsync(f.fileno())
            _path(folder,item['name'])
            # Unlike replace/rename, hard-link publication never replaces an
            # existing name. If the filesystem does not support it, fail closed.
            try:os.link(tmp,p)
            except FileExistsError:
                if _status(p,item)!='verified':raise ValueError('Conflicting file appeared during download')
                return 'verified_by_other_writer',attempt+1
            return 'downloaded',attempt+1
        except (ValueError,OSError,HTTPError,URLError,http.client.IncompleteRead) as e:
            if attempt>0 or not _transient(e):raise
        finally:
            if tmp is not None:tmp.unlink(missing_ok=True)
    raise AssertionError('unreachable')

def download(plan,accepted_plan_sha256,progress=None,*,root=ROOT):
    """Execute this exact plan after explicit confirmation. Recheck disk and pins."""
    if not isinstance(plan,dict) or type(accepted_plan_sha256) is not str:raise ValueError('Exact accepted download plan required')
    base={k:v for k,v in plan.items() if k not in ('observation','plan_sha256')}
    token=_token(base)
    if not hmac.compare_digest(str(plan.get('plan_sha256','')),token) or not hmac.compare_digest(accepted_plan_sha256,token):
        raise ValueError('Download plan was altered or not accepted')
    if base!=_base(base['provider'],base['profile'],base['destination'],root):
        raise ValueError('Not the trusted provider plan')
    if not base['download_allowed']:raise ValueError('Reference-only: this archive forbids production use; no automated download')
    current=make_plan(base['provider'],base['profile'],base['destination'],root=root)
    obs=current['observation']
    if obs['conflict']:raise ValueError('Conflicting existing file: nothing will be overwritten')
    if not obs['enough_space']:raise ValueError('Insufficient free disk space for this plan')
    folder=Path(base['destination']);folder.mkdir(parents=True,exist_ok=True)
    result=[]; downloaded=0; done=0
    for item,state in zip(base['files'],obs['files']):
        if state['status']=='verified': status,attempts='already_verified',0
        else:
            def partial(n,attempt):
                if progress is not None:
                    progress({'current_file':item['name'],'status':'downloading','attempt':attempt,
                              'file_bytes':n,'file_total_bytes':item['bytes'],'downloaded_bytes':downloaded+n,
                              'verified_bytes':done,'completed_bytes':done+n,'total_bytes':base['total_bytes']})
            status,attempts=_stage(item,folder,partial if progress is not None else None)
            if status=='downloaded':downloaded+=item['bytes']
        result.append({'name':item['name'],'bytes':item['bytes'],'sha256':item['sha256'],'status':status,'attempts':attempts})
        done+=item['bytes']
        if progress is not None:progress(dict(result[-1],current_file=item['name'],file_bytes=item['bytes'],
            file_total_bytes=item['bytes'],downloaded_bytes=downloaded,verified_bytes=done,completed_bytes=done,total_bytes=base['total_bytes']))
    return {'schema':'xce.image3d-download-receipt/1','plan_sha256':token,
            'provider':base['provider'],'profile':base['profile'],'source':base['source'],'revision':base['revision'],
            'license':base['license'],'license_url':base['license_url'],'scope':base['scope'],'separate_dependencies':base['separate_dependencies'],
            'destination':str(folder),'total_bytes':base['total_bytes'],'downloaded_bytes':downloaded,
            'files':result,'installed_or_executed':False,'gpu_inference':'not_tested'}
