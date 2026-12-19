"""Build a pinned Windows x64 NSIS preview from a public-only app tree and pins.
Usage: python3.12 -B build.py --app <app> --source <public source> --commit <Git SHA> --app-pin <manifest SHA-256> --deps <wheel cache> --runtime <pinned CPython archive> --inputs <NSIS> --icons <approved icons> --output <fresh build folder>
Requires Linux x86_64 dpkg-deb, Python 3.12. Never downloads files or executes Windows binaries. This produces a private QA candidate only; review upstream redistribution rights before sharing.
"""
from pathlib import Path
import argparse, hashlib, json, os, re, shutil, stat, struct, subprocess, sys, zipfile

HERE=Path(__file__).resolve().parent
TARGET='Windows-x64'
VER='4.3.0-preview.7'
SOURCE_VER='4.3.0-preview.6'
CORE_NAMES=frozenset({'annotated-types','pillow','pydantic','pydantic-core','typing-extensions','typing-inspection'})
OUT='XCE-'+VER+'-Windows-x64-Unsigned-Setup.exe'
PINS={
    'nsis_3.11-1_amd64.deb':'e6eb6ffb70f0df09e95dedb2d2cf55ad3c2679f7c2ae357d0c00cc4c83178690',
    'nsis-common_3.11-1_all.deb':'103a3284c1a5356efa0aba90fdfc391c3cde8e7df8726377cef0f98471584047',
    'xce.ico':'103d23751954131fd554d0b2d20024d45801160e1cd65eb4fbf18f48247f0494',
    'xce-setup.ico':'e175ab3923a9c2a14a4b8e234fe33b6baa99f46271b91973fbc9ee11b62566b4',
    'public-tree.json':'110cbfd5d78be1d26c9befa3c06f77444fb59772828066003692915b856b2efc',
    'Windows-x64.json':'c551310343a5bb5599101a77260d53f6e289f440927732d0ed904381c370c821',
}
def require(test, msg):
    if not test: raise ValueError(msg)
def sha(data):return hashlib.sha256(data).hexdigest()
def digest(file):
    with file.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def check_file(file):
    require(file.is_file() and not file.is_symlink() and digest(file)==PINS[file.name], 'pin mismatch: '+str(file))
    return file
