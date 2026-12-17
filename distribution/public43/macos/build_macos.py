# SPDX-License-Identifier: Apache-2.0
"""Build offline Mac launcher layers; all inputs are independently hashed, not private app files."""

import argparse
import hashlib
import io
import json
import os
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PUBLIC_URL = "https://github.com/BCM98/XCE-Engine-Public"
LAUNCHER = {
    "arm64": "1889a026909be895072004d8c2e98b5bdd96a80aea29214bf5fe86493f9661e3",
    "x64": "699bb0db8618cadd28b7b99e7b8a8b61f8ea7e4a1dada9742618885520a87ce9",
}
VER = "4.3.0-preview.6"
BUILD = "4306"
ICON = "9fa5c3e30aef5df1e4586964772d28d537238c6abefa9fd9253462ba52f3faa4"
PINS = {
    "arm64": (
        "aarch64",
        0x100000C,
        "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255",
        "048c169011966390a1532ff083434b22a8e2fbbf8d70d8a315f4ed1b65152ba2",
    ),
    "x64": (
        "x86_64",
        0x1000007,
        "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995",
        "beacaf10cf261413ce75dfd844c1af9569d76c3883b5393df549eb077dfb63e4",
    ),
}
BUNDLE = "XCE.app/Contents/"
R = BUNDLE + "Resources/"


def check(cond, msg):
    if not cond:
        raise ValueError(msg)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def pinned(path, pin):
    check(path.is_file() and not path.is_symlink(), "invalid path")
    b = path.read_bytes()
    check(sha(b) == pin, "wrong hash " + path.name)
    return b


def namecheck(name):
    parts = name.split("/")
    check(
        not name.startswith("/")
        and "\\" not in name
        and ":" not in name
        and not any(
            x in {"", "..", "."} or x.endswith(" ") or any(ord(c) < 32 for c in x)
            for x in parts
        ),
        "unsafe path " + name,
    )


def macho(b, cpu, filename):
    # Check Mach-O headers, supported target platform and loader paths.
    if b[:4] == b"\xca\xfe\xba\xbe":
        n = struct.unpack_from(">I", b, 4)[0]
        check(1 <= n <= 4, "invalid architecture count")
        for i in range(n):
            kind, _st, offset, length, _align = struct.unpack_from(">5I", b, 8 + i * 20)
            if kind == cpu:
                check(length > 32 and offset + length <= len(b), "invalid slice")
                b = b[offset : offset + length]
                break
        else:
            raise ValueError("missing architecture " + filename)
    if b[:4] != b"\xcf\xfa\xed\xfe":
        check(
            not (
                filename.endswith((".dylib", ".so", "/XCE", "/bin/python3.12"))
                or b[:4] == b"\x7fELF"
                or b[:2] == b"MZ"
            ),
            "non-Mach-O binary " + filename,
        )
        return None
    _, ctype, _sub, typ, count, nbytes, _flags, _zero = struct.unpack_from("<8I", b)
    check(
        ctype == cpu and typ in (2, 6, 8) and count <= 500 and 32 + nbytes <= len(b),
        "invalid Mach-O " + filename,
    )
    pos = 32
    dylibs = []
    rpaths = []
    minimum = []
    sign = False
    for i in range(count):
        cmd, span = struct.unpack_from("<II", b, pos)
        check(span >= 8 and pos + span <= 32 + nbytes, "bad Mach-O command")
        if cmd in (0xC, 0x80000018, 0x8000001C, 0x8000001F, 0x80000023):
            offset = struct.unpack_from("<I", b, pos + 8)[0]
            val = b[pos + offset : pos + span].split(b"\0")[0].decode()
            # Upstream Pillow 13.0.0 wheel, independently hash-locked: libjpeg embeds one unused
            # RPATH from its build runner. Reject any @rpath load if that path is present.
            if (
                cmd == 0x8000001C
                and filename == R + "app/core/PIL/.dylibs/libjpeg.62.4.0.dylib"
                and sha(val.encode())
                == "e090999f47726b5d284111ee608703db42a8a1604cc58cacd651b3b64aa111e6"
            ):
                rpaths.append("INACTIVE_UPSTREAM_PILLOW_PATH")
                pos += span
                continue
            check(
                val.startswith(
                    (
                        "/usr/lib/",
                        "/System/Library/",
                        "@loader_path/",
                        "@executable_path/",
                        "@rpath/",
                    )
                ),
                "unsafe dynamic dependency " + val,
            )
            check(
                not any(
                    x in val.lower()
                    for x in ("avcodec", "libx264", "libx265", "ffmpeg", "opencv")
                ),
                "unexpected codec",
            )
            dylibs.append(val)
        if cmd == 0x32:
            plat, ver = struct.unpack_from("<II", b, pos + 8)
            check(plat == 1, "wrong platform")
            minimum.append(ver)
        elif cmd == 0x24:
            minimum.append(struct.unpack_from("<I", b, pos + 8)[0])
        elif cmd == 0x1D:
            sign = True
        pos += span
    check(
        pos == 32 + nbytes and minimum and max(minimum) <= 14 << 16,
        "requires newer macOS or invalid load commands " + filename + str(minimum),
    )
    if cpu == 0x100000C:
        check(sign, "ARM64 binary lacks mandatory linker ad hoc seal " + filename)
    return {
        "dependencies": dylibs,
        "minOS": max(minimum),
        "linker_signature_present": sign,
        "upstream_metadata": rpaths,
    }


