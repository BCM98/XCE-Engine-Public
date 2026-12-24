"""Opt-in, loopback-only ComfyUI bridge. A queued job is not an inferred asset.
No session discovery, auto-install, download, subprocess, prompt execution on
import, listening socket, web proxy, or HTTP redirect. Local backend is trusted
software supplied by the operator, not a sandbox for installed custom nodes.
"""
from __future__ import annotations

import copy, hashlib, http.client, io, json, math, re, time, uuid
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from PIL import Image, ImageOps
from .workshop_authored_v9 import inspect_blob

BASE = "http://127.0.0.1:8188"
PROFILES = ("rh_pixal3d", "comfy_core_pixal3d", "comfy_core_trellis2")
ROOT = Path(__file__).resolve().parents[2]
PRESETS = ROOT/"recipes/image3d-comfy"
RH_REV = "70a25df40d3d7ccb773f647caf9910a1378abc0a"
CORE_REV = "eabca39e45ea28b45ebba760e0d39aad3433acfb"
FILES = {"rh-api-profile.json":"8d05886f250539c4a10a105629eee7aa9a65c8d0e65d64143b15122e0d30d101",
         "native-graph-spec.json":"f9edaa1c8bddfe477aa7d301edec96f95ea7644926e9ad89dbd767da5909ab6a"}
MAX_IMAGE=48<<20
MAX_GLB=512<<20
MAX_REPLY=8<<20
ID=re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
TOKEN=re.compile(r"xce-[a-f0-9]{32}\Z")


def _sha(b): return hashlib.sha256(b).hexdigest()


def _canonical(obj): return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def _json(raw):
    def unique(rows):
        out=dict(rows)
        if len(out)!=len(rows):raise ValueError("Duplicate key")
        return out
    def bad(k):raise ValueError("Non-finite JSON value")
    return json.loads(raw,object_pairs_hook=unique,parse_constant=bad)


def _read(p,limit):
    p=Path(p)
    if p.is_symlink() or not p.is_file() or not 0<p.stat().st_size<=limit:raise ValueError("Expected a regular local file within size limit")
    return p.read_bytes()


def _profile(name):
    data=_read(PRESETS/name,2<<20)
    if _sha(data)!=FILES[name]:raise ValueError("Bundled ComfyUI profile differs from verified snapshot")
    return _json(data)


def _base(url):
    u=urlsplit(url)
    if u.scheme!="http" or u.hostname not in ("127.0.0.1","localhost","::1") or u.username is not None or u.password is not None or u.path not in ("","/") or u.query or u.fragment:
        raise ValueError("Select the local ComfyUI server, e.g. http://127.0.0.1:8188")
    port=u.port if u.port is not None else 80
    if not 1<=port<=65535:raise ValueError("Invalid local port")
    return ("::1" if u.hostname=="::1" else "127.0.0.1"),port


def _http(url,method,endpoint,timeout,*,body=None,kind=None,limit=MAX_REPLY,binary=False):
    host,port=_base(url)
    if not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or not 0<timeout<=3600:raise ValueError("Invalid request timeout")
    conn=http.client.HTTPConnection(host,port,timeout=timeout)
    try:
        conn.request(method,endpoint,body,{"Content-Type":kind} if kind else {})
        r=conn.getresponse()
        if not 200<=r.status<300:
            # Do not follow Location or arbitrary filenames supplied by server.
            raise ValueError("Local ComfyUI "+endpoint.split("?")[0]+": HTTP "+str(r.status))
        raw=r.read(limit+1)
        if len(raw)>limit:raise ValueError("ComfyUI response exceeds size limit")
        return raw if binary else _json(raw)
    except (OSError,http.client.HTTPException) as e:
        raise ValueError("Cannot reach local ComfyUI: "+str(e)) from e
    finally:conn.close()


def _image(path):
    raw=_read(path,MAX_IMAGE)
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in ("PNG","JPEG","WEBP") or max(im.size)>8192 or min(im.size)<16 or im.width*im.height>24_000_000:
            raise ValueError("Select one PNG/JPEG/WebP under 24 megapixels")
        if getattr(im,"n_frames",1)!=1:raise ValueError("Expected a single image")
        # Upload only pixel data of the selected file; never paths, EXIF, other
        # attachments, labels or account information. Keep transparent background.
        pixels=ImageOps.exif_transpose(im).convert("RGBA" if ("A" in im.getbands() or "transparency" in im.info) else "RGB")
        clean=Image.frombytes(pixels.mode,pixels.size,pixels.tobytes())
        out=io.BytesIO(); clean.save(out,format="PNG",compress_level=4)
    b=out.getvalue()
    if len(b)>MAX_IMAGE:raise ValueError("Cleaned PNG exceeds upload limit")
    return b,_sha(raw)


