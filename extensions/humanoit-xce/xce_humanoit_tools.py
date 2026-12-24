"""Consent-bound source and format reference pack, not a Humanoit installer.

Only original code/docs explicitly selected in the SHA-256 manifest are copied.
No thumbnails, private packages, artwork, models, service calls or npm hooks.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

COMMIT = '7c9c8984a696cb7cc65d9bc0a5bf421b79cc6da4'
REPO_URL = 'https://github.com/azakhary/humanoit'
RAW = 'https://raw.githubusercontent.com/azakhary/humanoit/' + COMMIT + '/'
PINS_SHA = 'c6465d649cd5c32429a5ec2edd212ef6b5f4bbc617a877387068d1933e347022'
SOURCE_BYTES = 19544180
SOURCE_SHA256 = '8139a9e2bb6980425b5d353721566351c06ef964e100836261feab27d27cc156'
PREFIX = 'humanoit-' + COMMIT + '/'
NOTICE = {'license': 'MIT for the selected original source/docs; keep copyright and grant.',
          'scope_url': f'{REPO_URL}/blob/{COMMIT}/LICENSES.md',
          'license_url': f'{REPO_URL}/blob/{COMMIT}/LICENSE',
          'excluded': ['character models and rig/DNA data', 'textures and preset assets',
                       'artwork, screenshots, promotional media and branding', 'private files',
                       'separately licensed third-party code, binaries, tools and datasets']}


def _rows():
    p=Path(__file__).with_name('humanoit-source-pins.json')
    if p.is_symlink() or not p.is_file() or p.stat().st_size>50000:raise ValueError('Missing Humanoit manifest')
    b=p.read_bytes()
    if hashlib.sha256(b).hexdigest()!=PINS_SHA:raise ValueError('Humanoit manifest changed')
    d=json.loads(b)
    if d['source_commit']!=COMMIT:raise ValueError('Humanoit manifest revision mismatch')
    return [{**v,'url':RAW+v['path']} for v in d['files']]


def _notice():
    return {**NOTICE,'excluded':list(NOTICE['excluded'])}


def catalog():
    files=_rows()
    return {'schema':'xce.humanoit-catalog/1','id':'humanoit','label':'Humanoit','commit':COMMIT,
            'source':REPO_URL,'license':_notice(),'packages':[{
            'id':'source-reference','purpose':'Read original format/geometry helpers and documentation; not a runnable editor.',
            'bytes':sum(r['bytes'] for r in files),'file_count':len(files),'files':files}],
            'full_upstream_archive':{'audit_only':True,'auto_download':False,'bytes':SOURCE_BYTES,
                                   'sha256':SOURCE_SHA256,'verified_git_blob_count':2370,
                                   'url':'https://codeload.github.com/azakhary/humanoit/zip/'+COMMIT,
                                   'note':'Optional local input to extract only the selected files. XCE does not obtain the mixed-license full archive.'},
            'runtime':{'included':False,'assets_included':False,'private_assets_checked':False,
                       'requires':'A separately prepared licensed private asset directory incl. CharacterRuntime, Materials and Library; browser preview needs Node.js >=22.12 and installed dependencies.',
                       'source':f'{REPO_URL}/blob/{COMMIT}/docs/packages.md'},
            'notice':'Private content rights are not implied by public MIT code. No auto-launch, npm, Companion, hosted editor, reference uploads or asset downloads.'}


def _safe(path):
    p=Path(path).expanduser().absolute()
    if '..' in p.parts:raise ValueError('No parent traversal in Humanoit source paths')
    for q in (p,*p.parents):
        if q.is_symlink() or (getattr(q,'is_junction',lambda:False)()):
            raise ValueError('No symlinks or junctions in source paths')
        if q.exists() and getattr(q.lstat(),'st_file_attributes',0) & getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024):
            raise ValueError('Unsupported reparse point')
    return p


def _dest(cache):
    p=_safe(cache)
    return _safe(p/'humanoit'/'source-reference'/COMMIT)


def _valid_file(p,row):
    p=_safe(p)
    if not p.is_file() or p.stat().st_size!=row['bytes']:return False
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==row['sha256']


def _state(dest, rows):
    if not dest.exists():return 'not-installed'
    if not dest.is_dir():return 'conflict'
    files={r['path'] for r in rows}
    folders={str(p.as_posix()) for f in files for p in Path(f).parents if p!=Path('.')}
    try:
        def inventory(p):
            for child in p.iterdir():
                _safe(child)
                rel=child.relative_to(dest).as_posix()
                if rel in folders and child.is_dir():inventory(child)
                elif rel not in files or not child.is_file():raise ValueError('Unexpected cache entry')
        inventory(dest)
        if not all(_valid_file(dest/r['path'],r) for r in rows):return 'conflict'
    except (ValueError,OSError):return 'conflict'
    return 'verified'


def plan(cache):
    d=_dest(cache);rows=_rows()
    base={'schema':'xce.humanoit-source-plan/1','commit':COMMIT,'package':'source-reference',
          'destination':str(d),'files':rows,'total_bytes':sum(r['bytes'] for r in rows),'license':_notice(),
          'source_modes':['fixed-public-https','selected-local-pinned-zip','selected-local-exact-files']}
    token=hashlib.sha256(json.dumps(base,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    state=_state(d,rows)
    return {**base,'plan_sha256':token,'state':state,'pending_bytes':0 if state=='verified' else base['total_bytes']}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('Pinned Humanoit raw file redirected; refresh source audit')


def _fetch(row):
    for attempt in range(2):
        try:
            request=urllib.request.Request(row['url'],headers={'User-Agent':'XCE-Humanoit/1','Accept-Encoding':'identity'})
            with urllib.request.build_opener(_NoRedirect).open(request,timeout=35) as f:
                return f.read(row['bytes']+1)
        except (urllib.error.URLError,TimeoutError,ConnectionError) as exc:
            if attempt or (isinstance(exc,urllib.error.HTTPError) and exc.code not in (408,429,500,502,503,504)):
                raise ValueError('Could not obtain pinned public Humanoit file: '+row['path']) from None
            time.sleep(0.25)


def _store(stage,row,raw):
    if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=row['sha256']:
        raise ValueError('File differs from SHA-256 or size pin: '+row['path'])
    p=stage/row['path'];p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('xb')as f:f.write(raw)


def _copy_checkout(stage,rows,src):
    # Do not enumerate a user checkout, read its environment files, or follow asset locations.
    for r in rows:
        p=_safe(src/r['path'])
        if not p.is_file() or p.stat().st_size!=r['bytes']:raise ValueError('Missing selected original source file: '+r['path'])
        with p.open('rb')as f:_store(stage,r,f.read(r['bytes']+1))


def _copy_zip(stage,rows,src):
    if not _valid_file(src,{'bytes':SOURCE_BYTES,'sha256':SOURCE_SHA256}):
        raise ValueError('The optional official source ZIP must match the exact archive pin')
    # Never extractall: this archive also contains files outside our license scope.
    with zipfile.ZipFile(src) as z:
        for r in rows:
            name=PREFIX+r['path'];i=z.getinfo(name)
            if i.is_dir() or i.file_size!=r['bytes'] or i.flag_bits & 1 or stat.S_ISLNK(i.external_attr>>16):
                raise ValueError('Invalid selected source ZIP member')
            with z.open(i)as f:_store(stage,r,f.read(r['bytes']+1))


def download(cache,accept_plan,accept_license=False,offline_source=None):
    q=plan(cache)
    if not (accept_license is True and accept_plan==q['plan_sha256']):
        raise ValueError('Explicit acceptance of this exact source plan and license required')
    if q['state']=='conflict':raise ValueError('Conflicting or modified source cache; nothing overwritten')
    dest=Path(q['destination']);rows=q['files']
    result={'schema':'xce.humanoit-source-receipt/1','commit':COMMIT,'plan_sha256':accept_plan,
            'destination':str(dest),'verified_files':len(rows),'verified_bytes':q['total_bytes'],
            'executed':False,'editor_installed':False,'private_assets_included':False}
    if q['state']=='verified':return {**result,'status':'already-verified'}
    src=_safe(offline_source) if offline_source is not None else None
    if src is not None and not(src.is_dir() or src.is_file()):raise ValueError('Select a local pinned ZIP or original source folder')
    dest.parent.mkdir(parents=True,exist_ok=True);_safe(dest.parent)
    if shutil.disk_usage(dest.parent).free<q['total_bytes']:raise ValueError('Insufficient disk space')
    lock=dest.parent/(COMMIT+'.install.lock')
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    try:
        if dest.exists() or dest.is_symlink():raise ValueError('Destination changed; inspect plan again')
        with tempfile.TemporaryDirectory(prefix='.reference-',dir=dest.parent) as name:
            stage=Path(name)/'pack';stage.mkdir(mode=0o700)
            if src is not None:
                if src.is_dir():_copy_checkout(stage,rows,src)
                else:_copy_zip(stage,rows,src)
            else:
                # Downloads are data-only and every member is independently pinned.
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                    for row,raw in zip(rows,pool.map(_fetch,rows)):_store(stage,row,raw)
            if _state(stage,rows)!='verified':raise ValueError('Staged reference pack verification failed')
            if dest.exists() or dest.is_symlink():raise ValueError('Destination changed; not overwriting')
            stage.rename(dest)
        return {**result,'status':'verified'}
    finally:lock.unlink(missing_ok=True)


def doctor(cache):
    d=_dest(cache);rows=_rows()
    return {'schema':'xce.humanoit-cache-doctor/1','state':_state(d,rows),'destination':str(d),
            'expected_files':len(rows),'commit':COMMIT,'editor_runtime':'NOT_CHECKED',
            'private_assets':'NOT_INSPECTED','network':False,'executed':False}


def main(argv=None):
    p=argparse.ArgumentParser(prog='xce-humanoit-source');s=p.add_subparsers(dest='op',required=True)
    s.add_parser('catalog')
    for name in ('download-plan','download','cache-doctor','source-doctor'):
        q=s.add_parser(name);q.add_argument('--cache',type=Path,required=True)
        if name=='download':
            q.add_argument('--accept-plan',required=True);q.add_argument('--accept-license',action='store_true')
            q.add_argument('--offline-source',type=Path,help='Exact pinned full ZIP or source folder; extract only the selected 21 files')
    a=p.parse_args(argv)
    try:
        if a.op=='catalog':o=catalog()
        elif a.op=='download-plan':o=plan(a.cache)
        elif a.op=='download':o=download(a.cache,a.accept_plan,a.accept_license,a.offline_source)
        else:o=doctor(a.cache)
        print(json.dumps(o,ensure_ascii=False,indent=2));return 0
    except (OSError,ValueError,RuntimeError,zipfile.BadZipFile) as exc:
        print(json.dumps({'status':'error','message':str(exc)},ensure_ascii=False),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