def plan_runtime(arch, args):
    target, _cpu, pin, fullpin = PINS[arch]
    # Load only legal notices selected by python-build-standalone's native module metadata.
    full = (
        args.python_archives
        / f"cpython-3.12.16+20261215-{target}-apple-darwin-pgo+lto-full.tar.zst"
    )
    pinned(full, fullpin)
    with subprocess.Popen(
        ["zstd", "-dq", "--stdout", str(full)], stdout=subprocess.PIPE
    ) as proc:
        legal = {}
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for item in tar:
                if not item.isreg():
                    continue
                if item.name == "python/PYTHON.json":
                    meta = json.load(tar.extractfile(item))
                elif item.name.startswith("python/licenses/"):
                    legal[item.name[len("python/") :]] = tar.extractfile(item).read()
        proc.stdout.read()
        check(proc.wait() == 0, "bad licenses archive")
    check(
        meta["target_triple"] == target + "-apple-darwin"
        and meta["python_version"] == "3.12.16",
        "wrong CPython build",
    )
    notices = {meta["license_path"]}
    for mod, rows in meta["build_info"]["extensions"].items():
        if mod == "_tkinter":
            continue
        for row in rows:
            notices.update(row.get("license_paths", []))
    inputs = {R + "runtime/" + name: legal[name] for name in sorted(notices)}
    tarname = (
        f"cpython-3.12.16+20261215-{target}-apple-darwin-install_only_stripped.tar.gz"
    )
    data = pinned(args.python_archives / tarname, pin)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for mem in tar:
            if not mem.isreg():
                continue
            name = mem.name.removeprefix("python/")
            if not (
                name in ("bin/python3.12", "lib/libpython3.12.dylib")
                or name.startswith("lib/python3.12/")
            ):
                continue
            if any(
                n in name.split("/")
                for n in [
                    "site-packages",
                    "idlelib",
                    "ensurepip",
                    "tkinter",
                    "turtledemo",
                    "__pycache__",
                    "test",
                    "tests",
                ]
            ):
                continue
            if (
                name.startswith("lib/python3.12/lib-dynload/_tkinter.")
                or "config-3.12-darwin/" in name
                or name.endswith((".pyc", ".pyo", ".a", ".whl"))
            ):
                continue
            namecheck(name)
            dest = R + "runtime/" + name
            check(dest not in inputs, "duplicate member")
            inputs[dest] = tar.extractfile(mem).read()
    check(R + "runtime/lib/python3.12/encodings/utf_8.py" in inputs, "missing encoding")
    check(R + "runtime/lib/python3.12/LICENSE.txt" in inputs, "no CPython license")
    inputs[R + "XCE.icns"] = pinned(args.icon, ICON)
    inputs[BUNDLE + "Info.plist"] = plistlib.dumps(
        {
            "CFBundleExecutable": "XCE",
            "CFBundleIconFile": "XCE.icns",
            "CFBundleName": "XCE",
            "CFBundleDisplayName": "XCE Preview",
            "CFBundleVersion": BUILD,
            "CFBundleShortVersionString": VER.split("-", 1)[0],
            "CFBundleIdentifier": "io.github.bcm98.xce.preview",
            "CFBundlePackageType": "APPL",
            "CFBundleDevelopmentRegion": "en",
            "CFBundleInfoDictionaryVersion": "6.0",
            "LSMinimumSystemVersion": "14.0",
            "LSApplicationCategoryType": "public.app-category.graphics-design",
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        }
    )
    inputs[BUNDLE + "MacOS/XCE"] = pinned(
        args.launchers / f"launcher-{target}", LAUNCHER[arch]
    )
    info = {
        "source": PUBLIC_URL + "/tree/" + args.commit,
        "version": VER,
        "channel": "unsigned public preview",
        "platform": "macOS-" + arch,
        "minOS": "14.0",
        "runtime": tarname,
        "runtime_sha256": pin,
        "runtime_licenses_archive_sha256": fullpin,
        "python_release": "https://github.com/astral-sh/python-build-standalone/releases/tag/20261215",
        "runtime_trimming": "Includes CPython interpreter, library and standard modules except developer tools, Tk, tests and third-party site-packages. Does not include pip, ensurepip, or Tcl/Tk.",
    }
    inputs[R + "PACKAGING.json"] = (json.dumps(info, indent=2) + "\n").encode()
    return inputs