def _graph(adapter,workflow):
    if adapter not in PROFILES:raise ValueError("Unknown Comfy backend profile")
    if adapter=="rh_pixal3d":
        expected=_profile("rh-api-profile.json")
        if workflow is not None:
            other=_load_workflow(workflow)
            if other!=expected:raise ValueError("RH adapter only accepts its pinned API graph")
        return expected,"1","4",RH_REV
    if workflow is None:
        raise ValueError("Export (API Format) from the official Pixal3D & TRELLIS.2 template; pass that local JSON as workflow")
    source=_load_workflow(workflow)
    spec=_profile("native-graph-spec.json")
    chosen={}
    def visit(i):
        if i in chosen:return
        expected=spec[i]; n=source.get(i)
        if not isinstance(n,dict) or n.get("class_type")!=expected["class_type"] or not isinstance(n.get("inputs"),dict):
            raise ValueError("Node #"+i+" differs from pinned Comfy-Org topology")
        args=n["inputs"]
        for k,edge in expected["links"].items():
            if args.get(k)!=edge:raise ValueError("Unexpected Comfy-Org graph connection at #"+i+"."+k)
        allowed=expected["widget_values"]
        literals={k:v for k,v in args.items() if k not in expected["links"]}
        for k,v in literals.items():
            if i=="122" and k=="image":continue        # replaced with selected PNG
            if i=="322" and k in ("filename_prefix","viewport_state"):continue  # replaced
            if i=="316" and k=="value" and type(v) is bool:continue
            if isinstance(v,(dict,list)) or not any(type(v) in (float,int) and type(a) in (float,int) and v==a or type(v)==type(a) and v==a for a in allowed):
                raise ValueError("Non-canonical widget or unapproved link at #"+i+"."+k)
        chosen[i]={"class_type":n["class_type"],"inputs":copy.deepcopy(args)}
        for src,slot in expected["links"].values():visit(src)
    visit("322")
    chosen["316"]["inputs"]["value"]=adapter=="comfy_core_trellis2"
    chosen["322"]["inputs"]["viewport_state"]=""
    return chosen,"122","322",CORE_REV


def _load_workflow(workflow):
    d=copy.deepcopy(workflow) if isinstance(workflow,dict) else _json(_read(workflow,2<<20))
    if not isinstance(d,dict) or not 0<len(d)<=240:raise ValueError("Expected API-format graph, not UI template JSON")
    return d


def _rh_schema(c, row):
    kinds = {
        "RunningHubPixal3DModelLoader":{"attention_backend":"COMBO","sparse_conv_backend":"COMBO","low_vram":"BOOLEAN"},
        "RunningHubPixal3DSaveGLB":{"asset":"PIXAL3D_ASSET","decimation_target":"INT","texture_size":"INT","remesh":"BOOLEAN","filename_prefix":"STRING"},
    }
    kinds["RunningHubPixal3DImageTo3D"]={"pipe":"PIXAL3D_PIPE","image":"IMAGE","seed":"INT","resolution":"COMBO","mesh_scale":"FLOAT",
        "extend_pixel":"INT","camera_image_resolution":"INT","max_num_tokens":"INT"}
    for phase in ("ss","shape_slat","tex_slat"):
        for key in ("guidance_strength","guidance_rescale","sampling_steps","rescale_t"):
            kinds["RunningHubPixal3DImageTo3D"][phase+"_"+key]="INT" if key=="sampling_steps" else "FLOAT"
    ret={"RunningHubPixal3DModelLoader":["PIXAL3D_PIPE"],"RunningHubPixal3DImageTo3D":["PIXAL3D_ASSET","STRING"],"RunningHubPixal3DSaveGLB":["STRING"]}
    if c not in kinds:return
    fields={**row.get("input",{}).get("required",{}),**row.get("input",{}).get("optional",{})}
    for k,typ in kinds[c].items():
        entry=fields.get(k,[])
        have=("COMBO" if isinstance(entry[0],list) else entry[0]) if entry else None
        if have!=typ:raise ValueError("Incompatible RH adapter schema: "+c+"."+k)
    if row.get("output")!=ret[c]:raise ValueError("Incompatible RH adapter outputs: "+c)


