"""Prepare a public-only media tree. No downloads and no private credentials.
Run after distribution/build43_public.py, with pinned wheel files and approved icon."""
from __future__ import annotations
import sys, shutil, base64, json, argparse, hashlib, re
from pathlib import Path
from factory import unpack,digest
HERE=Path(__file__).resolve().parent
VERSION="4.3.0-preview.6"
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
        from public_factory import Factory, FactorySetup
        runtime = Factory(root,info["target"])
        self.external = FactorySetup(runtime, self.tools, "FACTORY" in info["modules"])''')
    edit(app/"launcher42.py",'if key == "tools-status":','''if key == "factory-plan":
            if payload is not None and (not isinstance(payload, dict) or set(payload) != {"include_blender"}
                                        or type(payload["include_blender"]) is not bool):
                raise ValueError("invalid Factory selection")
            return self.external.plan(include_blender=payload["include_blender"] if payload is not None else False)
        if key == "factory-cancel":
            return self.external.cancel(payload)
        if key == "factory-install":
            if self.proc is not None and self.proc.poll() is None:
                raise RuntimeError("Wait for active job")
            return self.external.install(payload)
        if key in ("factory","studio-build") and "FACTORY" not in self.info["modules"]:
            raise ValueError("Factory not active")
        if key == "tools-status":''')
    edit(app/"launcher42.py",'{"studio-build", "factory", "locale-set",','{"studio-build", "factory-install", "factory-cancel", "factory", "locale-set",')
    edit(app/"launcher42.py",'Path.home() / "XCE-Preview-Workspace"','Path.home() / "XCE-Public-Workspace"')
    edit(app/"tools43.py",'    def status(self, workflow):',
         '    def status(self, workflow, *, required_only=False):')
    edit(app/"tools43.py",'        for key,pin in PINS.items():','''        for key,pin in PINS.items():
            if required_only and key!=("blender" if workflow=="authoring" else "godot"):
                continue''')
    edit(app/"tools43.py",'    def install(self, payload):','    def approve(self, payload):')
    edit(app/"tools43.py",'        if self.probe(tool,self.locate(tool))["state"]=="present":','''        return tool

    def install(self, payload):
        tool=self.approve(payload)
        result=self.install_approved(tool)
        if result["state"]=="linked":
            result["ready"]=self.status("authoring" if tool=="blender" else "factory",required_only=True)["ready"]
        return result

    def install_approved(self, tool):
        pin=PINS[tool]
        if self.probe(tool,self.locate(tool))["state"]=="present":''')
    edit(app/"tools43.py",'''        return {"state":"linked","tool":tool,"version":observed["version"],
                "ready":self.status("authoring" if tool=="blender" else "factory")["ready"]}''',
         '''        return {"state":"linked","tool":tool,"version":observed["version"]}''')
    edit(app/"vendor_bootstrap.py",'   fetch(pin, local_archive)','''   from public_factory import retry_download
   retry_download(fetch, pin, local_archive)''')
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
<label><input type="checkbox" id="addonBlender"> <span data-xce-key="addon.blenderOptional"></span></label>
<button id="addonPlan" data-xce-key="addon.plan"></button>
<p role="status" id="addonState"></p>
<dialog id="addonConfirm"><p data-xce-key="addon.consent"></p><pre id="addonList"></pre>
<button id="addonNo" data-xce-key="dependency.decline" autofocus></button>
<button id="addonYes" data-xce-key="ui.yesInstall"></button></dialog></section>
<div id="factory">''')
    # Packaged users review both providers in the one optional Factory setup dialog.
    # The existing authoring API remains compatible; do not show a duplicate install button.
    edit(ui,"if(row.plan){","if(row.plan&&row.tool!=='godot'&&row.tool!=='blender'){")
    edit(ui,"$('setupTools').scrollIntoView({block:'nearest'})","$('addon').scrollIntoView({block:'nearest'})")
    edit(ui,"xceLocaleConnect(call,",r"""let addonRequest;
let addonPrerequisites=[];
const addonLabels=keys=>[...keys].map(key=>window.xceT(key)).join(' ');
$('addonPlan').onclick=async()=>{
 const button=$('addonPlan');button.disabled=true;
 addonPrerequisites=[];
 try{
  const p=await call('factory-plan',{include_blender:$('addonBlender').checked});if(p.error)throw Error();
  if(p.godot_manual)addonPrerequisites.push('addon.manualGodot');
  if(p.blender_manual)addonPrerequisites.push('addon.manualBlender');
  if(p.opengl_unavailable)addonPrerequisites.push('addon.openGL');
  if(p.restart)addonPrerequisites.push('addon.restart');
  if(!p.plan){
   $('addonState').textContent=addonLabels(addonPrerequisites.length?addonPrerequisites:
      [p.ready?'addon.ready':'addon.error']);
   return;
  }
  addonRequest=p.plan;
  $('addonList').textContent=(p.bytes/1048576).toFixed(1)+' MiB\n'+
   p.files.map(x=>x.file+' ('+(x.bytes/1048576).toFixed(1)+' MiB)\n'+x.url+'\nSHA-256: '+x.sha256).join('\n\n')+
   (addonPrerequisites.length?'\n\n'+addonLabels(addonPrerequisites):'');
  $('addonConfirm').showModal();$('addonNo').focus();
 }catch{$('addonState').textContent=window.xceT('addon.error')}
 finally{button.disabled=false}
};
function cancelAddon(){
 const plan=addonRequest;addonRequest=null;
 if(plan)call('factory-cancel',{plan}).catch(()=>{});
}
$('addonNo').onclick=()=>{cancelAddon();$('addonConfirm').close()};
$('addonConfirm').addEventListener('cancel',cancelAddon);
$('addonYes').onclick=async()=>{
 const plan=addonRequest;addonRequest=null;
 $('addonConfirm').close();if(!plan)return;
 const button=$('addonPlan');button.disabled=true;
 $('addonState').textContent=window.xceT('addon.wait');
 try{
  const result=await call('factory-install',{plan,consent:true});
  if(!Array.isArray(result.failed))throw Error();
  const notices=new Set();
  for(const component of result.failed)notices.add(component==='godot'?'addon.godotError':
    component==='blender'?'addon.blenderError':'addon.wheelsError');
  if(result.restart)notices.add('addon.restart');
  if(result.opengl_unavailable)notices.add('addon.openGL');
  if(result.probe_failed)notices.add('addon.error');
  if(!result.godot_ready&&!result.failed.includes('godot')&&!result.probe_failed)notices.add('addon.manualGodot');
  if(!notices.size)notices.add('addon.installed');
  $('addonState').textContent=addonLabels(notices);
 }catch{$('addonState').textContent=window.xceT('addon.error')}
 finally{button.disabled=false}
};
xceLocaleConnect(call,""")
    edit(ui,"https://godotengine.org/download/windows/","https://godotengine.org/download/")
    langs=json.loads((config/"locales43.json").read_bytes())
    for k,values in {
        "vi":["Xem 4 mẫu ngoại tuyến. Chỉ tải thêm khi bạn muốn dựng nhân vật mới.","Xem các thành phần Factory còn thiếu","Chỉ tải các tệp bên dưới từ nguồn đã ghi. XCE kiểm kích thước và SHA-256, cài riêng cho tài khoản này, không sửa PATH hay cài trình điều khiển.","Đang tải và xác minh…","Hãy thoát và mở lại XCE để bật các thư viện Factory.","Không thể hoàn tất. Mở lại danh sách để kiểm tra và thử lại.","Cài Godot 4.7.2 từ trang chính thức, rồi kiểm tra lại.","Không tạo được OpenGL 3.3. Kiểm tra hỗ trợ đồ họa hoặc trình điều khiển của hệ điều hành; XCE không tự cập nhật.","Factory đã sẵn sàng.","Đã cài các thành phần được chọn. Kiểm tra công cụ rồi dựng thử.","Chưa cài được Godot. Kiểm tra dung lượng hoặc cài bản chính thức rồi quét lại.","Chưa cài được thư viện Factory. Kiểm tra kết nối, dung lượng và thư mục cài."],
        "en":["Browse 4 examples offline. Download more only to build a new character.","Review missing Factory components","Download only the files listed below from their listed sources. XCE checks lengths and SHA-256 and installs for this user without changing PATH or installing drivers.","Downloading and verifying…","Quit and reopen XCE to activate the Factory packages.","Could not finish. Review the list again and retry.","Install Godot 4.7.2 from the official site, then scan again.","OpenGL 3.3 could not start. Check OS graphics support or drivers; XCE does not update them.","Factory is ready.","The selected components were installed. Check tools before building.","Godot could not be installed. Check free space or install the official build and scan again.","Factory packages could not be installed. Check network, free space and the install folder."],
        "zh-Hans":["可离线查看 4 个示例，仅在创建新角色时需要下载。","查看缺少的 Factory 组件","只从下列来源下载所列文件。XCE 验证文件长度和 SHA-256，仅为当前用户安装，不修改 PATH 或安装驱动程序。","正在下载和验证…","请退出并重新打开 XCE 以启用 Factory 库。","未能完成。请重新查看列表并重试。","请从官方网站安装 Godot 4.7.2，再次检查。","无法启动 OpenGL 3.3。请检查系统图形支持或驱动程序；XCE 不会自动更新。","Factory 已就绪。","已安装所选组件。请检查工具后再构建。","无法安装 Godot。请检查磁盘空间，或安装官方版本后重新扫描。","无法安装 Factory 库。请检查网络、磁盘空间和安装文件夹。"],
    }.items():
        for key,val in zip([
            "info","plan","consent","wait","restart","error","manualGodot","openGL",
            "ready","installed","godotError","wheelsError"
        ],values):
            langs[k]["addon."+key]=val
    for language, values in {'vi': ['Thêm Blender portable nếu thiếu (tùy chọn)', 'Cài hoặc liên kết Blender bản tương thích bằng tay; không có gói tự động cho hệ này.', 'Chưa cài được Blender. Xem lại bộ tệp được duyệt hoặc liên kết bản tương thích.'], 'en': ['Include portable Blender if missing (optional)', 'Install or link compatible Blender manually; no automatic package for this host.', 'Blender could not be installed. Review the batch or link a compatible copy.'], 'zh-Hans': ['缺少时包含便携 Blender（可选）', '请手动安装或关联兼容 Blender；此平台不支持自动安装。', '未能安装 Blender。请检查文件清单或关联兼容版本。']}.items():
        langs[language].update(zip(("addon.blenderOptional", "addon.manualBlender", "addon.blenderError"),values))
    (config/"locales43.json").write_text(json.dumps(langs,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    for f in ("launcher.html","start.py","tools43.py","launcher42.py"):
        shutil.copy2(app/f,config/f)
    for f in ("start.py","launcher42.py","tools43.py","distribution/updates43.py","src/xce/cli.py","scripts/flow_g02.py"):
        path=app/f
        path.write_text(f"# Modified for XCE public package {VERSION}: optional isolated Factory, no private distribution.\n"+path.read_text(encoding="utf-8"),encoding="utf-8")
        if "/" not in f:shutil.copy2(path,config/f)
    (app/"BINARY-NOTICES.md").write_text(f"""# XCE {VERSION} · unsigned public test build

This is not a signed or stable release. Keep operating system protections enabled. If blocked, wait for a signed build. Back up user data. No automatic upgrades. No third-party account login.
Open Studio to inspect four generated examples. To build new models, review the exact missing Factory packages and, on Windows x64, the pinned portable Godot 4.7.2 download where needed. One consent covers only the listed files. Restart XCE after adding the Factory packages. On macOS install official Godot separately. OpenGL 3.3 and graphics drivers remain system prerequisites.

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