def audit_raw(inputs, arch):
    seen = set()
    binaries = {}
    for name, b in inputs.items():
        namecheck(name)
        folded = unicodedata.normalize("NFD", name).casefold()
        check(folded not in seen, "duplicate file")
        seen.add(folded)
        m = macho(b, PINS[arch][1], name)
        if m:
            binaries[name] = m
    for name, rec in binaries.items():
        for lib in rec["dependencies"]:
            if lib.startswith("@loader_path/"):
                target = os.path.normpath(
                    os.path.join(os.path.dirname(name), lib[len("@loader_path/") :])
                )
                check(
                    target in inputs
                    or target in {R + "runtime/lib", R + "runtime/bin"}
                    or any(n.startswith(target + "/") for n in inputs),
                    "unknown loader dependency " + target,
                )
    if any(rec["upstream_metadata"] for rec in binaries.values()):
        check(
            not any(
                v.startswith("@rpath/")
                for rec in binaries.values()
                for v in rec["dependencies"]
            ),
            "unresolved @rpath",
        )
    return binaries


def test_contract(launch_test):
    env = dict(
        os.environ,
        PYTHONHOME="/wrong",
        PYTHONPATH="/wrong",
        BROWSER="/wrong",
        __PYVENV_LAUNCHER__="/wrong",
    )
    with tempfile.TemporaryDirectory(prefix="Kiểm XCE + 体验 ") as tmp:
        c = Path(tmp) / BUNDLE
        binary = c / "MacOS/XCE"
        binary.parent.mkdir(parents=True)
        shutil.copy2(launch_test, binary)

        def call():
            return subprocess.run(
                [str(binary), "--injected-arg"],
                check=False,
                env=env,
                cwd="/",
                capture_output=True,
                text=True,
                timeout=8,
            )

        check(call().returncode == 73, "missing prerequisites not rejected")
        py = c / "Resources/runtime/bin/python3.12"
        py.parent.mkdir(parents=True)
        py.symlink_to(sys.executable)
        entry = c / "Resources/app/start.py"
        entry.parent.mkdir(parents=True)
        entry.write_text(
            'import json,os,sys\nprint(json.dumps([sys.argv, os.getcwd(), sys.flags.isolated,sys.flags.dont_write_bytecode,sys.flags.utf8_mode,any(k in os.environ for k in ("PYTHONHOME","PYTHONPATH","BROWSER","__PYVENV_LAUNCHER__"))]))\n'
        )
        p = call()
        check(
            p.returncode == 0
            and json.loads(p.stdout)
            == [[str(entry), "launcher"], str(entry.parent), 1, 1, 1, False],
            "bad launcher contract",
        )


def public_blobs(args):
    """Anchor file names/content to a full Git tree ID previously checked against public HEAD."""

    def git(*cmd):
        return subprocess.check_output(["git", "-C", str(args.repo), *cmd])

    if args.tree:
        check(
            re.fullmatch("[a-f0-9]{40}", args.tree)
            and git("rev-parse", "HEAD^{tree}").decode().strip() == args.tree,
            "unexpected source tree",
        )
        ref = args.tree
    else:
        check(
            git("rev-parse", "HEAD").decode().strip() == args.commit,
            "wrong source checkout",
        )
        ref = args.commit
    blobs = {}
    for row in git("ls-tree", "-rz", ref).decode().split("\0"):
        if not row:
            continue
        meta, name = row.split("\t", 1)
        mode, kind, pin = meta.split()
        namecheck(name)
        check(mode in {"100644", "100755"} and kind == "blob", "invalid source member")
        if name.startswith("distribution/public43/"):
            continue
        blobs[name] = pin
    return blobs


