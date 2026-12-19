"""Opt-in offline Khronos validation of one self-contained GLB (no install)."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import tarfile
from tempfile import TemporaryDirectory

VERSION = "2.0.0-dev.3.10"
NPM_TARBALL = "https://registry.npmjs.org/gltf-validator/-/gltf-validator-2.0.0-dev.3.10.tgz"
PACKAGE_BYTES = 110015
PACKAGE_SHA256 = "4e03dbdc3bc0d1342afd5d2d7ae341a7e3474502ccb872b02dbbaddaee0fdec6"
MAX_GLB_BYTES = 96 * 1024 * 1024
MAX_JSON_BYTES = 8 * 1024 * 1024
ENTRY_MEMBERS = {"package/index.js": 2829, "package/gltf_validator.dart.js": 307792, "package/package.json": 618}
REPORT_FIELDS = ("numErrors","numWarnings","numInfos","numHints")

# Run only this checked-in entry point; require an exact official archive pin.
# No network or external read callback is provided to the validator. The
# Node permission model narrows local files to a disposable private workspace.
_ENTRY = r"""
const fs = require('node:fs');
const validator = require('./index.js');
if (validator.version() !== process.argv[2]) throw Error('Khronos validator version mismatch');
validator.validateBytes(fs.readFileSync('asset.glb'), {
    format: 'glb', uri: 'asset.glb', maxIssues: 0, writeTimestamp: false,
    externalResourceFunction: () => Promise.reject(Error('external resources disabled')),
}).then(result => {
    const msg = result.issues.messages;
    result.issues.fullMessageCount = msg.length;
    result.issues.severityAndCodeCounts = Object.create(null);
    const samples = [];
    const examples = Object.create(null);
    for (const issue of msg) {
        const key = issue.severity + ':' + issue.code;
        result.issues.severityAndCodeCounts[key] = (result.issues.severityAndCodeCounts[key] || 0) + 1;
        if (!examples[key]) {
            samples.push(issue);
            examples[key] = true;
        }
    }
    result.issues.messages = samples.slice(0, 100);
    result.issues.messagesAreSamples = true;
    process.stdout.write(JSON.stringify(result));
}).catch(() => { process.exitCode = 2; });
"""


def _bounded(path, maximum):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("validator input must be a regular file")
    with path.open("rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError("validator input exceeds its allowed size")
        blob = handle.read(maximum+1)
    if not blob or len(blob) != info.st_size or len(blob) > maximum:
        raise ValueError("validator input size changed or exceeded bound")
    return blob


def _strict_object(rows):
    out = {}
    for k,v in rows:
        if k in out:
            raise ValueError("duplicate GLB JSON key")
        out[k] = v
    return out


def _no_constant(_):
    raise ValueError("non-finite GLB JSON value")


def _glb_bytes(path):
    b = _bounded(Path(path), MAX_GLB_BYTES)
    if len(b)<20 or struct.unpack_from("<4sII",b)!=(b"glTF",2,len(b)):
        raise ValueError("expected GLB v2 binary")
    length, kind = struct.unpack_from("<I4s",b,12)
    if kind!=b"JSON" or not 0 < length <= min(len(b)-20, MAX_JSON_BYTES):
        raise ValueError("invalid GLB JSON chunk")
    try:
        doc = json.loads(b[20:20+length], object_pairs_hook=_strict_object, parse_constant=_no_constant)
    except (UnicodeError, RecursionError) as e:
        raise ValueError("invalid GLB JSON document") from e
    if not isinstance(doc,dict):
        raise ValueError("GLB JSON document must be an object")
    for key in ("images","buffers"):
        rows = doc.get(key,[])
        if not isinstance(rows,list) or any(not isinstance(row,dict) for row in rows):
            raise ValueError("invalid GLB resource list")
        if any("uri" in row for row in rows):
            raise ValueError("standalone validation only accepts binary embedded resources; URI disabled")
    return b


def _pinned_members(package):
    data = _bounded(Path(package), PACKAGE_BYTES)
    if len(data)!=PACKAGE_BYTES or sha256(data).hexdigest()!=PACKAGE_SHA256:
        raise ValueError("Khronos package SHA-256 or byte count does not match the pinned release")
    with tarfile.open(fileobj=BytesIO(data),mode="r:gz") as archive:
        by_name = {m.name: m for m in archive.getmembers()}
        out = {}
        for name, expected_size in ENTRY_MEMBERS.items():
            item = by_name.get(name)
            if item is None or not item.isfile() or item.size!=expected_size:
                raise ValueError("invalid Khronos package entry")
            out[name.removeprefix("package/")] = archive.extractfile(item).read(expected_size+1)
    meta = json.loads(out["package.json"])
    if meta.get("name")!="gltf-validator" or meta.get("version")!=VERSION:
        raise ValueError("invalid Khronos package metadata")
    return out


def _node(node):
    p = Path(node) if node else shutil.which("node")
    if not p:
        raise ValueError("trusted Node.js 22 or newer is required; this check does not install it")
    p = Path(p).resolve(strict=True)
    # No NODE_OPTIONS, NODE_PATH, HTTP proxies, or preload settings are inherited.
    safe_env = {k:os.environ[k] for k in ("SystemRoot","WINDIR") if k in os.environ}
    result = subprocess.run([str(p),"--version"],check=True,capture_output=True,text=True,
                            timeout=6,env=safe_env)
    version = result.stdout.strip()
    if not version.startswith("v") or not version[1:].split(".")[0].isdigit() or int(version[1:].split(".")[0])<22:
        raise ValueError("trusted Node.js 22 or newer is required")
    return p,version,safe_env


def validate_glb(glb, package, *, node=None):
    """Read a GLB and exact local npm archive; return deterministic issue receipt."""
    membership = _pinned_members(package)
    blob = _glb_bytes(glb)
    node_path,node_ver,env = _node(node)
    with TemporaryDirectory(prefix="xce-khronos-validator-") as work:
        root = Path(work).resolve()
        for name,data in membership.items():
            (root/name).write_bytes(data)
        (root/"audit.cjs").write_text(_ENTRY,encoding="utf-8")
        (root/"asset.glb").write_bytes(blob)
        sub = subprocess.run([str(node_path),"--max-old-space-size=768","--permission",f"--allow-fs-read={root}",
                              "audit.cjs",VERSION],cwd=root,env=env,
                             timeout=30,capture_output=True,check=False)
    if sub.returncode != 0 or len(sub.stdout)>4*1024*1024:
        raise ValueError("offline Khronos validator did not return a bounded report")
    report = json.loads(sub.stdout)
    issues = report.get("issues") if isinstance(report,dict) else None
    if not isinstance(issues,dict) or report.get("validatorVersion")!=VERSION or any(
        type(issues.get(k)) is not int or issues[k]<0 for k in REPORT_FIELDS
    ):
        raise ValueError("offline Khronos report invalid or wrong version")
    group = issues.get("severityAndCodeCounts")
    if not isinstance(group,dict) or issues.get("fullMessageCount")!=sum(issues[k] for k in REPORT_FIELDS):
        raise ValueError("Khronos report issue counts inconsistent")
    return {
        "schema":"xce.khronos-glb-validation/1",
        "asset_sha256":sha256(blob).hexdigest(),
        "validator_version":VERSION,"package_sha256":PACKAGE_SHA256,"node_version":node_ver,
        "ok":issues["numErrors"]==0 and not issues.get("truncated",False),
        "scope":"offline file-format validity only; not engine playback, topology quality or visual acceptance",
        "report":report,
    }


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb",type=Path)
    parser.add_argument("--khronos-package",type=Path,required=True)
    parser.add_argument("--node",type=Path,help="local trusted Node executable; defaults to Node on PATH")
    a = parser.parse_args(args)
    try:
        report = validate_glb(a.glb,a.khronos_package,node=a.node)
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        print(json.dumps({"status":"NOT_VALIDATED","reason":str(e)},ensure_ascii=False))
        return 2
    print(json.dumps(report,ensure_ascii=False,allow_nan=False))
    return 0 if report["ok"] else 1


if __name__=="__main__":
    raise SystemExit(main())