def read_json(path):return json.loads(path.read_bytes())
def write_json(path,obj):path.write_text(json.dumps(obj,sort_keys=True,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def inventory(root):
    require(root.is_dir() and not root.is_symlink(),'missing app tree')
    found={}
    seen=set()
    for p in sorted(root.rglob('*')):
        name=p.relative_to(root).as_posix()
        require(not p.is_symlink() and (p.is_dir() or p.stat().st_nlink==1),'linked file: '+name)
        require(len(name)<=138 and all(re.fullmatch(r'[a-zA-Z0-9_.+()~ -]+',s) and not s.endswith((' ','.')) and
                not re.fullmatch(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?',s.lower()) for s in name.split('/')), 'unsupported path: '+name)
        require(not name.casefold() in seen and not any(s.lower() in {'.git','__pycache__','.env'} for s in name.split('/')), 'unexpected path: '+name)
        seen.add(name.casefold())
        if p.is_dir():continue
        require(p.is_file() and not p.suffix.lower() in {'.pyc','.pyo','.key','.pfx','.pem','.mobileprovision','.p12','.whl','.dmp','.bak'},'unexpected file: '+name)
        found[name]=digest(p)
    return found
def verify_base(source,commit,tree_pin):
    require(re.fullmatch('[a-f0-9]{40}',commit),'invalid commit')
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args]).decode().strip()
    # With a verified tree export use the upstream commit + upstream tree pair.
    if tree_pin:
        require(re.fullmatch('[a-f0-9]{40}',tree_pin) and git('rev-parse','HEAD^{tree}')==tree_pin,'wrong git tree')
    else:
        require(git('rev-parse','HEAD')==commit,'wrong git commit')
    public = read_json(check_file(HERE/'public-tree.json'))
    require(bool(public) and all(re.fullmatch(r'[a-f0-9]{40}', v) for v in public.values()), 'malformed source inventory')
    tracked={}
    for row in git('ls-tree','-rz','HEAD').strip('\0').split('\0'):
        meta,name=row.split('\t',1)
        mode,kind,gid=meta.split()
        require(mode in ('100644','100755') and kind=='blob','unexpected source entry')
        if not name.startswith('distribution/public43/'): tracked[name]=gid
    require(tracked==public,'non-packaging public tree changed; review base pin')
    for name,gid in public.items():
        path=source/name; require(not path.is_symlink() and path.is_file(),'missing public source')
        data=path.read_bytes()
        require(hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==gid,'wrong source: '+name)
    return public
def verify_input(app, src, deps, commit, tree_pin, app_pin):
    public=verify_base(src,commit,tree_pin)
    files=inventory(app); files.pop('manifest.json')
    require(digest(app/'manifest.json')==app_pin,'wrong pre-built public app pin')
    manifest=read_json(app/'manifest.json')
    require(manifest['target']==TARGET and manifest['channel']=='preview' and manifest['commit']==commit and manifest['version']==SOURCE_VER and
            manifest['format']==1 and manifest['files']==files,'manifest mismatch or wrong target/pin')
    require(set(manifest['modules'])=={'CORE','STUDIO','SDK'},'unexpected bundled modules')
    for f in ['LICENSE','NOTICE','manage.py','distribution/install43.py','distribution/win_verify.py']:
        require(files[f]==digest(src/(f if f in public else 'distribution/'+f)),'unexpected override '+f)
    generated={
        'BINARY-NOTICES.md','demo/Studio.html','demo/preview3d.html','demo/preview3d.js',
        'distribution/locks/Windows-x64.json','launcher.html','launcher42.py','manage.py',
        'public_factory.py','public_worker.py','reports/FORMULA_REGISTRY.json',
        'reports/catalog/DASHBOARD.html','reports/catalog/TECHNOLOGY_REGISTRY.json',
        'start.py','studio_jobs42.py','tools43.py','vendor_bootstrap.py',
    }
    generated.update('demo/three/'+line.split()[1] for line in (src/'adapters/web40/modules.sha256').read_text().splitlines())
    demos=('real-male','real-female','male','creature')
    generated.update('demo/'+name+'/master.glb' for name in demos)
    generated.update('demo/'+name+'/native.png' for name in demos if 'demo/'+name+'/native.png' in files)
    require({k for k in files if not k.startswith('core/')}==set(public)|generated,'unexpected payload composition')
    overlays={'distribution/launcher.html','distribution/launcher42.py','distribution/locales43.json',
        'distribution/start.py','distribution/tools43.py','distribution/updates43.py','scripts/flow_g02.py','src/xce/cli.py'}
    for f in set(public)-overlays:
        require(files[f]==digest(src/f),'unexpected change: '+f)
    for f in files:
        if f.startswith(('scripts/','recipes/','reports/','tests/','src/','adapters/')):
            require(f in public or f in {'reports/catalog/DASHBOARD.html','reports/FORMULA_REGISTRY.json','reports/catalog/TECHNOLOGY_REGISTRY.json'},'not in public project: '+f)
        if f.startswith(('factory/','ai/','runtime/')):raise ValueError('unexpected runtime '+f)
        if f.lower().endswith(('.pyd','.dll','.exe','.so','.dylib','.node','.cmd','.bat','.vbs','.ps1')):
            require(f.startswith('core/'),'unexpected executable '+f)
    for f,expect in [('distribution/install43.py','PUBLISHER_CERT_SHA256 = ""'),('distribution/updates43.py','PUBLISHER_MODULUS = ""')]:
        require(expect in (app/f).read_text(),'missing updater lock: '+f)
    wheels=read_json(check_file(app/'distribution/locks/Windows-x64.json'))['wheels']
    core={}
    required_distributions=set()
    core_names=set()
    for row in wheels:
        if row['profile']!='CORE':continue
        name=row['file'].split('-', 1)[0].lower().replace('_','-')
        require(name not in core_names, 'duplicate Core wheel')
        core_names.add(name)
        wheel=deps/row['file']
        require(wheel.is_file() and not wheel.is_symlink() and wheel.stat().st_size==row['bytes'] and
                digest(wheel)==row['sha256'] and row['sha256'] in (src/'requirements.lock').read_text(),'wheel lock mismatch')
        required_distributions.add(name)
        with zipfile.ZipFile(wheel) as z:
            for item in z.infolist():
                if item.is_dir():continue
                key='core/'+item.filename
                require(key not in core, 'overlapping core files')
                core[key]=sha(z.read(item))
    require(required_distributions==CORE_NAMES,'incorrect Core wheel scope')
    require(core=={k:v for k,v in files.items() if k.startswith('core/')},'not a clean runtime core')
    require_core_notices(core, required_distributions)
    for line in (src/'adapters/web40/modules.sha256').read_text().splitlines():
        check,rel=line.split()
        require(files['demo/three/'+rel]==check,'Three runtime mismatch')
    for name in ('real-male','real-female','male','creature'):require('demo/'+name+'/master.glb' in files,'missing sample')
    return manifest
def require_core_notices(core, names):
    """Require at least one upstream license/notice shipped with each exact wheel."""
    classifiers={name:False for name in names}
    for relative in core:
        parts=relative.lower().split('/')
        if len(parts)<3 or parts[0]!='core' or not parts[1].endswith('.dist-info'):
            continue
        project=parts[1].split('-',1)[0].replace('_','-')
        if project in classifiers and (parts[2]=='licenses' or 'license' in parts[-1] or 'notice' in parts[-1]):
            classifiers[project]=True
    require(all(classifiers.values()),'missing bundled wheel licenses: '+repr(sorted(k for k,v in classifiers.items() if not v)))


def configure_windows_media(media):
    """Change only the Windows package identity and enforce isolated child Python."""
    def edit(rel, old, new):
        path=media/rel
        text=path.read_text(encoding='utf-8')
        require(text.count(old)==1,'unexpected bootstrap anchor: '+rel)
        path.write_text(text.replace(old,new),encoding='utf-8')

    disabled='Use the installed XCE shortcut, XCE Setup and Windows Installed Apps.'
    for rel in ('manage.py','distribution/manage.py'):
        edit(rel,
             'def change(base, action, pin=None, profiles=None, channel="preview", source=ROOT, *, auto=False):\n'
             '    base = safe(Path(os.path.abspath(base)))',
             'def change(base, action, pin=None, profiles=None, channel="preview", source=ROOT, *, auto=False):\n'
             '    raise RuntimeError('+repr(disabled)+')\n'
             '    base = safe(Path(os.path.abspath(base)))')
        edit(rel,
             '    a, extra = p.parse_known_args()\n',
             '    a, extra = p.parse_known_args()\n'
             '    if a.action != "verify":\n'
             '        p.error('+repr(disabled)+' + " Only the read-only verify command is supported.")\n')
    edit('distribution/manage.py','ROOT = Path(__file__).resolve().parent','ROOT = Path(__file__).resolve().parents[1]')

    for rel in ('launcher42.py','distribution/launcher42.py','tools43.py',
                'distribution/tools43.py','scripts/flow_g02.py','src/xce/cli.py'):
        path=media/rel
        data=path.read_text(encoding='utf-8')
        hardened=re.sub(r'(sys\.executable,\s*"-I",\s*)("-B")',r'\1"-S", \2',data)
        path.write_text(hardened,encoding='utf-8')

    # The platform-neutral public staging may still use the published preview.6
    # identity. Only this final Windows .7 media changes it, not source or Mac.
    for rel in ('launcher.html','distribution/launcher.html','distribution/updates43.py','BINARY-NOTICES.md'):
        path=media/rel
        data=path.read_text(encoding='utf-8')
        require(SOURCE_VER in data or VER in data,'missing expected preview version: '+rel)
        path.write_text(data.replace(SOURCE_VER,VER),encoding='utf-8')


def make_media(app, src, deps, inp, icons, root, commit,tree_pin,app_pin,runtime):
    from runtime_bundle import embed_runtime

    manifest=verify_input(app,src,deps,commit,tree_pin,app_pin)
    media=root/'media'
    shutil.copytree(app,media)
    shutil.copyfile(check_file(icons/'xce.ico'),media/'xce.ico')
    shutil.copyfile(check_file(icons/'xce-setup.ico'),root/'setup.ico')
    configure_windows_media(media)
    receipt=embed_runtime(runtime,media/'runtime')
    require(receipt.get('redistribution_status')=='REVIEW_REQUIRED_BEFORE_DISTRIBUTION','missing runtime redistribution review gate')
    require((media/'runtime/python.exe').is_file() and (media/'runtime/LICENSE.txt').is_file(), 'runtime entry or license missing')
    write_json(media/'WINDOWS-RUNTIME-RECEIPT.json',receipt)

    copyright_path=root/'nsis/usr/share/doc/nsis/copyright'
    require(digest(copyright_path)=='d2b03d11801736ff4fda2a1e215a13c324dca7fd76eb948ae7d835000fe339d3','NSIS legal notice changed')
    shutil.copyfile(copyright_path,media/'NSIS-COPYRIGHT.txt')
    (media/'WINDOWS-NOTICES.txt').write_text(
      "XCE Public "+VER+" for Windows x64 (unsigned test preview; automatic upgrade off).\n"
      "Source: https://github.com/BCM98/XCE-Engine-Public/tree/"+commit+"\n"
      "See LICENSE, NOTICE and THIRD_PARTY_NOTICES.md for original XCE terms.\n"
      "App-private CPython: runtime/LICENSE.txt and accompanying runtime notices; archive metadata in WINDOWS-RUNTIME-RECEIPT.json.\n"
      "Six pinned Core Python distributions retain their upstream wheel license notices in core/*.dist-info/. The original pins and URLs are in distribution/locks/Windows-x64.json.\n"
      "Three.js r187 (MIT): demo/three/LICENSE.\n"
      "NSIS 3.11-1 installer and uninstaller, including System and LZMA: NSIS-COPYRIGHT.txt; corresponding source: https://sources.debian.org/src/nsis/3.11-1/ .\n"
      "No bundled AI models, Godot, Blender, OpenCV or any optional Factory wheels. Additional packages only after the existing Factory review. Projects and separately installed optional components are retained on uninstall.\n",
      encoding='utf-8')
    manifest['version']=VER
    manifest['files']=inventory(media)
    manifest['files'].pop('manifest.json')
    write_json(media/'manifest.json',manifest)
    return media


def prerequisites(media, root):
    wording={
        'vi': 'Cài XCE cho tài khoản hiện tại. Python riêng và sáu thư viện Core đã có trong bộ cài; không cần tải thêm, đổi PATH hay quyền quản trị. Thành phần Factory tùy chọn cần đồng ý riêng trong XCE. Hủy để không cài.',
        'en': 'Install XCE for the current account. This setup already contains private Python and six Core libraries; no network, PATH changes or administrator rights are needed. Optional Factory components have their own review in XCE. Cancel to stop without installing.',
        'zh-Hans': '仅为当前帐户安装 XCE。此安装程序包含专用 Python 和六个核心库；不需要联网、修改 PATH 或管理员权限。可选 Factory 组件需要在 XCE 中另行确认。取消时不会安装。',
    }
    for lang, paragraph in wording.items():
        text=paragraph+"\n\nXCE \u00b7 "+VER+"\nLICENSE, NOTICE, WINDOWS-NOTICES.txt\n"
        (root/('prerequisites-'+lang+'.txt')).write_bytes(text.encode('utf-16'))


def include(media):
    root=media.parent
    paths=inventory(media)
    dirs={Path('.')}; size=0
    for path in paths:
        size+=(media/path).stat().st_size
        dirs.update(Path(path).parents)
    pin=digest(media/'manifest.json')
    commit=read_json(media/'manifest.json')['commit']
    require(re.fullmatch('[a-f0-9]{40}',commit),'invalid version')
    lines=['!define COMMIT "'+commit+'"','!define PIN "'+pin+'"','!define SIZE_KB '+str((size+1023)//1024),'!macro CompleteMedia']
    ordered=sorted(dirs,key=lambda x:(len(x.parts),x.as_posix()))
    def win(p):return ('\\'+p.as_posix().replace('/','\\')) if p.parts else ''
    for directory in ordered:
        lines.append('  SetOutPath "$PLUGINSDIR\\media'+win(directory)+'"')
        lines.extend('  File "media/'+p+'"' for p in paths if Path(p).parent==directory)
    lines.extend(['!macroend','!macro RemoveMedia'])
    lines.extend('  !insertmacro NoJunction "$INSTDIR\\app'+win(d)+'"' for d in ordered)
    lines.append('  ClearErrors')
    for path in paths:
        exact='"$INSTDIR\\app'+win(Path(path))+'"'
        lines.extend(('  IfFileExists '+exact+' 0 +2','  Delete '+exact))
    lines.extend(['  IfErrors 0 removed','  SetErrorLevel 58','  Abort','  removed:'])
    lines.extend('  RMDir "$INSTDIR\\app'+win(d)+'"' for d in reversed(ordered))
    lines.append('!macroend')
    (root/'media.nsh').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return paths
def unpack_nsis(root,inp):
    inputs=root/'nsis'
    for n in PINS:
        if n.endswith('.deb'): subprocess.run(['dpkg-deb','-x',str(check_file(inp/n)),str(inputs)],check=True)
def verify_media_ready(media):
    """Before an installer receipt, rebind exact media, Core notices and runtime."""
    info=read_json(media/'manifest.json')
    digest_map=inventory(media)
    digest_map.pop('manifest.json')
    require(info.get('version')==VER and info.get('target')==TARGET and info.get('channel')=='preview' and
            info.get('optional')==["FACTORY"] and set(info.get('modules',()))=={'CORE','STUDIO','SDK'} and
            digest_map==info.get('files'),'incorrect private Windows package inventory')
    require_core_notices(digest_map,CORE_NAMES)
    required={'runtime/python.exe','runtime/python312.dll','runtime/python312._pth','runtime/LICENSE.txt',
              'start.py','WINDOWS-RUNTIME-RECEIPT.json','WINDOWS-NOTICES.txt','NSIS-COPYRIGHT.txt'}
    require(required <= digest_map.keys() and not any(k.startswith(('factory/','ai/')) for k in digest_map),
            'incomplete private runtime or unexpected optional modules')
    receipt=read_json(media/'WINDOWS-RUNTIME-RECEIPT.json')
    require(receipt.get('cpython')=='3.12.16' and receipt.get('target')==TARGET and
            receipt.get('python_relpath')=='runtime/python.exe' and
            receipt.get('redistribution_status')=='REVIEW_REQUIRED_BEFORE_DISTRIBUTION',
            'private CPython receipt mismatch')
    return info,receipt


def compile_nsis(root):
    inputs=root/'nsis'
    for name in ('prepare.py','xce.nsi'):shutil.copyfile(HERE/name,root/name)
    prerequisites(root/'media',root)
    paths=include(root/'media')
    env={'PATH':'/usr/bin:/bin','LC_ALL':'C.UTF-8','TZ':'UTC','SOURCE_DATE_EPOCH':'1704067200','NSISDIR':str(inputs/'usr/share/nsis')}
    proc=subprocess.run([str(inputs/'usr/bin/makensis'),'-NOCONFIG','-INPUTCHARSET','UTF8','-WX','-V3','xce.nsi'],cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (root/'makensis.log').write_bytes(proc.stdout)
    if proc.returncode:
        print(proc.stdout.decode(errors='replace')[-2800:]);proc.check_returncode()
    setup=root/OUT
    raw=setup.read_bytes()
    off=struct.unpack_from('<I',raw,0x3c)[0]
    require(raw[:2]==b'MZ' and raw[off:off+4]==b'PE\0\0' and b'NullsoftInst' in raw,'bad installer')
    require(struct.unpack_from('<II',raw,off+24+96+8*4)==(0,0),'unexpected signature')
    require(b'<requestedExecutionLevel level="asInvoker"' in raw or b'level="asInvoker"' in raw,'unexpected privilege')
    return setup,raw,paths

def build(root):
    manifest,runtime=verify_media_ready(root/'media')
    setup,raw,paths=compile_nsis(root)
    evidence={'file':OUT,'size':setup.stat().st_size,'sha256':sha(raw),'commit':manifest['commit'],'manifest':paths['manifest.json'],'files':len(paths)-1,
              'payload_bytes':sum((root/'media'/p).stat().st_size for p in paths),'pins':PINS,'nsis':digest(root/'xce.nsi'),'helper':digest(root/'prepare.py'),'builder':digest(HERE/'build.py'),'native':'NOT_RUN','signature':'UNSIGNED','scope':'PRIVATE_QA_ONLY','redistribution':'REVIEW_REQUIRED','bundled_cpython':True,'bundled_core_distributions':6,'bundled_wheel_archives':False,'runtime':runtime}
    write_json(root/'result.json',evidence)
    print(json.dumps(evidence))
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('app','source','deps','runtime','inputs','icons','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit',required=True)
    parser.add_argument('--app-pin',required=True)
    parser.add_argument('--tree-pin')
    parser.add_argument('--acknowledge-runtime-review',action='store_true',
                        help='required: build privately for QA; upstream redistribution review is still pending')
    args=parser.parse_args()
    if not args.acknowledge_runtime_review:
        parser.error('pass --acknowledge-runtime-review for a private QA candidate only')
    a={k:v.resolve() for k,v in vars(args).items() if isinstance(v,Path)}
    require(sys.version_info[:2]==(3,12),'Python 3.12 required')
    root=a['output']
    require(not any(root.is_relative_to(v) for k,v in a.items() if k!='output'),'use separate scratch output')
    root.mkdir()
    unpack_nsis(root,a['inputs'])
    make_media(a['app'],a['source'],a['deps'],a['inputs'],a['icons'],root,args.commit,args.tree_pin,args.app_pin,a['runtime'])
    build(root)
if __name__=='__main__':main()