def _schemas(base,graph,timeout):
    # Query only named node schemas, not unrelated work/history.
    info={}; pins={}
    for n in graph.values():
        c=n["class_type"]
        if c not in info:
            row=_http(base,"GET","/object_info/"+quote(c,safe=""),timeout)
            if not isinstance(row,dict) or not isinstance(row.get(c),dict):raise ValueError("Missing installed ComfyUI node: "+c)
            _rh_schema(c,row[c])
            info[c]=row[c]; pins[c]=_sha(_canonical(row[c].get("input",{})))
        ins=info[c].get("input",{}); required=ins.get("required",{}); known={**required,**ins.get("optional",{})}
        args=n["inputs"]
        # DynamicCombo child keys for solid remeshing are emitted by Comfy's
        # API exporter. No arbitrary subkeys or alternate execution classes.
        extra=set(args)-set(known)
        if c=="RemeshMesh":extra-= {"sign_mode.fill","sign_mode.qef"}
        if extra or set(required)-set(args):raise ValueError("Installed schema differs at "+c+": "+", ".join(sorted(extra| (set(required)-set(args)))))
        for k,val in args.items():
            if k not in known or isinstance(val,list) or (c=="LoadImage" and k=="image"):continue
            pi=known[k]
            if not isinstance(pi,list) or not pi:raise ValueError("Unrecognized input schema on "+c+"."+k)
            options=pi[0] if isinstance(pi[0],list) else (pi[1].get("options") if pi[0]=="COMBO" and len(pi)>1 and isinstance(pi[1],dict) else None)
            if isinstance(options,list) and val not in options:raise ValueError(c+"."+k+": selected model/option is not installed")
    return pins