PIP = {
    "arm64": "bae69f0b965e1a602495dba0a76a37007a16adb904cc08664a6326cf52f9d753",
    "x64": "27cdd8a10ffd46add0064be26f9068229aaa7c2138c35654d306495a495bf9ba",
}
HELP = """XCE {version} · macOS 14+ · {arch} · preview only

TIẾNG VIỆT
Đây là bản thử chưa ký Developer ID và chưa được Apple công chứng. Nếu macOS chặn mở,
hãy đợi bản có chữ ký; không tắt bảo vệ hệ thống. Giải nén, kéo XCE.app vào thư mục
Ứng dụng của người dùng và mở khi macOS cho phép. Chỉ dùng trên bản sao dự án.
Xem 4 mẫu không cần tải thêm. Để dựng nhân vật mới, duyệt 5 thư viện Factory trong
Launcher, mở lại XCE sau khi cài và kiểm tra Godot 4.7.2 cùng OpenGL 3.3.
Khép phiên bằng nút Thoát trong Launcher. Ứng dụng không tự nâng cấp.
Để gỡ, đóng ứng dụng rồi bỏ XCE.app vào Thùng rác. Dữ liệu người dùng vẫn được giữ.

ENGLISH
This preview has no Developer ID signature or notarization. Do not disable macOS protections.
If launch is blocked, wait for a signed build. Extract and drag XCE.app to your Applications
folder. Launch if allowed. Work on copies. Browse four examples offline. For new builds,
review the optional Factory libraries, consent and restart, then check Godot 4.7.2 and
OpenGL 3.3. Use Quit in the launcher to end your session. No automatic updates.
Remove XCE.app after quitting to uninstall; your workspace is retained.

简体中文
这是未使用 Developer ID 签名、未经 Apple 公证的测试版本。如果系统阻止打开，请等待签名版本。
请勿关闭系统保护。解压后把 XCE.app 拖入“应用程序”文件夹。系统允许时，打开应用并查看四个离线示例。
请只使用项目副本。如要创建新角色，请先确认 Factory 的五个可选依赖，安装后重新打开程序并检查
Godot 4.7.2 和 OpenGL 3.3。请从启动器中退出。本版本不会自动更新。退出程序后可删除应用，用户数据会保留。

Data: ~/XCE-Public-Workspace (default), optional packages: ~/Library/Application Support/XCE-Public/
Notices: XCE.app/Contents/Resources/app/BINARY-NOTICES.md and Resources/runtime/licenses.
Public source: https://github.com/BCM98/XCE-Engine-Public
"""


def read_core(arch, args):
    lock = pinned(args.deps / ("macOS-" + arch + ".json"), PIP[arch])
    data = json.loads(lock)
    check(
        data["target"] == "macOS-" + arch and len(data["wheels"]) == 11, "lock target"
    )
    core = {}
    packages = []
    for row in data["wheels"]:
        if row["profile"] != "CORE":
            continue
        name = row["file"]
        namecheck(name)
        check("/" not in name, "wheel name")
        z = pinned(args.deps / name, row["sha256"])
        with zipfile.ZipFile(io.BytesIO(z)) as wheel:
            licenses = 0
            for info in wheel.infolist():
                if info.is_dir():
                    continue
                namecheck(info.filename)
                e = "core/" + info.filename
                check(
                    e not in core and not stat.S_ISLNK(info.external_attr >> 16),
                    "bad wheel",
                )
                if "/license" in e.lower():
                    licenses += 1
                core[e] = wheel.read(info)
            check(licenses > 0, "missing wheel license " + name)
        packages.append(name)
    check(len(packages) == 6, "expected six wheels")
    return lock, core


def gitsha(d):
    return hashlib.sha1(b"blob " + str(len(d)).encode() + b"\0" + d).hexdigest()


