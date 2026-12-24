"""Offline primary-model audit for XCE's optional external image-to-3D providers.

Reads only the named model files in a user-selected local snapshot. Does not
install dependencies, import ML packages, invoke external code or contact a
server. The primary weights alone cannot attest a functioning/licensed runner.
"""
import argparse
import hashlib
import json
from pathlib import Path
import stat

ROOT=Path(__file__).resolve().parents[2]
MANIFEST_PATH=Path('recipes/image3d-providers/primary-pins.json')
MANIFEST_SHA256='71af77f1cb00f8c819ee76e1bd008e2d28a7ffb56deeab180db1e67b112dafb1'

def provider_contract(provider,*,root=ROOT):
    raw=(Path(root)/MANIFEST_PATH).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=MANIFEST_SHA256:
        raise ValueError('Image3D primary source manifest hash mismatch')
    providers=json.loads(raw)['providers']
    if provider not in providers: raise ValueError('Unknown image3d provider')
    return providers[provider]

def _safe_snapshot_file(folder,name,revision,repo):
    parts=Path(name).parts
    if not parts or Path(name).is_absolute() or '..' in parts: raise ValueError('invalid_relative_path')
    if not folder.is_dir(): raise FileNotFoundError(folder)
    p=folder.joinpath(*parts)
    parent=folder
    for part in parts[:-1]:
        parent=parent/part
        if parent.is_symlink(): raise ValueError('symlinked_directory')
    if p.is_symlink():
        # Public HF cache layout: snapshot link can point to a direct blob
        # of this SAME model repo, never to arbitrary filesystem content.
        allowed=folder.parent.parent/'blobs'
        if not (folder.name==revision and folder.parent.name=='snapshots' and
                folder.parent.parent.name=='models--'+repo.replace('/','--') and
                allowed.is_dir() and not allowed.is_symlink()):
            raise ValueError('untrusted_symlink')
        p=p.resolve(strict=True)
        if p.parent!=allowed: raise ValueError('outside_blob_directory')
    st=p.stat()
    if not stat.S_ISREG(st.st_mode): raise ValueError('not_regular_file')
    return p,st.st_size

def _audit_files(snapshot,files,revision,repo,hash_files):
    folder=Path(snapshot).resolve()
    rows=[]
    for name,expected in files.items():
        row={'name':name,'expected_bytes':expected['bytes']}
        try:
            path,size=_safe_snapshot_file(folder,name,revision,repo)
            row['observed_bytes']=size
            if size!=expected['bytes']: row['status']='size_mismatch'
            elif not hash_files: row['status']='size_match_only'
            else:
                h=hashlib.sha256()
                with path.open('rb') as inp:
                    for block in iter(lambda:inp.read(4*1024*1024),b''): h.update(block)
                actual=h.hexdigest()
                row.update(sha256=actual,status='verified' if actual==expected['sha256'] else 'hash_mismatch')
        except FileNotFoundError: row['status']='missing'
        except (ValueError,OSError) as e:
            row['status']='unreadable'; row['reason']=str(e) if isinstance(e,ValueError) else type(e).__name__
        rows.append(row)
    return rows

def audit_primary_snapshot(provider, profile, snapshot, *,hash_files=True,root=ROOT):
    """Verify only registered files. A 'verified' primary set is never GPU proof."""
    if type(hash_files) is not bool: raise ValueError('hash_files must be boolean')
    spec=provider_contract(provider,root=root)
    if profile not in spec['profiles']: raise ValueError('Unknown input profile for provider')
    prof=spec['profiles'][profile]
    files={name:spec['files'][name] for name in prof['primary_files']}
    rows=_audit_files(snapshot,files,spec['model_revision'],spec['model_repo'].removeprefix('https://huggingface.co/'),hash_files)
    statuses={r['status'] for r in rows}
    status='primary_verified' if statuses=={'verified'} else ('size_match_only' if statuses=={'size_match_only'} else 'incomplete')
    return {'schema':'xce.image3d-primary-model-audit/1','provider':provider,'input_profile':profile,
            'primary_status':status,'primary_bytes':prof['primary_bytes'],'model_revision':spec['model_revision'],
            'code_commit_expected':spec['code_commit'],'files':rows,'remaining_components':spec['extra_components'],
            'runtime_ready':None,'gpu_inference':'not_tested','scope':'Primary model snapshot only. No executable or secondary model was verified. Nothing was downloaded.'}

def main(argv=None):
    p=argparse.ArgumentParser(description='XCE read-only primary weights audit. Does not download or execute providers.')
    p.add_argument('provider',choices=('pixal3d','trellis2'));p.add_argument('profile',choices=('single','multi'))
    p.add_argument('snapshot',type=Path);p.add_argument('--sizes-only',action='store_true')
    args=p.parse_args(argv)
    try: r=audit_primary_snapshot(args.provider,args.profile,args.snapshot,hash_files=not args.sizes_only)
    except ValueError as e: p.error(str(e))
    print(json.dumps(r,ensure_ascii=False,indent=2))
    return 0 if r['primary_status']=='primary_verified' else (3 if r['primary_status']=='size_match_only' else 2)

if __name__=='__main__': raise SystemExit(main())
