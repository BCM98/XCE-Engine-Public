"""Prepare a public-only media tree. No downloads and no private credentials.
Run after distribution/build43_public.py, with pinned wheel files and approved icon."""
from __future__ import annotations
import sys, shutil, base64, json, argparse, hashlib, re
from pathlib import Path
from factory import unpack,digest
HERE=Path(__file__).resolve().parent
VERSION="4.3.0-preview.3"
def edit(f, a, b):
    data=f.read_text(encoding="utf-8")
    if data.count(a)!=1: raise ValueError((f,a))
    f.write_text(data.replace(a,b),encoding="utf-8")
def patch(app,lock,logo):
    config=app/"distribution"
    for n in ("factory","worker"):
        shutil.copy2(HERE/(n+".py"),app/("public_"+n+".py"))
    edit(app/"start.py",'sys.path[:0] = paths','''sys.path[:0] = paths
from public_factory import Factory
ext = Factory(root,info["target"])
if ext.valid:
    info["modules"] = [*info["modules"],"FACTORY"]
    paths.append(str(ext.folder))
    sys.path.append(str(ext.folder))
else:
    info["modules"] = [name for name in info["modules"] if name != "FACTORY"]
''')
    edit(app/"src/xce/cli.py",'[sys.executable, script, *unknown, *args.options]', '[sys.executable,"-I","-B",ROOT/"public_worker.py",script,*unknown,*args.options]')
    edit(app/"scripts/flow_g02.py",'[sys.executable, ROOT / "scripts" / script, *args]', '[sys.executable,"-I","-B",ROOT/"public_worker.py", ROOT/"scripts"/script, *args]')
    edit(app/"launcher42.py",'self.tools = Tools(root, home, self.cli)','''self.tools = Tools(root, home, self.cli)
        from public_factory import Factory
        self.external = Factory(root,info["target"])''')
    edit(app/"launcher42.py",'if key == "tools-status":','''if key == "factory-plan":
            return self.external.plan()
        if key == "factory-install":
            if self.proc is not None and self.proc.poll() is None:
                raise RuntimeError("Wait for active job")
            return self.external.install(payload)
        if key in ("factory","studio-build") and "FACTORY" not in self.info["modules"]:
            raise ValueError("Factory not active")
        if key == "tools-status":''')
    edit(app/"launcher42.py",'{"studio-build", "factory", "locale-set",','{"studio-build", "factory-install", "factory", "locale-set",')
    edit(app/"launcher42.py",'Path.home() / "XCE-Preview-Workspace"','Path.home() / "XCE-Public-Workspace"')
    edit(app/"tools43.py",'if os.name!="nt":','''if sys.platform=="darwin" and tool=="godot":
            for parent in (Path("/Applications"),Path.home()/"Applications"):
                exe=parent/"Godot.app/Contents/MacOS/Godot"
                if exe.is_file() and not exe.is_symlink() and Tools.fingerprint(exe)=="c7cccbf8fb143e34e02fd6521e09be2c2b974f0d5db080b19071c9c570718ccf":
                    return exe
            return None
        if os.name!="nt":''')
    edit(app/"tools43.py",'code=("import json,sys;"','''from public_factory import Factory
            ext=Factory(self.root,json.loads((self.root/"manifest.json").read_bytes())["target"])
            if not ext.valid:
                return {"state":"factory_missing"}
            code=("import json,sys;"
                  "sys.path.append(sys.argv[2]);"''')
    edit(app/"tools43.py",'code,str(self.root)]','code,str(self.root),str(ext.folder)]')
    edit(config/"updates43.py",'CURRENT_VERSION = "4.3.0-preview.2"','CURRENT_VERSION = "'+VERSION+'"')
    assert 'PUBLISHER_MODULUS = ""' in (config/"updates43.py").read_text()
    assert 'PUBLISHER_CERT_SHA256 = ""' in (config/"install43.py").read_text()
    ui=app/"launcher.html"
    assert digest(logo)=="fcb6326b3303ca9d8fed663a8d44a47dc83eb974ffc60d459e62f55f10f0683f"
    edit(ui,"<header><b>XCE · 4.3","<header><b><img width='36' height='36' alt='' style='vertical-align:middle' src='data:image/png;base64,"+base64.b64encode(logo.read_bytes()).decode()+"'> XCE · "+VERSION)
    edit(ui,'<div id="factory">','''<section id="addon"><p data-xce-key="addon.info"></p>
<button id="addonPlan" data-xce-key="addon.plan"></button>
<p role="status" id="addonState"></p>
<dialog id="addonConfirm"><p data-xce-key="addon.consent"></p><pre id="addonList"></pre>
<button id="addonNo" data-xce-key="dependency.decline" autofocus></button>
<button id="addonYes" data-xce-key="ui.yesInstall"></button></dialog></section>
<div id="factory">''')
    edit(ui,"xceLocaleConnect(call,",r"""let addonRequest;
$('addonPlan').onclick=async()=>{
 const p=await call('factory-plan');if(!p.wheels)return;
 addonRequest=p.plan;
 $('addonList').textContent=(p.bytes/1048576).toFixed(1)+' MiB\n'+p.wheels.map(x=>x.file+'\n'+x.url+'\nSHA-256: '+x.sha256).join('\n\n');
 $('addonConfirm').showModal();$('addonNo').focus()
};
$('addonNo').onclick=()=>{$('addonConfirm').close();addonRequest=null};
$('addonYes').onclick=async()=>{
 $('addonConfirm').close();$('addonPlan').disabled=true;
 $('addonState').textContent=window.xceT('addon.wait');
 try{
 const result=await call('factory-install',{plan:addonRequest,consent:true});
 if(!result.installed)throw Error();
 $('addonState').textContent=window.xceT('addon.restart')
 }catch{$('addonState').textContent=window.xceT('addon.error');$('addonPlan').disabled=false}
};
call('status').then(v=>{$('addon').hidden=v.modules.includes("FACTORY");$('factory').hidden=!$('addon').hidden});
xceLocaleConnect(call,""")
    edit(ui,"https://godotengine.org/download/windows/","https://godotengine.org/download/")
    langs=json.loads((config/"locales43.json").read_bytes())
    for k,values in {
        "vi":["Xem 4 mẫu không cần tải thêm. Để dựng mới cần thư viện Factory, Godot 4.7.2 và OpenGL 3.3.","Xem 5 thư viện Factory","Tải từ PyPI và cài riêng cho tài khoản này? XCE kiểm SHA-256 từng tệp. Không sửa PATH.","Đang tải và kiểm tra…","Đã cài. Hãy thoát và mở lại XCE, sau đó kiểm tra công cụ.","Không thể cài. Kiểm tra kết nối và dung lượng rồi thử lại."],
        "en":["Browse 4 examples offline. New builds require Factory libraries, Godot 4.7.2 and OpenGL 3.3.","Review 5 Factory libraries","Download from PyPI and install for this user? SHA-256 is checked for each file. No PATH change.","Downloading and verifying…","Installed. Restart XCE, then check the tools.","Install failed. Check network and free space before retrying."],
        "zh-Hans":["可离线查看 4 个示例。创建新角色需要 Factory 库、Godot 4.7.2 和 OpenGL 3.3。","查看 5 个 Factory 库","从 PyPI 下载并为当前用户安装吗？将逐一验证 SHA-256，不会更改 PATH。","正在下载并验证…","已安装。请重启 XCE 并检查工具。","安装失败，请检查网络连接和磁盘空间。"]
    }.items():
        for key,val in zip(["info","plan","consent","wait","restart","error"],values):
            langs[k]["addon."+key]=val
    (config/"locales43.json").write_text(json.dumps(langs,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    for f in ("launcher.html","start.py","tools43.py","launcher42.py"):
        shutil.copy2(app/f,config/f)
    for f in ("start.py","launcher42.py","tools43.py","distribution/updates43.py","src/xce/cli.py","scripts/flow_g02.py"):
        path=app/f
        path.write_text("# Modified for XCE public package 4.3.0-preview.3: optional isolated Factory, no private distribution.\n"+path.read_text(encoding="utf-8"),encoding="utf-8")
        if "/" not in f:shutil.copy2(path,config/f)
    (app/"BINARY-NOTICES.md").write_text("""# XCE 4.3.0-preview.3 · unsigned public test build

This is not a signed or stable release. Keep operating system protections enabled. If blocked, wait for a signed build. Back up user data. No automatic upgrades. No third-party account login.
Open Studio to inspect four generated examples. To build new models, review the five optional Factory packages, accept their installation only if desired and restart. Check Godot 4.7.2 and OpenGL 3.3 separately.

LICENSE and NOTICE apply to XCE. THIRD_PARTY_NOTICES.md describes the source, not the binary. Packaging changes add branding, explicit per-user Factory setup, native wrappers and locked preview version. See recipes/real-human for CC0 provenance. Examples were generated from the public CLI; they are technical samples, not a guarantee of artistic quality.
Bundled Three.js r187 retains demo/three/LICENSE. Six Python core dependencies retain their complete licenses in core/*.dist-info/licenses. CPython includes its own license in the companion runtime. NumPy, SciPy, OpenCV, ModernGL and glcontext are optional downloads, not included here. Each upstream component retains its own terms. Godot, Blender, AI services, models and GPU drivers are not bundled.
""",encoding="utf8")

def package(base,output,cache,commit,platform,logo):
    if not re.fullmatch("[0-9a-f]{40}",commit):raise ValueError("Invalid source pin")
    lock=json.loads((cache/(platform+".json")).read_bytes())
    assert lock["target"]==platform and len(lock["wheels"])==11
    shutil.copytree(base,output)
    lockdir=output/"distribution/locks"
    lockdir.mkdir()
    shutil.copyfile(cache/(platform+".json"),lockdir/(platform+".json"))
    for row in lock["wheels"]:
        if row["profile"]=="CORE":
            if row["sha256"] not in (output/"requirements.lock").read_text(): raise ValueError("CORE wheel not in public lock")
            unpack(cache/row["file"],output/"core",row)
    patch(output,lock,logo)
    sys.path.insert(0,str(output/"src"))
    from xce.catalog import command
    command("rebuild-registry",root=output)
    print(command("audit",root=output))
    info=json.loads((output/"manifest.json").read_bytes())
    info.update(version=VERSION,commit=commit,target=platform,modules=["CORE","STUDIO","SDK"],optional=["FACTORY"],channel="preview")
    info["files"]={p.relative_to(output).as_posix():digest(p) for p in sorted(output.rglob("*")) if p.is_file() and p!=output/"manifest.json"}
    (output/"manifest.json").write_text(json.dumps(info,sort_keys=True,indent=2)+"\n")
    print(platform,len(info["files"]),digest(output/"manifest.json"))
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("base","output","cache","logo"):p.add_argument(name,type=Path)
    p.add_argument("commit");p.add_argument("platform",choices=("Windows-x64","macOS-arm64","macOS-x64"))
    a=p.parse_args()
    package(a.base,a.output,a.cache,a.commit,a.platform,a.logo)
