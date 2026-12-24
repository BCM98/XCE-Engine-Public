"""Read-only preflight for XCE's *explicitly selected*, separate provider runtime.

A pinned, clean Git checkout and a verified primary snapshot are necessary, not
proof that installed Python packages, built extensions or secondary weights
are trusted. GPU eligibility is a probe, not a speed/VRAM guarantee.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

from .image3d_primary_pins import audit_primary_snapshot

BACKENDS = {'pixal3d':('pixal3d','single'), 'pixal3d-mv':('pixal3d','multi'),
            'trellis2':('trellis2','single')}
DECIMAL_24GB = 24_000_000_000

def _git(repo, *args):
    # Do not inherit Git directory/index/context overrides from a caller's shell.
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_TERMINAL_PROMPT='0',LC_ALL='C')
    cmd=['git','-c','core.fsmonitor=false','-c','core.untrackedCache=false','-C',str(repo),*args]
    try:
        return subprocess.run(cmd,env=env,capture_output=True,check=True,timeout=60).stdout
    except (OSError,subprocess.SubprocessError) as exc:
        raise ValueError('Cannot verify the selected local Git checkout: '+args[0]) from exc


def check_checkout(repo, expected_revision):
    """Refuse a subdirectory, wrong revision, changed/untracked files or incomplete submodules."""
    p = Path(repo).expanduser()
    if p.is_symlink() or not p.is_dir() or not isinstance(expected_revision,str) or not re.fullmatch('[0-9a-f]{40}',expected_revision):
        raise ValueError('Expected a local provider Git root and exact pinned revision')
    p = p.resolve()
    top = Path(os.fsdecode(_git(p,'rev-parse','--show-toplevel')).rstrip('\r\n')).resolve()
    if top != p: raise ValueError('Select the actual provider Git root, not a subdirectory')
    observed = _git(p,'rev-parse','--verify','HEAD^{commit}').decode('ascii').strip()
    if observed != expected_revision:
        raise ValueError('Provider revision differs from the registered source')
    if _git(p,'status','--porcelain=v1','-z','--untracked-files=all','--ignore-submodules=none'):
        raise ValueError('Provider checkout must contain no tracked changes or untracked files')
    # Skipped files can be silently absent or modified without ordinary status reports.
    # Require an ordinary complete checkout; sparse working trees are not reviewed.
    tracked = _git(p,'ls-files','-v','-z').split(b'\0')
    if any(row and (row[0:1].islower() or row.startswith(b'S ')) for row in tracked):
        raise ValueError('Sparse or assume-unchanged files are not supported in the provider checkout')
    subs = _git(p,'submodule','status','--recursive').splitlines()
    if any(not line.startswith(b' ') for line in subs):
        raise ValueError('Provider submodules must be initialized at their pinned revisions')
    return {'state':'pinned_clean_checkout','repo':str(p),'revision':observed,
            'registered_submodules':len(subs),
            'scope':'Git working-tree status and recursive initialized submodule revisions only. Ignored build artifacts, installed dependencies and external model caches are not attested.'}


def check_primary(backend,model_dir):
    """Stream/check every primary file. Never ask the backend to download missing data."""
    if backend not in BACKENDS:raise ValueError('Unknown local image3D backend')
    provider,profile=BACKENDS[backend]
    audit = audit_primary_snapshot(provider, profile, model_dir, hash_files=True)
    if audit['primary_status']!='primary_verified':
        failures=[r['name'] for r in audit['files'] if r['status']!='verified']
        raise ValueError('Cannot run: primary model files are missing or not verified: '+', '.join(failures[:4]))
    return audit


def check_hardware(backend,probe_result):
    """Use the provider's actual default CUDA device; do not sum VRAM across cards."""
    if backend not in BACKENDS:raise ValueError('Unknown local image3D backend')
    hw=probe_result if isinstance(probe_result,dict) else {}
    devices=hw.get('devices',[])
    idx=hw.get('current_device',0)
    if hw.get('platform')!='linux':
        reason='The locally reviewed provider runner requires Linux; native Windows/macOS are not verified.'
    elif not hw.get('cuda') or not isinstance(devices,list) or not devices:
        reason='No usable CUDA device was detected in the selected Python runtime.'
    elif type(idx)!=int or not 0<=idx<len(devices) or not isinstance(devices[idx],dict):
        reason='No usable default CUDA device was detected.'
    else:
        card=devices[idx]; vram=card.get('vram_bytes',0)
        if type(vram)!=int or vram<=0:
            reason='The available memory capacity of the default CUDA device was not reported.'
        elif backend=='trellis2' and vram<DECIMAL_24GB:
            reason='TRELLIS.2 documents at least 24 GB VRAM on one NVIDIA GPU.'
        else:
            warning=('Pixal3D has no published universal VRAM floor; below 24 GB use low-VRAM mode and expect possible out-of-memory errors.'
                     if backend.startswith('pixal3d') and vram<DECIMAL_24GB else None)
            return {'ready':True,'state':'hardware_candidate','default_device':idx,'device':card,
                    'warning':warning,'reason':'GPU probe passed; model execution and performance are not verified.'}
    return {'ready':False,'state':'blocked_hardware','default_device':idx,'reason':reason}
