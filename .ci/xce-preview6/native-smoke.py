from pathlib import Path
import hashlib
import json
import os
import platform
import re
import runpy
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ARCHES={"arm64":"arm64","x64":"x86_64"}
VER="4.3.0-preview.6"

def main():
    if len(sys.argv)!=4:
        raise SystemExit("native-smoke.py LOCK_JSON ARCH ARCHIVE")
    lock,arch,archive=Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3])
    spec=json.loads(lock.read_bytes())
    assert arch in ARCHES and spec["version"]==VER
    assert all(re.fullmatch(r"[0-9a-f]{40}",spec[x]) for x in ("commit","tree"))
    assert set(spec["samples"])=={"male","creature","real-female","real-male"}
    assert all(re.fullmatch(r"[0-9a-f]{64}",x) for x in spec["samples"].values())
    assert set(spec["media"])==set(ARCHES)
    p=spec["media"][arch]
    assert p["name"]==archive.name==f"XCE-{VER}-macOS-{arch}-Unsigned.zip"
    assert type(p["bytes"]) is int and 1<=p["bytes"]<=200_000_000
    assert type(p["file_count"]) is int and 1<=p["file_count"]<=3_000
    assert all(re.fullmatch(r"[0-9a-f]{64}",p[x]) for x in ("sha256","manifest"))
    assert archive.is_file() and not archive.is_symlink() and archive.stat().st_size==p["bytes"]
    with archive.open("rb") as f:
        assert hashlib.file_digest(f,"sha256").hexdigest()==p["sha256"]
    assert platform.system()=="Darwin" and platform.machine()==ARCHES[arch], "not real target host"
    # Historical QA stays explicit about unsigned Gatekeeper/paint/GPU limits.
    source=(HERE/"qa_macos.py").read_text()
    assert source.count("len(rows) == 1135")==1
    source=source.replace("len(rows) == 1135","len(rows) == FILE_COUNT")
    namespace={"__name__":"native_xce_qa","__file__":str(HERE/"qa_macos.py")}
    exec(compile(source,namespace["__file__"],"exec"),namespace)
    namespace.update(COMMIT=spec["commit"],FILE_COUNT=p["file_count"],SAMPLES=spec["samples"],
                     MEDIA={arch:(p["bytes"],p["sha256"],p["manifest"],ARCHES[arch])})
    sys.argv=[namespace["__file__"],str(archive),arch]
    try:
        namespace["main"]()
    except Exception as exc:
        # The loopback URL contains a capability. Report only safe step/type, never its content.
        raise SystemExit(f"NATIVE SMOKE FAILED: {namespace.get('STAGE','input')} ({type(exc).__name__})") from None
    subprocess.run([sys.executable,"-I","-B",str(HERE/"qa_interactive_macos.py"),
                    "--product","XCE","--arch",arch,"--archive",str(archive),
                    "--bytes",str(p["bytes"]),"--sha256",p["sha256"],
                    "--disposable-gui-session","--rounds-authorized","2"],check=True,timeout=300)

if __name__=="__main__":
    main()