def submit(image_path, *, adapter, base_url=BASE, workflow=None, timeout=30):
    _base(base_url); graph,load,save,rev=_graph(adapter,workflow)
    pins=_schemas(base_url,graph,timeout)
    image,source_sha=_image(image_path); token="xce-"+uuid.uuid4().hex; name=token+".png"
    boundary="XCE"+uuid.uuid4().hex
    # Generated name has no local filename; request does not permit overwrites.
    msg=(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n'.encode()
         +image+f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="type"\r\n\r\ninput\r\n--{boundary}--\r\n'.encode())
    up=_http(base_url,"POST","/upload/image",timeout,body=msg,kind="multipart/form-data; boundary="+boundary)
    if not isinstance(up,dict) or up.get("name")!=name or up.get("subfolder")!="" or up.get("type")!="input":
        raise ValueError("ComfyUI upload receipt does not match selected image")
    graph[load]["inputs"]["image"]=name; graph[save]["inputs"]["filename_prefix"]="xce/"+token
    res=_http(base_url,"POST","/prompt",timeout,body=_canonical({"prompt":graph,"client_id":token}),kind="application/json")
    pid=res.get("prompt_id") if isinstance(res,dict) else None
    if not isinstance(pid,str) or not ID.fullmatch(pid) or res.get("node_errors"):
        raise ValueError("Local ComfyUI did not accept the graph")
    return {"schema":"xce.comfy-job/1","adapter":adapter,"base_url":base_url,"prompt_id":pid,"output_node":save,"token":token,
            "source_sha256":source_sha,"uploaded_png_sha256":_sha(image),"prompt_sha256":_sha(_canonical(graph)),
            "profile_revision":rev,"node_schema_sha256":pins,"state":"submitted",
            "scope":"Accepted by the selected local HTTP server; not proof of model execution or quality."}


def _history(receipt,timeout):
    if not isinstance(receipt,dict) or receipt.get("schema")!="xce.comfy-job/1" or receipt.get("adapter") not in PROFILES:raise ValueError("Invalid Comfy job receipt")
    pid=receipt.get("prompt_id");token=receipt.get("token");out=receipt.get("output_node")
    if not isinstance(pid,str) or not ID.fullmatch(pid) or not isinstance(token,str) or not TOKEN.fullmatch(token) or out!=("4" if receipt["adapter"]=="rh_pixal3d" else "322"):
        raise ValueError("Invalid Comfy job reference")
    history=_http(receipt["base_url"],"GET","/history/"+pid,timeout)
    if not isinstance(history,dict):raise ValueError("Invalid Comfy job history")
    x=history.get(pid)
    if x is None:return "pending",None
    if not isinstance(x,dict):raise ValueError("Invalid Comfy job record")
    progress=x.get("status",{})
    if progress.get("status_str")=="error":return "failed",None
    if not progress.get("completed"):return "running",None
    if progress.get("status_str")!="success":return "unknown",None
    # Bind received output to this submitted prompt, not arbitrary local paths.
    expected=x.get("prompt")
    if not isinstance(expected,list) or len(expected)<3 or expected[1]!=pid or not isinstance(expected[2],dict) or _sha(_canonical(expected[2]))!=receipt.get("prompt_sha256"):
        raise ValueError("ComfyUI returned different prompt history")
    ui=x.get("outputs",{}).get(out,{})
    entries=ui.get("3d",[])
    # Core v0.33 used UI.PreviewUI3DAdvanced returning result[0] as the
    # relative output path. Later builds use 3d:[SavedResult]. Never resolve
    # arbitrary paths; accept one known directory + this job's generated name.
    if not entries and receipt["adapter"].startswith("comfy_core_"):
        old=ui.get("result",[])
        if isinstance(old,list) and old and isinstance(old[0],str) and old[0].startswith("xce/"):
            entries=[{"filename":old[0][4:],"subfolder":"xce","type":"output"}]
    good=[o for o in entries if isinstance(o,dict) and o.get("type")=="output" and o.get("subfolder")=="xce" and
          isinstance(o.get("filename"),str) and re.fullmatch(re.escape(token)+r"_[0-9]{5,}_?\.glb",o["filename"])]
    if len(good)!=1:raise ValueError("Local backend finished but returned no unique GLB for this job")
    return "completed",{k:good[0][k] for k in ("type","subfolder","filename")}


def status(receipt, *, timeout=10):
    state,obj=_history(receipt,timeout)
    return {"prompt_id":receipt["prompt_id"],"state":state,"output":obj}


def collect(receipt, output_glb, *, timeout=30):
    dest=Path(output_glb)
    if dest.suffix.lower()!=".glb" or dest.is_symlink() or dest.exists() or not dest.parent.is_dir():raise ValueError("Choose a new .glb path")
    state,entry=_history(receipt,timeout)
    if state!="completed":raise ValueError("ComfyUI job is "+state)
    b=_http(receipt["base_url"],"GET","/view?"+urlencode(entry),timeout,limit=MAX_GLB,binary=True)
    inspection=inspect_blob(b)
    if not any(v["triangles"]>0 for v in inspection["draws"].values()):raise ValueError("Output has no drawable triangles")
    with dest.open("xb") as f:f.write(b)
    return {"state":"collected","prompt_id":receipt["prompt_id"],"adapter":receipt["adapter"],"source_sha256":receipt["source_sha256"],
            "bytes":len(b),"sha256":_sha(b),"active_draws":len(inspection["draws"]),
            "scope":"GLB returned by local server, checked for embedded scene and triangles. Not an independent model execution or visual-quality certificate."}


def run(image_path,output_glb,*,adapter,base_url=BASE,workflow=None,timeout=900,poll=2):
    if not isinstance(timeout,(float,int)) or not math.isfinite(timeout) or not 0<timeout<=86400 or not isinstance(poll,(float,int)) or not math.isfinite(poll) or not .05<=poll<=60:raise ValueError("Invalid Comfy wait or poll interval")
    p=Path(output_glb)
    if p.exists() or p.is_symlink() or p.suffix.lower()!=".glb" or not p.parent.is_dir():raise ValueError("Choose new GLB destination before submitting")
    rec=submit(image_path,adapter=adapter,base_url=base_url,workflow=workflow,timeout=min(30,timeout))
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        state=status(rec,timeout=max(.05,min(10,deadline-time.monotonic())))["state"]
        if state=="completed":return {**collect(rec,p,timeout=min(timeout,60)),"job":rec}
        if state in ("failed","unknown"):raise ValueError("ComfyUI job "+rec["prompt_id"]+": "+state)
        time.sleep(min(poll,max(0,deadline-time.monotonic())))
    return {"state":"still_pending","job":rec,"output_written":False,"scope":"Timed out; the local job was not cancelled. Resume with collect."}
