"""XCE optional loopback Humanoit preview. Never installs software, obtains
private assets, builds over an existing checkout, starts Companion, or uploads
projects. Run in your trusted isolated local environment; an HTTP listener
on loopback is NOT an OS network sandbox.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, socket, stat, subprocess, sys, tempfile
from pathlib import Path

COMMIT='7c9c8984a696cb7cc65d9bc0a5bf421b79cc6da4'
TREE='5efe0ca6af0eae3d1160115bcd3c775339ae49f3009538681ad93ef411d4a991'
PUBLIC_PATHS='35c480e63361a389f2564fb9f6a95d05a3bae15d0083648422db3d46e5804b19'
PORTS=(5848,5850,5872)
RUNTIME={'sha256.json','model.json','calibration.bin',*(n+'.student' for n in ['body','face','skinning','pose','detail'])}
MATERIAL_NAMES=('Foundation','ThinLiner','SoftSmokey','FullThinLiner','CatEye','PandaSmudge','DramaticSmudge','DoubleMod','ClassicBar',
                'Angled','Apple','LowSweep','HighCurve','Natural','Hollywood','Cupid')
MATERIALS={'manifest.json','foot.gz','lining.bin',*('makeup-'+n+'.gz' for n in MATERIAL_NAMES)}
PUBLIC_TEST_SCOPE=('tests/platform/body-depth.test.mjs','tests/platform/hand-profile.test.mjs','tests/platform/fit-compare.test.mjs',
                   'tests/platform/fit-sections.test.mjs','tests/rig/optimize.test.mjs','tests/rig/game.test.mjs')

def _linked(p):
    return p.is_symlink() or (hasattr(p,'is_junction') and p.is_junction()) or bool(getattr(p.lstat(),'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400)) if p.exists() or p.is_symlink() else False

def _path(x,label):
    if not isinstance(x,(str,Path)) or not str(x) or '://' in str(x) or str(x).startswith(('//','\\\\')):raise ValueError('Provide a local '+label)
    p=Path(x).expanduser().absolute()
    if '..' in p.parts or any(_linked(q) for q in (*reversed(p.parents),p)):raise ValueError('Use a location without links: '+label)
    return p

def _digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def _tree(root,ignore=(),static=False,expected_paths=None):
    if not root.is_dir():raise ValueError('Required directory is absent')
    rows=[];nbytes=0
    for base,dirs,files in os.walk(root):
        p=Path(base)
        if p==root:dirs[:]=[d for d in dirs if d not in ignore]
        for name in [*dirs,*files]:
            if _linked(p/name):raise ValueError('Linked content not supported in verified tree')
        for name in files:
            q=p/name;r=q.relative_to(root).as_posix()
            if not q.is_file() or static and q.stat().st_nlink!=1:raise ValueError('Invalid non-regular or shared generated file')
            if static and (any(x.startswith('.') for x in q.relative_to(root).parts) or q.suffix.lower() in ('.env','.pem','.key','.pfx','.humanoit','.dna','.blend','.sqlite','.db','.map')):
                raise ValueError('Generated site contains hidden, private, or non-runtime files')
            n=q.stat().st_size;nbytes+=n
            if len(rows)>=8192 or n>(192 if static else 32)*1024**2 or nbytes>(512 if static else 64)*1024**2:
                raise ValueError('Content exceeds verification budget')
            rows.append((r,q))
    rows.sort()
    if expected_paths is not None and hashlib.sha256('\n'.join(n for n,q in rows).encode()).hexdigest()!=expected_paths:
        # Unknown names (including .env or a local project) must never be opened.
        raise ValueError('Use a clean Humanoit source extraction without added files; pass --home instead of .env.local')
    h=hashlib.sha256()
    for r,q in rows:h.update(r.encode()+b'\0'+bytes.fromhex(_digest(q)))
    return h.hexdigest(),len(rows)

def _source(root):
    if not root.is_dir():raise ValueError('Provide extracted official source (not a ZIP file)')
    h,n=_tree(root,ignore={'.git','node_modules','output'},expected_paths=PUBLIC_PATHS)
    if h!=TREE:raise ValueError('Expected an unmodified Humanoit 1.2.0 source tree; pass --home instead of .env.local')
    return n

def _env(node):
    env={k:os.environ[k] for k in ('LANG','LC_ALL','SYSTEMROOT','SystemRoot','WINDIR') if k in os.environ}
    env['PATH']=str(node.parent);return env

def _node(node):
    raw=node if node is not None else shutil.which('node')
    if not raw:raise ValueError('Node.js is not installed on PATH')
    # Common system package managers symlink the executable. Resolve only that
    # explicitly chosen tool; no scripts are found relative to a checkout.
    n=Path(raw).expanduser().resolve(strict=True)
    if not n.is_file() or n.name.lower() not in ('node','node.exe'):raise ValueError('Choose installed Node executable')
    proc=subprocess.run([str(n),'--version'],capture_output=True,text=True,timeout=8,env=_env(n),shell=False)
    m=re.fullmatch(r'v(\d+)\.(\d+)\.(\d+)\s*',proc.stdout)
    if proc.returncode or not m or tuple(map(int,m.groups()))<(22,12,0):raise ValueError('Node.js 22.12.0 or newer is required')
    return n,proc.stdout.strip()

def _deps(repo):
    root=_path(repo/'node_modules','prepared dependencies')
    lock=json.loads((repo/'package-lock.json').read_bytes())['packages']
    manifest=root/'.package-lock.json'
    if not manifest.is_file() or _linked(manifest) or manifest.stat().st_size>8*1024**2:raise ValueError('No prepared npm CI tree / node_modules/.package-lock.json')
    actual=json.loads(manifest.read_bytes()).get('packages',{})
    direct={**lock['']['dependencies'],**lock['']['devDependencies']}
    if not actual:raise ValueError('No npm dependencies installed')
    for key,row in actual.items():
        if key not in lock or row.get('version')!=lock[key].get('version') or row.get('integrity')!=lock[key].get('integrity'):
            raise ValueError('Installed npm lock does not match the official lock')
    for name in direct:
        k='node_modules/'+name
        if k not in actual:raise ValueError('Incomplete prepared npm CI tree: '+name)
        p=_path(repo/k/'package.json','installed dependency')
        if not p.is_file() or p.stat().st_size>2**20 or json.loads(p.read_bytes()).get('version')!=lock[k]['version']:
            raise ValueError('Installed dependency does not match official version: '+name)
    return len(actual)

def _home(home,repo):
    p=_path(home,'authorized private preview home')
    if not p.is_dir() or p.is_relative_to(repo) or repo.is_relative_to(p):raise ValueError('Select a private asset directory outside the source checkout')
    for segment,expected in [('CharacterRuntime',RUNTIME),('Materials',MATERIALS),('Library',None)]:
        d=_path(p/'PrivateAssets'/segment,'PrivateAssets/'+segment)
        if not d.is_dir():raise ValueError('Missing required PrivateAssets/'+segment)
        if expected is not None:
            if set(f.name for f in d.iterdir())!=expected:raise ValueError('Prepared '+segment+' inventory is incomplete or different')
            for k in expected:
                f=_path(d/k,'prepared asset')
                if not f.is_file() or f.stat().st_nlink!=1 or not 0<f.stat().st_size<=64000000:raise ValueError('Invalid prepared asset metadata: '+segment)
    return p

def _bundle(repo):
    d=_path(repo/'output/web','prepared static build')
    for name in ('index.html','editor.html','pack-worker.js'):
        f=_path(d/name,'prepared static file')
        if not f.is_file() or not f.stat().st_size:raise ValueError('Missing prebuilt output/web/'+name+'; XCE never rebuilds over existing files')
    if not (d/'assets').is_dir():raise ValueError('Missing generated assets directory')
    # Check public web inventory against the pinned public originals. Never
    # include raw user projects in the site. Bundled generated JS is trusted
    # by the human reviewing the plan, not reproducibly rebuilt here.
    declared=set((repo/'services/web-assets.txt').read_text(encoding='utf-8').splitlines())
    for name in declared:
        q=_path(d/name,'public web asset')
        if not q.is_file() or _digest(q)!=_digest(repo/'public'/name):raise ValueError('Missing/mismatched public build assets')
    for q in d.rglob('*'):
        if not q.is_file():continue
        r=q.relative_to(d).as_posix()
        if r in declared or r in ('index.html','editor.html','pack-worker.js','companion/manifest.json'):continue
        if re.fullmatch(r'companion/humanoit-companion-cli-[0-9a-f]{16}\.zip',r):continue
        if re.fullmatch(r'assets/[\w@.+-]+\.(?:js|css|woff2?|wasm|png|jpe?g|svg|webp)',r):continue
        raise ValueError('Unexpected file in generated web directory; use an isolated clean build')
    return _tree(d,static=True)

def doctor(repo,node=None,home=None,*,port=5848):
    if type(port)is not int or port not in PORTS:raise ValueError('Port must be 5848, 5850 or 5872')
    blocks=[];root=_path(repo,'source directory')
    report={'schema':'xce.humanoit.runtime-doctor/1','source_commit':COMMIT,'source_verified':False,
            'ready':False,'editor_url':f'http://127.0.0.1:{port}/editor','blockers':blocks,
            'source_scope':'All official files except .git, dependencies and generated output. A clean extraction without .env files is required.',
            'install':'Manual trusted preparation only: Node >=22.12; upstream npm ci then npm run build:web in dedicated checkout (build may stage local Companion release files).',
            'privacy':'Only for a trusted reviewed runtime and separately licensed local assets. Do not put personal files in output/web, grant network access, publish private assets, or use a hosted editor.',
            'mode':'Foreground loopback only; no install/build, external service, or Companion launch. Ctrl+C stops the editor.',
            'caveats':['Library presence and private file metadata only; upstream checks contents at launch.',
                       'npm lock and direct package versions checked, not bytewise installed JS authenticity; supply a trusted prepared runtime.',
                       'The browser and editor must run in an isolated, local-only environment; loopback alone does not forbid outbound network traffic.']}
    try:report['source_files']=_source(root);report['source_verified']=True
    except (ValueError,OSError) as e:blocks.append(str(e))
    try:n,v=_node(node);report['node_version']=v;report['selected_node']=str(n)
    except (ValueError,OSError,subprocess.SubprocessError) as e:blocks.append(str(e))
    if report['source_verified']:
        try:report['installed_packages']=_deps(root)
        except (ValueError,OSError,KeyError) as e:blocks.append(str(e))
        try:h,nf=_bundle(root);report.update(build_sha256=h,build_files=nf)
        except (ValueError,OSError) as e:blocks.append(str(e))
    try:private=_home(home,root);report['private_inventory']='metadata-only; no content uploaded or copied'
    except (ValueError,OSError) as e:blocks.append(str(e))
    if not blocks:
        spec={'commit':COMMIT,'source':str(root),'node':report['selected_node'],'version':report['node_version'],
              'private_home':str(private),'build':report['build_sha256'],'loopback':report['editor_url']}
        report['plan_sha256']=hashlib.sha256(json.dumps(spec,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        report['ready']=True
    return report

def launch(repo,node,home,*,accept_plan,confirm_isolated,port=5848):
    if confirm_isolated is not True:raise ValueError('Confirm rights to the local assets and an isolated local-only runtime/browser before launch')
    r=doctor(repo,node,home,port=port)
    if not r['ready']:raise ValueError('Private preview blocked: '+'; '.join(r['blockers']))
    if accept_plan!=r['plan_sha256']:raise ValueError('Review and accept the exact fresh doctor plan')
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        try:sock.bind(('127.0.0.1',port))
        except OSError as err:raise ValueError('Loopback port is already occupied; choose another allowed port') from err
    root=_path(repo,'source');n=Path(r['selected_node']);private=_home(home,root)
    argv=[str(n),str(root/'scripts/start-editor.mjs'),'--preview','--port',str(port)]
    with tempfile.TemporaryDirectory(prefix='xce-humanoit-') as tmp:
        env=_env(n);env.update(HOME=tmp,USERPROFILE=tmp,TMPDIR=tmp,TEMP=tmp,TMP=tmp,
                                HUMANOIT_HOME=str(private),HUMANOIT_EDITOR_ORIGIN='',NODE_NO_WARNINGS='1')
        # Foreground only. No detached service, hosted origin, or automatic browser.
        proc=subprocess.Popen(argv,cwd=root,env=env,stdin=subprocess.DEVNULL,shell=False)
        try:code=proc.wait()
        except (KeyboardInterrupt,SystemExit):
            proc.terminate()
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            raise
    if code:raise RuntimeError(f'Upstream local editor exited with status {code}; no 3D output is claimed')
    return {'status':'closed','editor_url':r['editor_url'],'generated_character':False}

def main(args=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    for op in ('doctor','launch'):
        s=sub.add_parser(op);s.add_argument('--repo',required=True);s.add_argument('--node');s.add_argument('--home',required=op=='launch')
        s.add_argument('--port',type=int,choices=PORTS,default=5848)
        if op=='launch':s.add_argument('--accept-plan',required=True);s.add_argument('--confirm-isolated',action='store_true')
    q=vars(p.parse_args(args));op=q.pop('action')
    try:print(json.dumps((doctor if op=='doctor' else launch)(**q),ensure_ascii=False,indent=2));return 0
    except (ValueError,OSError,RuntimeError) as e:print(json.dumps({'status':'blocked','message':str(e)},ensure_ascii=False),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