def read_app(arch, args):
    target = "macOS-" + arch
    src = args.app
    check(src.is_dir() and not src.is_symlink(), "app not ready")
    layers = {}
    for f in sorted(src.rglob("*")):
        check(not f.is_symlink(), "linked")
        if f.is_dir():
            continue
        check(f.is_file() and f.stat().st_nlink == 1, "non-file")
        name = f.relative_to(src).as_posix()
        namecheck(name)
        check(
            not name.lower().endswith(
                (
                    ".pem",
                    ".key",
                    ".pfx",
                    ".env",
                    ".log",
                    ".pyc",
                    ".dmp",
                    ".pth",
                    ".a",
                    ".exe",
                    ".dll",
                    ".whl",
                )
            ),
            "unexpected member " + name,
        )
        check(
            not re.search(
                r"(?i)(^|/)(\.git|factory|runtime|ai|__pycache__|\.DS_Store|cv2|opencv[^/]*|libx26[45][^/]*|[^/]*ffmpeg[^/]*|libavcodec[^/]*)(/|$)",
                name,
            ),
            "excluded " + name,
        )
        b = f.read_bytes()
        if not name.startswith("core/"):
            check(
                not re.search(
                    rb"/workspace/|/home/|/Users/|[A-Za-z]:\\Users\\|-----BEGIN (?:(?:EC|OPENSSH|RSA|DSA|ENCRYPTED) )?PRIVATE KEY-----",
                    b,
                ),
                "local path or secret " + name,
            )
        layers[name] = b
    check(
        sha(layers["manifest.json"]) == args.manifest_sha256, "wrong staged application"
    )
    info = json.loads(layers["manifest.json"])
    check(
        info["channel"] == "preview"
        and info["target"] == target
        and info["version"] == VER
        and info["commit"] == args.commit,
        "not pinned target",
    )
    check(
        set(info["modules"]) == {"CORE", "STUDIO", "SDK"}
        and info["optional"] == ["FACTORY"],
        "unexpected profile",
    )
    check(
        info["files"] == {n: sha(b) for n, b in layers.items() if n != "manifest.json"},
        "inventory mismatch",
    )
    public = public_blobs(args)
    check(len(public) >= 136 and not set(public) - set(layers), "missing public source")
    allowed_edits = {
        "src/xce/cli.py",
        "scripts/flow_g02.py",
        "distribution/launcher42.py",
        "distribution/launcher.html",
        "distribution/start.py",
        "distribution/tools43.py",
        "distribution/locales43.json",
        "distribution/updates43.py",
    }
    edited = {name for name, pin in public.items() if gitsha(layers[name]) != pin}
    check(
        edited.issubset(allowed_edits),
        "unexpected delta " + repr(edited - allowed_edits),
    )
    lock, core = read_core(arch, args)
    key = "distribution/locks/" + target + ".json"
    check(
        lock == layers[key]
        and core == {n: b for n, b in layers.items() if n.startswith("core/")},
        "wrong lock or wheel",
    )
    extra = {
        key,
        "BINARY-NOTICES.md",
        "manifest.json",
        "public_factory.py",
        "public_worker.py",
        "manage.py",
        "start.py",
        "tools43.py",
        "vendor_bootstrap.py",
        "launcher.html",
        "launcher42.py",
        "studio_jobs42.py",
        "reports/FORMULA_REGISTRY.json",
        "reports/catalog/TECHNOLOGY_REGISTRY.json",
        "reports/catalog/DASHBOARD.html",
        "demo/Studio.html",
        "demo/preview3d.html",
        "demo/preview3d.js",
    }
    for name in ("public_worker", "public_factory"):
        check(
            layers[name + ".py"] == (args.overlay / (name[7:] + ".py")).read_bytes(),
            "overlay mismatch " + name,
        )
    for p in ("male", "creature", "real-male", "real-female"):
        sample = "demo/" + p + "/master.glb"
        extra.update([sample, "demo/" + p + "/native.png"])
        receipt = {
            row[66:]: row[:64]
            for row in (args.samples / p / "SHA256SUMS").read_text().splitlines()
        }
        check(
            layers[sample][:4] == b"glTF"
            and sha(layers[sample]) == receipt["master.glb"],
            "wrong master " + p,
        )
        check(
            sha(layers["demo/" + p + "/native.png"]) == receipt["native.png"],
            "wrong preview " + p,
        )
    for row in layers["adapters/web40/modules.sha256"].decode().splitlines():
        digest, name = row.split()
        extra.add("demo/three/" + name)
        check(
            sha(layers["demo/three/" + name]) == digest, "changed three module " + name
        )
    check(
        extra | set(public) | set(core) == set(layers),
        "unrecognized package additions "
        + repr((extra | set(public) | set(core)) ^ set(layers)),
    )
    check(
        b'PUBLISHER_MODULUS = ""' in layers["distribution/updates43.py"]
        and b'PUBLISHER_CERT_SHA256 = ""' in layers["distribution/install43.py"],
        "updater not locked",
    )
    return {R + "app/" + n: b for n, b in layers.items()}


