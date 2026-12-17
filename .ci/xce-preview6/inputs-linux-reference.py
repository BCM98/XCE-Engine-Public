# SPDX-License-Identifier: Apache-2.0
"""Build the exact XCE .3 Mac prerequisites on Linux x86_64 without sudo or caches."""

import argparse
import hashlib
import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from urllib import request
from urllib.parse import quote, urlsplit

TREE = "c319d567ab6c1d2b57cbb2c7dc6bba88994c4422"
RECIPE = {
    "compile.sh": "86b148eff58c866f10cc867719b6573a16bffc12a293c25ef467b849d85ee5b4",
    "launcher.c": "c04487a617ab511fc2224d9bc83bb242968af36d13bcfac4e285eb0385f46dfb",
    "build_macos.py": "29d072c8c6005e88e9f69c70b24f224c19ac7daf282911bf6bd9f0bce68277fd",
}
RUNTIME = {
    "cpython-3.12.16+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz": (
        22_754_654,
        "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255",
    ),
    "cpython-3.12.16+20261215-aarch64-apple-darwin-pgo+lto-full.tar.zst": (
        48_432_148,
        "048c169011966390a1532ff083434b22a8e2fbbf8d70d8a315f4ed1b65152ba2",
    ),
    "cpython-3.12.16+20261215-x86_64-apple-darwin-install_only_stripped.tar.gz": (
        22_298_272,
        "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995",
    ),
    "cpython-3.12.16+20261215-x86_64-apple-darwin-pgo+lto-full.tar.zst": (
        48_080_162,
        "beacaf10cf261413ce75dfd844c1af9569d76c3883b5393df549eb077dfb63e4",
    ),
}
ASTRAL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
)
ZIG_WHEEL = "ziglang-0.14.1-py3-none-manylinux_2_12_x86_64.manylinux2010_x86_64.musllinux_1_1_x86_64.whl"
ZIG_URL = (
    "https://files.pythonhosted.org/packages/9d/ef/494f128ea7ec3345850bbd75d2cb7b987006fb5601c37543e8fa83e5e3d4/"
    + ZIG_WHEEL
)
ZIG_SPEC = (
    83_184_072,
    "6eb9d4d759b292c83810dbee2e9e8e3fbfbf01d864e6e9811bae711fd74e1c2f",
)
ZIG_EXE = (
    164_675_136,
    "9df4f1d2eaa7c6ee7649d0e13853ad40deed5d94e643e9ff2a2bab52ffd9feee",
)
LAUNCHERS = {
    "launcher-aarch64": "1889a026909be895072004d8c2e98b5bdd96a80aea29214bf5fe86493f9661e3",
    "launcher-x86_64": "699bb0db8618cadd28b7b99e7b8a8b61f8ea7e4a1dada9742618885520a87ce9",
}


def gate(ok, msg):
    if not ok:
        raise ValueError(msg)


def file_hash(path):
    gate(path.is_file() and not path.is_symlink(), "expected an ordinary file")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class SafeRedirect(request.HTTPRedirectHandler):
    """No redirect for PyPI. One HTTPS redirect to GitHub's release CDN for Astral."""

    def __init__(self, start):
        self.start, self.target = start, start

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlsplit(newurl)
        gate(
            self.start.startswith(ASTRAL)
            and self.target == self.start
            and req.full_url == self.start
            and u.scheme == "https"
            and u.netloc == "release-assets.githubusercontent.com"
            and not u.fragment
            and re.fullmatch(
                r"/github-production-release-asset(?:-[0-9a-f]{6})?/\d+/[0-9a-f-]{36}",
                u.path,
            )
            is not None,
            "unexpected dependency redirect",
        )
        self.target = newurl
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def obtain(name, url, spec, output, mirror=None):
    size, digest = spec
    if mirror:
        data = mirror / name
        gate(data.is_file() and not data.is_symlink(), "missing or linked mirror input")
        gate(
            data.stat().st_size == size and file_hash(data) == digest,
            "wrong mirror input",
        )
        shutil.copyfile(data, output)
    else:
        redirect = SafeRedirect(url)
        opener = request.build_opener(request.ProxyHandler({}), redirect)
        req = request.Request(
            url,
            headers={
                "User-Agent": "XCE-Public-Preview-QA/1",
                "Accept-Encoding": "identity",
            },
        )
        end = time.monotonic() + 240
        count, sha = 0, hashlib.sha256()
        with opener.open(req, timeout=35) as response, output.open("xb") as out:
            gate(
                response.status == 200 and response.geturl() == redirect.target,
                "bad response",
            )
            gate(
                response.headers.get("Content-Encoding", "identity").lower()
                == "identity",
                "bad encoding",
            )
            length = response.headers.get("Content-Length")
            gate(length is None or length == str(size), "unexpected download length")
            while data := response.read(1 << 20):
                count += len(data)
                gate(count <= size and time.monotonic() < end, "oversize or timed out")
                out.write(data)
                sha.update(data)
            gate(
                count == size and sha.hexdigest() == digest,
                "unexpected dependency SHA-256",
            )
    gate(
        output.stat().st_size == size and file_hash(output) == digest,
        "final SHA-256 mismatch",
    )
    print(f"Verified {name}: {size} bytes {digest}", flush=True)


