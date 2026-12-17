# SPDX-License-Identifier: Apache-2.0
"""Build public candidates only. Never install, sign, publish, or access a draft."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib import request
import zipfile

HERE = Path(__file__).resolve().parent
COMMIT = "e81dab6f77dae4857da8ad4c3ad06dec0c1e8a06"
TREE = "c319d567ab6c1d2b57cbb2c7dc6bba88994c4422"
THREE = "https://raw.githubusercontent.com/BCM98/AST-Public/2489c613cb99a301d9af2c935c3bd024bde66cf9/vendor/three/"
STAGE = {
    "Windows-x64": "372f9e298a52cca00cc7c5b5f4c5409a9b2a523cf7a11cdf0df6ebe16940a981",
    "macOS-arm64": "739f64106e914cde7d175c7eaf4d6bde5b265dc8297075b02ef69f52439b1def",
    "macOS-x64": "97ac437537abc30903dc051ed21515483feb12a4d938c407b675620512cdc992",
}
FILES = {
    "XCE-4.3.0-preview.4-Windows-x64-Unsigned-Setup.exe": (
        30885734, "222ac855f2a10330a32df0ec530ad3d0e4e053b7222535bf7e20600c2e94fed3"),
    "XCE-4.3.0-preview.4-macOS-arm64-Unsigned.zip": (
        42352098, "75541ec2a246b0ac98e73f7608e76641aeb1562253b47e4b7f631fe26b2c23de"),
    "XCE-4.3.0-preview.4-macOS-x64-Unsigned.zip": (
        42771438, "0cda87ca3948910c1b0415fcec086fb566246f3d903163cc746aea09ac6900e0"),
}
WINDOWS = {
    "python-3.12.10-embed-amd64.zip": "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3",
    "nsis_3.11-1_amd64.deb": "e6eb6ffb70f0df09e95dedb2d2cf55ad3c2679f7c2ae357d0c00cc4c83178690",
    "nsis-common_3.11-1_all.deb": "103a3284c1a5356efa0aba90fdfc391c3cde8e7df8726377cef0f98471584047",
}


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(path):
    require(path.is_file() and not path.is_symlink(), "not a regular file")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Direct(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("unexpected redirect")


def download(url, path, expected, mirror=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if mirror:
        shutil.copyfile(mirror, path)
    else:
        with request.build_opener(Direct).open(url, timeout=90) as src, path.open("xb") as f:
            require(src.geturl() == url and src.status == 200, "download failed")
            while chunk := src.read(1024**2):
                f.write(chunk)
                require(f.tell() < 30 * 1024**2, "dependency size limit")
    require(digest(path) == expected, "dependency hash: " + path.name)


def inputs(src, out, mirror):
    recipe = src/"distribution/public43"
    wheels = {}
    for target in STAGE:
        data = json.loads((recipe/"locks"/(target+".json")).read_bytes())
        for row in data["wheels"]:
            if row["profile"] == "CORE":
                name = row["file"]
                url = row["url"]
                require(Path(name).name == name and url.startswith("https://files.pythonhosted.org/packages/")
                        and url.endswith("/" + name), "unexpected dependency")
                wheels[name] = url, row["sha256"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = []
        for name, (url, pin) in wheels.items():
            tasks.append(pool.submit(download, url, out/"wheels"/name, pin, mirror and mirror/"wheels"/name))
        for name, pin in WINDOWS.items():
            url = ("https://www.python.org/ftp/python/3.12.10/" if name.endswith(".zip")
                   else "https://deb.debian.org/debian/pool/main/n/nsis/") + name
            tasks.append(pool.submit(download, url, out/"win"/name, pin, mirror and mirror/"win"/name))
        for line in (src/"adapters/web40/modules.sha256").read_text().splitlines():
            pin, rel = line.split()
            tasks.append(pool.submit(download, THREE + rel, out/"three"/rel, pin, mirror and mirror/"three"/rel))
        for task in tasks:
            task.result()
    for target in STAGE:
        name = target + ".json"
        shutil.copyfile(recipe/"locks"/name, out/"wheels"/name)
    samples = out/"samples"
    samples.mkdir()
    pins = json.loads((HERE/"fixtures.json").read_bytes())
    require(set(pins) == {"male.zip", "creature.zip", "real-male.zip", "real-female.zip"}, "sample list")
    for name, (size, pin) in pins.items():
        archive = HERE/"fixtures"/name
        require(archive.stat().st_size == size and digest(archive) == pin, "public sample pin")
        folder = samples/Path(name).stem
        folder.mkdir()
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                member = Path(item.filename)
                require(member.parent.as_posix() == folder.name and not item.is_dir()
                        and member.name not in {"", ".", ".."} and item.file_size < 8000000
                        and (member.suffix in (".png", ".json", ".glb") or member.name == "SHA256SUMS"),
                        "unexpected fixture member")
                with (folder/member.name).open("xb") as f:
                    f.write(z.read(item))


def normalize(app, platform):
    # build43_public.py iterates Path.glob, whose order depends on the host filesystem.
    # Reorder *only* the four PNG dictionaries. No values are added or changed.
    path = app/"demo/Studio.html"
    text = path.read_text(encoding="utf-8")
    before, sep, tail = text.partition("const pack=")
    require(sep and tail.startswith("{"), "Studio data marker missing")
    data, off = json.JSONDecoder().raw_decode(tail)
    orders = json.loads((HERE/"image-order.json").read_bytes())
    require(set(orders) == set(data), "profile list mismatch")
    for name, order in orders.items():
        images = data[name]["images"]
        keys = [Path(f).stem for f in order]
        require(set(images) == set(keys) and len(keys) == len(images), "image inventory mismatch")
        data[name]["images"] = {k: images[k] for k in keys}
    path.write_text(before + sep + json.dumps(data).replace("<", "\\u003c") + tail[off:], encoding="utf-8")
    manifest = app/"manifest.json"
    doc = json.loads(manifest.read_bytes())
    doc["files"]["demo/Studio.html"] = digest(path)
    manifest.write_text(json.dumps(doc, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    require(digest(manifest) == STAGE[platform], "staged manifest mismatch: " + platform)
    print("Verified", platform, STAGE[platform], flush=True)


def gate(folder):
    require({p.name for p in folder.iterdir()} == set(FILES), "unexpected candidate")
    for name, (size, sha) in FILES.items():
        file = folder/name
        require(digest(file) == sha and file.stat().st_size == size, "candidate mismatch: " + name)
        print("Verified", name, size, sha, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--mirror", type=Path, help="Pinned local rehearsal inputs only")
    args = parser.parse_args()
    src, out = args.source.resolve(), args.out.resolve()
    mirror = args.mirror.resolve() if args.mirror else None
    require(sys.version_info[:2] == (3, 12) and __debug__ and os.geteuid() != 0, "Linux 3.12 non-root required")
    require(not out.is_relative_to(src), "output must be separate")
    tree = subprocess.check_output(["git", "-C", src, "rev-parse", "HEAD^{tree}"]).decode().strip()
    head = subprocess.check_output(["git", "-C", src, "rev-parse", "HEAD"]).decode().strip()
    require(tree == TREE and (head == COMMIT or mirror), "source mismatch")
    out.mkdir(mode=0o700)
    inputs(src, out, mirror)
    recipe = src/"distribution/public43"
    py = sys.executable
    cmd = [py, "-I", "-B", HERE/"inputs-linux.py", "--source", src, "--runtime-dir", out/"runtime",
           "--launcher-dir", out/"launchers"]
    if mirror:
        cmd.extend(["--mirror", mirror/"mac"])
    subprocess.run(cmd, check=True)
    stage = out/"stage"
    samples, wheels = out/"samples", out/"wheels"
    subprocess.run([py, "-B", recipe/"stage.py", samples, out/"three", wheels, stage,
                    "--commit", COMMIT, "--tree-pin", TREE], check=True)
    for target in STAGE:
        normalize(stage/target, target)
    subprocess.run([py, "-I", "-B", recipe/"windows/build.py", "--app", stage/"Windows-x64",
                    "--source", src, "--commit", COMMIT, "--tree-pin", TREE, "--app-pin", STAGE["Windows-x64"],
                    "--deps", wheels, "--inputs", out/"win", "--icons", recipe/"icons",
                    "--output", out/"Windows-x64"], check=True)
    for arch in ("arm64", "x64"):
        target = "macOS-" + arch
        subprocess.run([py, "-I", "-B", recipe/"macos/build_macos.py", "--repo", src, "--commit", COMMIT,
                        "--tree", TREE, "--arch", arch, "--app", stage/target, "--manifest-sha256", STAGE[target],
                        "--launchers", out/"launchers", "--deps", wheels, "--samples", samples,
                        "--python-archives", out/"runtime", "--output", out/target], check=True)
    dest = out/"qa-only"
    dest.mkdir()
    for target, name in zip(STAGE, FILES, strict=True):
        shutil.copyfile(out/target/name, dest/name)
    gate(dest)


if __name__ == "__main__":
    main()

