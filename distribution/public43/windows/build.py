"""Build a pinned Windows x64 NSIS preview from a public-only app tree and pins.
Usage: python3.12 -B build.py --app <app> --source <public source> --commit <Git SHA> --app-pin <manifest SHA-256> --deps <wheel cache> --inputs <NSIS> --icons <approved icons> --output <fresh build folder>
Requires Linux x86_64 dpkg-deb, Python 3.12. Never downloads files or executes Windows binaries.
"""
from pathlib import Path
import argparse, hashlib, json, os, re, shutil, stat, struct, subprocess, sys, zipfile

HERE=Path(__file__).resolve().parent
TARGET='Windows-x64'
SOURCE_VER='4.3.0-preview.4'
VER='4.3.0-preview.5'
OUT='XCE-'+VER+'-Windows-x64-Unsigned-Setup.exe'
PINS={
    'nsis_3.11-1_amd64.deb':'e6eb6ffb70f0df09e95dedb2d2cf55ad3c2679f7c2ae357d0c00cc4c83178690',
    'nsis-common_3.11-1_all.deb':'103a3284c1a5356efa0aba90fdfc391c3cde8e7df8726377cef0f98471584047',
    'xce.ico':'103d23751954131fd554d0b2d20024d45801160e1cd65eb4fbf18f48247f0494',
    'xce-setup.ico':'e175ab3923a9c2a14a4b8e234fe33b6baa99f46271b91973fbc9ee11b62566b4',
    'public-tree.json':'8d6421eca0d0a751c601f81bf1bbb44ec30315110d9849e7e7e6454960585d27',
    'Windows-x64.json':'c551310343a5bb5599101a77260d53f6e289f440927732d0ed904381c370c821',
    'windows-external-notices.txt':'eb638bd6dc5bb3b7cd28cfbfee5cf7abe148be89ed1dc3c0e414f95b9195891a',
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
    require(len(public)==137, 'public tree size')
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
    generated.update('demo/'+n+'/'+f for n in ('real-male','real-female','male','creature') for f in ('master.glb','native.png'))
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
    for row in wheels:
        if row['profile']!='CORE':continue
        wheel=deps/row['file']
        require(digest(wheel)==row['sha256'] and row['sha256'] in (src/'requirements.lock').read_text(),'wheel lock mismatch')
        with zipfile.ZipFile(wheel) as z:
            for item in z.infolist():
                if item.is_dir():continue
                key='core/'+item.filename
                require(key not in core, 'overlapping core files')
                core[key]=sha(z.read(item))
    require(core=={k:v for k,v in files.items() if k.startswith('core/')},'not a clean runtime core')
    for line in (src/'adapters/web40/modules.sha256').read_text().splitlines():
        check,rel=line.split()
        require(files['demo/three/'+rel]==check,'Three runtime mismatch')
    for name in ('real-male','real-female','male','creature'):require('demo/'+name+'/master.glb' in files,'missing sample')
    return manifest
def set_windows_runtime(media, reviewed):
    """Keep only public app/docs; verified wheel bytes are not redistributed."""
    core={k.removeprefix('core/'):v for k,v in reviewed['files'].items() if k.startswith('core/')}
    require(bool(core),'missing core wheel inventory')
    write_json(media/'core-local43.json',{
        'factory_files':len(core),
        'factory_pin':sha(json.dumps(core,sort_keys=True,separators=(',',':')).encode()),
    })
    shutil.rmtree(media/'core')
    shutil.copyfile(HERE/'core_local43.py',media/'core_local43.py')

    def edit(rel, old, new):
        path=media/rel
        data=path.read_text(encoding='utf-8')
        require(data.count(old)==1,'unexpected bootstrap anchor: '+rel)
        path.write_text(data.replace(old,new),encoding='utf-8')

    # Windows-only changes to the verified staging tree. Mac inputs stay untouched.
    for rel in ('start.py','distribution/start.py'):
        edit(rel,'sys.path[:0] = paths',
             'sys.path[:0] = paths\nfrom core_local43 import ready as core_ready\n'
             'paths.append(str(core_ready(root)))\nsys.path.insert(0, paths[-1])')
    edit('public_worker.py','from public_factory import Factory',
         'from core_local43 import ready as core_ready\n'
         'sys.path.insert(0, str(core_ready(root)))\nfrom public_factory import Factory')

    for rel in ('tools43.py','distribution/tools43.py'):
        edit(
            rel,
            '"sys.path.append(sys.argv[2]);"\n'
            '                  "sys.path[:0]=[sys.argv[1]+\'/\'+x for x in (\'src\',\'scripts\',\'core\',\'factory\')];"',
            '"from pathlib import Path;"\n'
            '                  "root=Path(sys.argv[1]).resolve(strict=True);"\n'
            '                  "sys.path[:0]=[str(root),str(root/\'src\'),str(root/\'scripts\')];"\n'
            '                  "from core_local43 import ready as core_ready;"\n'
            '                  "sys.path.insert(0,str(core_ready(root)));"\n'
            '                  "sys.path.append(sys.argv[2]);"',
        )

    disabled='This Windows preview uses the installed XCE shortcut, XCE Setup, and Windows Installed Apps.'
    for rel in ('manage.py','distribution/manage.py'):
        edit(rel,
             '    return str(path / "runtime/python.exe") if os.name == "nt" else sys.executable',
             '    raise RuntimeError('+repr(disabled)+')')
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
    for rel in ('vendor_bootstrap.py','distribution/vendor_bootstrap.py'):
        edit(rel,'"python":"BUNDLED_SETUP"','"python":"EXTERNAL_PYTHON_ORG_SETUP"')

    # Preserve isolated startup when the tool spawns externally installed CPython.
    for rel in ('launcher42.py','distribution/launcher42.py','tools43.py',
                'distribution/tools43.py','scripts/flow_g02.py','src/xce/cli.py'):
        path=media/rel
        data=path.read_text(encoding='utf-8')
        hardened=re.sub(r'(sys\.executable,\s*"-I",\s*)("-B")',r'\1"-S", \2',data)
        path.write_text(hardened,encoding='utf-8')

    for rel in ('launcher.html','distribution/launcher.html','distribution/updates43.py','BINARY-NOTICES.md'):
        path=media/rel
        data=path.read_text(encoding='utf-8')
        require(SOURCE_VER in data,'missing previous preview version: '+rel)
        path.write_text(data.replace(SOURCE_VER,VER),encoding='utf-8')
    edit('BINARY-NOTICES.md',
         'Six Python core dependencies retain their complete licenses in core/*.dist-info/licenses. CPython includes its own license in the companion runtime.',
         'Windows setup does not redistribute CPython, Visual C++ runtime files or Python wheels. The separately installed official CPython retains its upstream terms. After consent, files are fetched directly from the exact PyPI upstream URLs in distribution/locks/Windows-x64.json; they retain their upstream terms and published license files.')
    copied=inventory(media)
    require(not any(k.startswith(('runtime/','core/')) or k.lower().endswith(
        ('.exe','.dll','.pyd','.so','.dylib','.whl','.msi','.cat','.cab'))
        for k in copied),'native dependency in Windows payload')
    reviewed['version']=VER


def make_media(app, src, deps, inp, icons, root, commit,tree_pin,app_pin):
    manifest=verify_input(app,src,deps,commit,tree_pin,app_pin)
    media=root/'media'
    shutil.copytree(app,media)
    shutil.copyfile(check_file(icons/'xce.ico'),media/'xce.ico')
    shutil.copyfile(check_file(icons/'xce-setup.ico'),root/'setup.ico')
    set_windows_runtime(media,manifest)
    notice=check_file(inp/'windows-external-notices.txt').read_bytes()
    draft=b'XCE Windows x64 - External dependency license reference (review draft)\n'
    require(notice.startswith(draft),'unexpected external notice format')
    (media/'CORE-EXTERNAL-NOTICES.txt').write_bytes(
        b'XCE Windows x64 - External dependency license reference\n'+notice[len(draft):])
    copyright_path=root/'nsis/usr/share/doc/nsis/copyright'
    require(digest(copyright_path)=='d2b03d11801736ff4fda2a1e215a13c324dca7fd76eb948ae7d835000fe339d3','NSIS legal notice changed')
    shutil.copyfile(copyright_path,media/'NSIS-COPYRIGHT.txt')
    (media/'WINDOWS-NOTICES.txt').write_text(
      "XCE Public "+VER+" for Windows x64 (unsigned test preview; automatic upgrade off).\n"
      "Derived from https://github.com/BCM98/XCE-Engine-Public/tree/"+commit+"\n"
      "This build adds the public launcher integration, an offline Studio preview, a per-user installer, and a user-authorized optional Factory setup.\n"
      "See LICENSE, NOTICE and THIRD_PARTY_NOTICES.md for XCE source terms. This Windows package, unlike the source-only checkout, also includes:\n"
      "Requires separately installed official Python.org CPython 3.12 x64. The Windows installer does not contain CPython, Visual C++ runtime DLLs or Python wheels.\n"
      "Three.js r187 (MIT): demo/three/LICENSE. Six Core Python packages are downloaded from their exact upstream PyPI URLs only after consent. Their notices are retained in the separate local core cache.\n"
      "Pinned dependencies/provenance: distribution/locks/Windows-x64.json and CORE-EXTERNAL-NOTICES.txt. License evidence for CPython is included with its separately distributed, official installer.\n"
      "NSIS 3.11-1 installer and uninstaller, including System and LZMA: NSIS-COPYRIGHT.txt; corresponding source: https://sources.debian.org/src/nsis/3.11-1/ .\n"
      "No bundled AI models, Godot, Blender, OpenCV, or optional Factory Python packages. Workspace, projects and optional per-user tools are separate and retained on uninstall.\n",
      encoding='utf-8')
    manifest['files']=inventory(media)
    manifest['files'].pop('manifest.json')
    write_json(media/'manifest.json',manifest)
    return media
def prerequisites(media, root):
    lock=read_json(media/'distribution/locks/Windows-x64.json')
    rows=[r for r in lock['wheels'] if r['profile']=='CORE']
    total=sum(r['bytes'] for r in rows)
    wording={
        'vi': (
            "Đồng ý tải 6 gói Python cần thiết cho XCE từ PyPI chính thức nếu chưa có bản đã xác minh. "
            "XCE kiểm từng tệp bằng dung lượng và SHA-256, giải nén riêng cho tài khoản hiện tại "
            "và không đổi PATH, không cần quyền quản trị. Không có gói tùy chọn nào được tải ở bước này. "
            "Hủy để không thực hiện tải hoặc cài XCE."),
        'en': (
            "Allow XCE to fetch six required packages from official PyPI if a verified local copy is missing. "
            "XCE checks size and SHA-256, extracts for this user only, and does not modify PATH or use admin rights. "
            "No optional package is downloaded on this page. Cancel to stop without downloading or installing XCE."),
        'zh-Hans': (
            "若本地没有已验证的副本，请允许 XCE 从官方 PyPI 下载所需的六个 Python 软件包。"
            "XCE 验证文件大小和 SHA-256，仅为当前用户解压，不修改 PATH 或请求管理员权限。"
            "此步骤不会下载可选软件包。取消后不会下载或安装 XCE。"),
    }
    lines=[f"{r['file']} ({r['bytes']} B)\n{r['url']}\nSHA-256: {r['sha256']}" for r in rows]
    for lang, paragraph in wording.items():
        text=paragraph+f"\n\nPyPI · {total} B\n\n"+"\n\n".join(lines)+"\n"
        # UTF-16 LE BOM is the native Unicode NSIS license-page input.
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
    lines.extend('  Delete "$INSTDIR\\app'+win(Path(p))+'"' for p in paths)
    lines.extend(['  IfErrors 0 removed','  SetErrorLevel 58','  Abort','  removed:'])
    lines.extend('  RMDir "$INSTDIR\\app'+win(d)+'"' for d in reversed(ordered))
    lines.append('!macroend')
    (root/'media.nsh').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return paths
def unpack_nsis(root,inp):
    inputs=root/'nsis'
    for n in PINS:
        if n.endswith('.deb'): subprocess.run(['dpkg-deb','-x',str(check_file(inp/n)),str(inputs)],check=True)
def build(root):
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
    evidence={'file':OUT,'size':setup.stat().st_size,'sha256':sha(raw),'commit':read_json(root/'media/manifest.json')['commit'],'manifest':paths['manifest.json'],'files':len(paths)-1,
              'payload_bytes':sum((root/'media'/p).stat().st_size for p in paths),'pins':PINS,'nsis':digest(root/'xce.nsi'),'helper':digest(root/'prepare.py'),'builder':digest(HERE/'build.py'),'native':'NOT_RUN','signature':'UNSIGNED','bundled_cpython':False,'bundled_wheels':False}
    write_json(root/'result.json',evidence)
    print(json.dumps(evidence))
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('app','source','deps','inputs','icons','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--commit',required=True)
    parser.add_argument('--app-pin',required=True)
    parser.add_argument('--tree-pin')
    args=parser.parse_args()
    a={k:v.resolve() for k,v in vars(args).items() if isinstance(v,Path)}
    require(sys.version_info[:2]==(3,12),'Python 3.12 required')
    root=a['output']
    require(not any(root.is_relative_to(v) for k,v in a.items() if k!='output'),'use separate scratch output')
    root.mkdir()
    unpack_nsis(root,a['inputs'])
    make_media(a['app'],a['source'],a['deps'],a['inputs'],a['icons'],root,args.commit,args.tree_pin,args.app_pin)
    build(root)
if __name__=='__main__':main()
