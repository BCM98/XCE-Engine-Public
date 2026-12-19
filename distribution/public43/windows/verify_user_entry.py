"""Read-only pre-native Windows p7 user-entry gate. No packaging or execution."""
import argparse
import json
from pathlib import Path
import re
import struct

SLOT = "XCE-Public-4.3-p7"
OUTPUT = "XCE-4.3.0-preview.7-Windows-x64-Unsigned-Setup.exe"
CORE = ("annotated_types", "pillow", "pydantic", "pydantic_core", "typing_extensions", "typing_inspection")
PRIVATE = r"$INSTDIR\app\runtime\python.exe"
START = r"$INSTDIR\app\start.py"


def require(condition, description):
    if not condition:
        raise ValueError(description)


def check_source(source):
    code = source.casefold()
    require(re.search(r'(?m)^requestexecutionlevel\s+user\s*$', code), "Setup requests a standard-user execution level")
    require(re.search(r'(?m)^!define\s+slot\s+"' + SLOT.casefold() + r'"\s*$', code), "p7 must have a separate slot")
    require(OUTPUT.casefold() in code, "Unexpected Windows artifact filename")
    require("hklm" not in code and "pythoncore" not in code, "No system Python registration/probing")
    require("programs\\python" not in code and "python.org/downloads" not in code, "No external Python prerequisite")
    require(not re.search(r"set-executionpolicy|executionpolicy\s+bypass|set-mppreference|add-mppreference|"
                          r"disablerealtimemonitoring|enablelua|\\smartscreen|\bsetx\s|"
                          r"setenvironmentvariable\w*\([^\r\n]*[\"']path[\"']|"
                          r"writereg\w*[^\r\n]*\\environment[^\r\n]*\"path\"", code),
            "Setup must not modify Windows protections or PATH")
    require("setshellvarcontext current" in code,
            "Shortcut/registry context must be current user")
    start_lines = [s for s in code.splitlines() if "createshortcut" in s and "$smprograms" in s]
    require(len(start_lines) >= 1, "No installed Start Menu shortcut")
    define = {m.group(1):m.group(2) for m in re.finditer(r'(?m)^!define\s+(\w+)\s+"([^"]+)"', code)}
    private_names = ["${" + n + "}" for n, val in define.items() if val==PRIVATE.casefold()]
    private_names += [m.group(1) for m in re.finditer(r'(?m)^\s*strcpy\s+(\$\w+)\s+"([^"]+)"',code)
                      if m.group(2)==PRIVATE.casefold()]
    private_names += [PRIVATE.casefold()]
    require(any(any(alias in line for alias in private_names)
                and START.casefold() in line and re.search(r"-i\s+-s\s+-b\s+-x\s+utf8\b",line)
                for line in start_lines), "Start shortcut does not point at the private, isolated Python and installed launcher")
    require("xce-public-4.3-p6" not in code and "uninstall\\xce-public-4.3-p6" not in code,
            "Installer must not modify the published p6 slot")
    return True


def check_removed_media(include):
    match=re.search(r'(?ims)^!macro\s+RemoveMedia\b[^\r\n]*\r?\n(.*?)^!macroend',include)
    require(match is not None, "Missing ownership-based media uninstall macro")
    seen = []
    for line in match.group(1).splitlines():
        if re.match(r"(?i)^\s*delete\b", line):
            m = re.match(r'(?i)^\s*delete\s+"([^"]+)"\s*$', line)
            require(m is not None, "Unsupported uninstall Delete variant")
            target=m.group(1).casefold()
            require(target.startswith(r"$instdir\app" + chr(92)) and not any(t in target for t in ("..", "*", "?")),
                    "Uninstall deletes an unowned path or wildcard")
            seen.append(target)
        if re.match(r'(?i)^\s*rmdir\s+/r\b',line):
            raise ValueError("Uninstall must never recursively remove the app, workspace or other folders")
    require(PRIVATE.casefold() in seen and START.casefold() in seen,
            "Uninstaller must remove its explicitly inventoried runtime/launcher")
    return len(seen)


def windows_x64(path):
    with path.open("rb") as f:
        head=f.read(64)
        require(len(head)==64 and head[:2]==b"MZ", "Private runtime is not PE")
        pos=struct.unpack_from("<I",head,60)[0]
        require(64<=pos<=1_048_576,"Outside PE header bounds")
        f.seek(pos)
        require(f.read(6)==b"PE\0\0\x64\x86","Private runtime is not Windows x64 PE")


def check_media(root):
    from hashlib import file_digest
    meta=json.loads((root/"manifest.json").read_text("utf-8"))
    require(meta.get("target")=="Windows-x64","Unexpected package target")
    files=meta["files"]
    selected=["runtime/python.exe","runtime/python312.dll","start.py","launcher42.py"]
    for pkg in CORE:
        candidates=[p for p in files if p.casefold().startswith("core/"+pkg+"-") and p.casefold().endswith(".dist-info/metadata")]
        require(len(candidates)==1,"Missing/duplicate pinned Core package: "+pkg)
        selected.extend(candidates)
    for name in selected:
        f=root/name
        require(name in files and f.is_file() and not f.is_symlink(),"Selected media path is missing or linked: "+name)
        with f.open("rb") as stream:
            require(file_digest(stream,"sha256").hexdigest()==files[name],"Manifest hash mismatch: "+name)
    for native in selected[:2]:
        windows_x64(root/native)
    launch=(root/"launcher42.py").read_text("utf-8")
    require("XCE-Public-Workspace" in launch and '"XCE_HOME"' in launch,
            "Published workspace default / custom path changed")
    for name in ["start.py","launcher42.py","runtime/python312._pth","runtime/python._pth"]:
        f=root/name
        if f.is_file():
            require(not re.search(r"/(?:workspace/scratch|home/agent|mnt/data)|[D-Z]:\\(?:workspace|checkout)\\",
                                  f.read_text("utf-8"),re.I),"Launcher references builder checkout: "+name)
    return len(selected)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--nsis",required=True,type=Path)
    p.add_argument("--include",type=Path)
    p.add_argument("--media",type=Path)
    args=p.parse_args()
    check_source(args.nsis.read_text("utf-8"))
    result={"source_contract":"PASS","native_windows":"NOT_RUN"}
    if args.include: result["uninstall_owned_entries"]=check_removed_media(args.include.read_text("utf-8"))
    if args.media: result["stage_selected_hashes"]=check_media(args.media)
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    main()
