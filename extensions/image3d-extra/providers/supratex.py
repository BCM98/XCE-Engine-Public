"""Opt-in local SUPRA-Tex single-image adapter; no upstream imports at discovery.

Pinned primary weights are optional downloads. The adapter never obtains DINOv3,
downloads runtime dependencies, synthesizes a back view, or accepts Hub access
on anyone's behalf. Linux offline/network confinement is a separate prerequisite.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil

COMMIT = '8d5f93f264c043c8447a25a0634f68a6dd95c5fa'
MODEL_REVISION = '1bc02eb969a8ed0f1418c2bbe1e409a8481f834c'
REPO = 'https://github.com/Supra-3D/SUPRA-Tex'
WEIGHTS = 'https://huggingface.co/supra3d/supra-tex'
PIN_SHA = '13b6af6d83e94cdebef490a6b6c0af7fd427c885d8b6f957934bac8eb66317dc'
BINDINGS = '_supra-bindings'
TIERS = {'low': (1024, 50000), 'medium': (1024, 100000),
         'high': (2048, 250000), 'ultra': (4096, 500000)}
_PRIMARY = 'project/completion/denoiser_step0030000.safetensors'


def _pins():
    path = Path(__file__).with_name('supratex_pins.json')
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 100000:
        raise ValueError('Missing local SUPRA pins')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN_SHA:
        raise ValueError('Changed SUPRA model inventory')
    return json.loads(raw)


def _files(pins):
    return [*pins['project'], *(r for dep in pins['external'] for r in dep['files'])]


def spec():
    p = _pins()
    return {
        'id': 'supratex', 'label': 'SUPRA-Tex', 'repo_url': REPO, 'commit': COMMIT,
        'source': {'url': f'https://codeload.github.com/Supra-3D/SUPRA-Tex/zip/{COMMIT}',
                   'sha256': None, 'bytes': None, 'allow_download': False,
                   'reason': 'Manual pinned checkout only; full archive also contains separately licensed vendor code and demonstration media.'},
        'license': {
            'code': 'MIT for original SUPRA-Tex code; bundled code includes DINOv3, Apache-2.0 and MIT.',
            'model': 'This pinned HF completion is MIT; the Qwen material adapter and Qwen base are restricted to noncommercial research/evaluation.',
            'commercial_allowed': False, 'research_only': True,
            'note': 'The repository MODEL_LICENSE covers weights expressly released under it, restricts commercial distribution/inference services and distinguishes finished outputs. It does not override the Qwen terms for this full pipeline or third-party rights. Do not use this adapter to generate commercial client assets.',
            'sources': [f'{REPO}/blob/{COMMIT}/MODEL_LICENSE', f'{REPO}/blob/{COMMIT}/THIRD_PARTY_NOTICES.md',
                        f'{WEIGHTS}/blob/{MODEL_REVISION}/completion/LICENSE',
                        f'{WEIGHTS}/blob/{MODEL_REVISION}/material/LICENSE',
                        'https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m']},
        'allowed_uses': ['noncommercial-research'], 'requires_noncommercial_research': True,
        'weights': [dict(r, allow_download=True) for r in p['project']],
        'weights_download_allowed': True,
        'weights_reason': 'Only 9 public first-party files; direct license consent and noncommercial research required. Gated and external models are never fetched by this adapter.',
        'model_revision': MODEL_REVISION, 'model_files': [r['path'] for r in _files(p)],
        'payload_bytes': sum(r['bytes'] for r in _files(p)),
        'dependencies': [{k: v for k, v in row.items() if k != 'files'} for row in p['external']],
        'gpu': {'os': 'Linux x86_64', 'type': 'NVIDIA CUDA', 'upstream_example_vram_gb': 24,
                'runtime': 'Prepared Python 3.10, PyTorch 2.6 / CUDA 12.4, native extensions; 24 GB 3090 is upstream evidence, not measured by XCE.'},
        'mode': 'image-to-pbr-glb', 'ready': True,
        'reason': 'Conditional local adapter only. Needs authorized DINOv3, complete pinned prepared data, explicit noncommercial research license confirmation and isolated GPU runtime. GPU inference not verified by XCE.',
        'inputs': ['Single PNG RGBA with explicit non-opaque foreground alpha.'],
        'outputs': ['model.glb'], 'upstream_receipt': 'model_work/run.json',
        'tier_settings': {k: {'texture_size': v[0], 'decimation_target': v[1]} for k, v in TIERS.items()},
        'limits': ['Single-view only; no image generator, auto-back-view, RMBG or service.',
                   'No raw GLB + image texturing shortcut: upstream texturing.py expects geometry and camera-bound albedo/MRA observations.',
                   'Knobs change export targets, not trained models. Low and Medium both use the smallest supported native atlas (1024).']}


def _path(p):
    p = Path(p).expanduser().absolute()
    if '..' in p.parts or p.resolve() != p:
        raise ValueError('SUPRA paths cannot traverse symlinks or parent components')
    return p


def _verify_image(p):
    from PIL import Image
    if p.suffix.lower() != '.png' or not p.is_file() or not 0 < p.stat().st_size <= 64 * 1024**2:
        raise ValueError('SUPRA requires a local PNG with foreground alpha')
    with Image.open(p) as im:
        if im.format != 'PNG' or im.mode != 'RGBA' or im.width * im.height > 16_777_216:
            raise ValueError('SUPRA expects one RGBA PNG up to 16 megapixels')
        if getattr(im, 'n_frames', 1) != 1:
            raise ValueError('A single-view input is required')
        lo, hi = im.getchannel('A').getextrema()
        if lo == 255 or hi == 0:
            raise ValueError('PNG must have non-opaque alpha and visible foreground')


def _inputs(job):
    if job.get('use_case') != 'noncommercial-research' or job.get('accept_license') is not True:
        raise ValueError('Full SUPRA-Tex with Qwen is restricted to explicitly accepted noncommercial research/evaluation')
    if job.get('mesh') is not None:
        raise ValueError('SUPRA image adapter does not accept a mesh; the upstream texture-only operation requires prepared camera/material observations')
    if job.get('views') or job.get('aux'):
        raise ValueError('Only a single authorized RGBA image is accepted; no views bundle or auxiliary code paths')
    tier, seed = job['tier'], job['seed']
    if tier not in TIERS or type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError('Invalid SUPRA tier or seed')
    image, model, out, repo = [_path(job[k]) for k in ('image', 'model', 'output', 'repo')]
    py = Path(job['python'])  # a selected venv python may be a symlink
    staged_later = not out.exists() and repo == out / '_repo'
    if not py.is_absolute() or not py.is_file() or not (repo.is_dir() or staged_later) or not model.is_dir():
        raise ValueError('SUPRA requires an explicit local Python, pinned source tree and prepared model directory')
    if any(out == q or out.is_relative_to(q) for q in (model, repo)):
        raise ValueError('Choose a private output folder outside input/model/source trees')
    _verify_image(image)
    return py, repo, model, out, image, seed, TIERS[tier]


def command(job):
    py, repo, _model, out, image, seed, (tex, tris) = _inputs(job)
    entry = repo / 'scripts/run_example.py'
    staged_later = not out.exists() and repo == out / '_repo'
    if not staged_later and (not entry.is_file() or entry.is_symlink()):
        raise ValueError('Pinned SUPRA source entry scripts/run_example.py is missing')
    return [str(py), str(entry), '--config', str(out / BINDINGS / 'models.json'),
            '--input', str(image), '--output', str(out / 'model.glb'),
            '--use-input-alpha', '--attention', 'sdpa', '--', '--seed', str(seed),
            '--texture-size', str(tex), '--decimation-target', str(tris), '--texture-format', 'png']


def _verify_row(model, row):
    path = model / row['path']
    resolved = path.resolve()
    if not resolved.is_relative_to(model) or not resolved.is_file() or resolved.stat().st_size != row['bytes']:
        raise ValueError('Missing, wrong-sized or externally linked model file: ' + row['path'])
    if 'sha256' in row:
        h = hashlib.sha256()
        expected = row['sha256']
    else:
        # Small external configs are identified by their publisher's pinned Git
        # blob OID (HF API), not a SHA-256 falsely inferred from the revision.
        h = hashlib.sha1(b'blob ' + str(row['bytes']).encode('ascii') + b'\0', usedforsecurity=False)
        expected = row['git_blob_sha1']
    with resolved.open('rb') as f:
        for chunk in iter(lambda: f.read(4 * 1024**2), b''):
            h.update(chunk)
    if h.hexdigest() != expected:
        raise ValueError('Pinned model file hash mismatch: ' + row['path'])
    return resolved


def _bind(dst, src):
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.symlink_to(src)


def prepare(job):
    """Post-consent: construct a private allowlisted runtime view; never run upstream setup.

    Local prepared input uses publisher defaults project/ and external/. Materialize
    external cache links in that tree first. Do not trust code paths in models.json.
    The staged repo + publisher data must remain unchanged during the run.
    """
    _, repo, model, out, _, _, _ = _inputs(job)
    private = out / BINDINGS
    runtime = repo / 'deployment/runtime'
    for name in ('geometry/pipeline.json', 'naf/hubconf.py'):
        if not (runtime / name).is_file():
            raise ValueError('Incomplete pinned SUPRA runtime: ' + name)
    if not (runtime / 'qwen').is_dir():
        raise ValueError('Missing pinned Qwen code in staged SUPRA source')
    # Check every byte before creating a private model view. No cache mutation or
    # reliance on user-authored runtime paths, executable overlays or unpinned .pt.
    checked = [(r['path'], _verify_row(model, r)) for r in _files(_pins())]
    private.mkdir(mode=0o700, exist_ok=False)
    try:
        for rel, real in checked:
            _bind(private / rel, real)
            if rel.startswith('external/geometry/'):
                _bind(private / 'geometry' / rel.removeprefix('external/geometry/'), real)
        (private / 'geometry/dino').symlink_to(private / 'external/dino', target_is_directory=True)
        shutil.copyfile(runtime / 'geometry/pipeline.json', private / 'geometry/pipeline.json')
        cache = private / 'torch/hub'
        cache.mkdir(parents=True)
        shutil.copytree(runtime / 'naf', cache / 'valeoai_NAF_main')
        _bind(cache / 'checkpoints/naf_release.pth', private / 'external/naf/naf_release.pth')
        config = {
            'moge_model': 'external/moge2/model.pt', 'rmbg_model': None, 'torch_home': 'torch',
            'geometry_package': str(runtime / 'geometry'), 'geometry_model': 'geometry',
            'qwen_runtime': str(runtime / 'qwen'), 'material_base': 'external/qwen-base',
            'material_model': 'project/material', 'pretrained': 'project/completion',
            'model_config': 'project/completion/config.json', 'checkpoint': _PRIMARY,
            'trellis_root': 'external/vae'}
        with (private / 'models.json').open('x', encoding='utf-8') as f:
            json.dump(config, f, sort_keys=True)
            f.write('\n')
    except Exception:
        shutil.rmtree(private)
        raise
    job['_supra_owned_bindings'] = str(private)
    return {'pinned_model_files': len(checked)}


def collect(job):
    """Require the pinned frontend's own completion receipt before XCE can claim a run."""
    out = _path(job['output'])
    evidence = _path(out / 'model_work' / 'run.json')
    if not evidence.is_file() or not 0 < evidence.stat().st_size <= 8 * 1024**2:
        raise ValueError('Missing or oversized upstream SUPRA receipt')
    with evidence.open(encoding='utf-8') as stream:
        r = json.load(stream)
    expected = {'status': 'complete', 'stage': 'complete', 'output': str(out / 'model.glb'),
                'input': str(_path(job['image'])), 'seed': job['seed'],
                'material_backend': 'qwen-image', 'material_seed': 42, 'dual_view': False}
    if not isinstance(r, dict) or any(r.get(k) != v for k,v in expected.items()):
        raise ValueError('SUPRA receipt does not match the completed local job')
    private = out / BINDINGS
    if job.get('_supra_owned_bindings') == str(private) and not private.is_symlink() and private.is_dir():
        # Only remove this run's private filtered view, never source or model files.
        shutil.rmtree(private)