def verify_source(src):
    git = Path("/usr/bin/git")
    tree = subprocess.check_output(
        [git, "-C", src, "rev-parse", "HEAD^{tree}"], text=True, timeout=15
    ).strip()
    gate(tree == TREE, "unexpected public source tree")
    base = src / "distribution/public43/macos"
    gate(base.resolve() == base, "linked recipe directory")
    for name, expected in RECIPE.items():
        gate(file_hash(base / name) == expected, "modified packaging recipe")
    return base


def extract_zig(wheel, destination):
    size, expected = ZIG_EXE
    total = 0
    seen = set()
    with zipfile.ZipFile(wheel) as z:
        members = z.infolist()
        gate(len(members) == 14690, "unexpected wheel member count")
        for item in members:
            name = item.filename
            if name != "ziglang/zig" and not name.startswith("ziglang/lib/"):
                continue
            mode = item.external_attr >> 16
            parts = name.split("/")
            gate(
                stat.S_ISREG(mode)
                and name not in seen
                and "\\" not in name
                and not any(p in {"", ".", ".."} for p in parts)
                and not item.flag_bits & 1,
                "unexpected wheel member",
            )
            total += item.file_size
            gate(total <= 312_000_000, "unexpected wheel expansion")
            seen.add(name)
            out = destination.joinpath(*parts)
            out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with z.open(item) as source, out.open("xb") as target:
                shutil.copyfileobj(source, target, length=1 << 20)
            gate(out.stat().st_size == item.file_size, "short extraction")
            out.chmod(0o700 if name == "ziglang/zig" else 0o600)

    exe = destination / "ziglang/zig"
    gate(
        exe.stat().st_size == size and file_hash(exe) == expected, "unexpected compiler"
    )
    return exe


def dest(path, sources):
    p = path.absolute().resolve()
    gate(
        p.parent.is_dir() and not p.exists(),
        "use a fresh output in an existing directory",
    )
    gate(p == path.absolute() and not path.is_symlink(), "linked output")
    gate(
        not any(p.is_relative_to(x) for x in sources),
        "output must be outside source and inputs",
    )
    return p


def prepare(args):
    gate(
        platform.system() == "Linux"
        and platform.machine() == "x86_64"
        and os.geteuid() != 0,
        "use an unprivileged Linux x86_64 runner",
    )
    src = args.source.resolve()
    base = verify_source(src)
    mirror = args.mirror.resolve() if args.mirror else None
    sources = {src, mirror} - {None}
    rt, ld = dest(args.runtime_dir, sources), dest(args.launcher_dir, sources)
    gate(
        not (rt.is_relative_to(ld) or ld.is_relative_to(rt)),
        "separate output directories",
    )
    with tempfile.TemporaryDirectory(prefix="xce-inputs-") as folder:
        tmp = Path(folder).resolve()
        for name, spec in RUNTIME.items():
            obtain(name, ASTRAL + quote(name), spec, tmp / name, mirror)
        wheel = tmp / ZIG_WHEEL
        obtain(ZIG_WHEEL, ZIG_URL, ZIG_SPEC, wheel, mirror)
        zig = extract_zig(wheel, tmp / "tool")
        out = tmp / "compiled"
        env = {
            "PATH": "/usr/bin:/bin",
            "TMPDIR": str(tmp),
            "HOME": str(tmp),
            "LANG": "C.UTF-8",
        }
        run = subprocess.run(
            ["/bin/bash", str(base / "compile.sh"), str(zig), str(out)],
            cwd=tmp,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=360,
            check=False,
        )
        gate(run.returncode == 0, "cross-compile or launcher contract checks failed")
        for name, digest in LAUNCHERS.items():
            gate(
                file_hash(out / name) == digest,
                "compiled launcher differs from the tested binary",
            )
        rt.mkdir(mode=0o700)
        ld.mkdir(mode=0o700)
        for name in RUNTIME:
            shutil.copyfile(tmp / name, rt / name)
            gate(file_hash(rt / name) == RUNTIME[name][1], "changed runtime copy")
        for name, digest in LAUNCHERS.items():
            shutil.copyfile(out / name, ld / name)
            (ld / name).chmod(0o700)
            gate(file_hash(ld / name) == digest, "changed launcher copy")
            print(f"Verified {name}: {digest}")
    print(
        "PASS source, CPython media and Mach-O launchers. No native Mac test was run."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--runtime-dir", type=Path, required=True)
    parser.add_argument("--launcher-dir", type=Path, required=True)
    parser.add_argument(
        "--mirror",
        type=Path,
        help="Offline verification only. Every local file is still pinned.",
    )
    args = parser.parse_args()
    try:
        prepare(args)
    except Exception as exc:  # noqa: BLE001 -- don't print redirects or their query strings.
        print(f"FAIL preparing public macOS inputs: {type(exc).__name__}")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()