def write_zip(file, inputs):
    with zipfile.ZipFile(file, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(inputs):
            zi = zipfile.ZipInfo(name, (2026, 12, 16, 0, 0, 0))
            zi.create_system = 3
            perm = (
                0o755
                if name in (BUNDLE + "MacOS/XCE", R + "runtime/bin/python3.12")
                or name.endswith((".so", ".dylib"))
                else 0o644
            )
            zi.external_attr = (stat.S_IFREG | perm) << 16
            archive.writestr(
                zi, inputs[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=7
            )


def verify_zip(file, inputs):
    with zipfile.ZipFile(file) as archive:
        check(archive.namelist() == sorted(inputs), "member order")
        for item in archive.infolist():
            b = archive.read(item)
            check(
                b == inputs[item.filename] and stat.S_ISREG(item.external_attr >> 16),
                "ZIP member mismatch",
            )
            if item.filename in (BUNDLE + "MacOS/XCE", R + "runtime/bin/python3.12"):
                check((item.external_attr >> 16) & 0o111 == 0o111, "not executable")
        p = plistlib.loads(archive.read(BUNDLE + "Info.plist"))
        check(
            p["CFBundleExecutable"] == "XCE"
            and p["LSMinimumSystemVersion"] == "14.0"
            and p["CFBundleVersion"] == BUILD
            and p["CFBundleShortVersionString"] == VER.split("-", 1)[0],
            "bad plist",
        )
        check(sha(archive.read(R + "XCE.icns")) == ICON, "bad icon")
    return sha(file.read_bytes())


def build(a, folder, args):
    u = plan_runtime(a, args)
    app = read_app(a, args)
    u.update(app)
    u["START-HERE.txt"] = HELP.format(
        arch={"arm64": "Apple Silicon (arm64)", "x64": "Intel (x86_64)"}[a],
        version=VER,
    ).encode()
    m = audit_raw(u, a)
    u["SHA256SUMS"] = ("".join(f"{sha(u[k])}  {k}\n" for k in sorted(u))).encode()
    file = folder / f"XCE-{VER}-macOS-{a}-Unsigned.zip"
    write_zip(file, u)
    digest = verify_zip(file, u)
    report = {
        "name": file.name,
        "sha256": digest,
        "bytes": file.stat().st_size,
        "file_count": len(u),
        "app_files": len(app),
        "manifest": sha(u[R + "app/manifest.json"]),
        "macho": len(m),
        "cpu": a,
        "minimum": "14.0",
        "architecture_audit": "PASS",
        "core_wheel_identity": "6/6",
        "display_samples": "4/4 hash verified",
        "developer_id": "UNSIGNED",
        "notarization": "NOT RUN",
        "native": "NOT RUN",
        "source_commit": args.commit,
    }
    (folder / (a + ".json")).write_text(json.dumps(report, indent=2) + "\n")
    (folder / (a + "-loader.json")).write_text(json.dumps(m, indent=2) + "\n")
    print(json.dumps(report), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=tuple(PINS), required=True)
    for name in [
        "repo",
        "app",
        "launchers",
        "deps",
        "samples",
        "python-archives",
        "output",
    ]:
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--icon", type=Path, default=HERE.parent / "icons/XCE.icns")
    parser.add_argument("--overlay", type=Path, default=HERE.parent)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--commit", required=True, help="Full public Git commit ID")
    parser.add_argument(
        "--tree",
        help="Only for a verified synthetic checkout: Git tree ID from the same public commit",
    )
    args = parser.parse_args()
    check(re.fullmatch("[a-f0-9]{40}", args.commit), "invalid commit")
    check(re.fullmatch("[a-f0-9]{64}", args.manifest_sha256), "invalid app receipt")
    check(
        not any(
            args.output.resolve().is_relative_to(p.resolve())
            for p in [args.repo, args.app]
        ),
        "output must be outside source and payload",
    )
    args.output.mkdir(mode=0o700)
    build(args.arch, args.output, args)


if __name__ == "__main__":
    main()
