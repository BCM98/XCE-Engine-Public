"""Self-contained handoff for one verified XCE master, not an engine installer."""

import hashlib
import json
import re
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .assets import canonical, digest
from .sdk42 import open_master

ARCHIVE = "XCE-3D-Handoff.zip"
MAX_BYTES = 64 * 1024 * 1024
MEMBERS = {"master.glb", "preview.png", "handoff.json", "README-VI.md"}
GUIDE = """# Bàn giao mô hình XCE
Giải nén vào một thư mục mới. Kiểm tra SHA256SUMS: mã băm của các tệp phải khớp.
So sánh mã băm của chính tệp ZIP với giá trị Launcher/CLI trả về trước khi giải nén.
- Godot 4.7.2: đưa master.glb vào project, mở scene, phát một clip được ghi trong handoff.json.
- Unity 6 URP: cài glTFast tương thích rồi import master.glb. Kiểm tra vật liệu, rig, clip
  ở Play Mode và bản dựng. Đây là hướng dẫn nhập; Unity chưa được xác nhận trên máy này.
- Ảnh PNG chỉ để xem trước. Chuyển động tóc và tà áo là clip tính sẵn, không phải mô phỏng runtime.
- XCE đã kiểm kỹ thuật trong Godot khi dựng. Mẫu vẫn cần duyệt mỹ thuật và quyền sử dụng.
"""


def _written(out, key, raw):
    info = ZipInfo(key)
    info.external_attr = 0o100600 << 16
    out.writestr(info, raw)


def create(master: Path, pin: str, out: Path, source_key: str):
    verified = open_master(master, pin)
    m = verified["master"]
    preview = m["render"]["views"][0].get("beauty", "view-000.png")
    if preview not in {"beauty-front.png", "view-000.png"}:
        raise ValueError("invalid handoff preview")
    assets = {"master.glb": master / "master.glb", "preview.png": master / preview}
    if any(not p.is_file() or p.stat().st_size > MAX_BYTES for p in assets.values()):
        raise ValueError("missing or oversized handoff asset")
    record = {
        "format": "xce-3d-handoff.1",
        "profile": m["character_id"],
        "source_key": source_key,
        "inventory_sha256": pin,
        "glb_sha256": verified["sha256"],
        "art": m["art"],
        "source_license": m["source"]["license"],
        "bones": len(m["skeleton"]),
        "clips": m["motion"],
        "render_look": m["render"].get("look", "legacy"),
        "engines": {"Godot": "VERIFIED_BY_FACTORY", "Unity": "NOT_RUN_IMPORT_GUIDE"},
    }
    with ZipFile(out, "x", compression=ZIP_STORED) as z:
        payload = {
            **{key: p.read_bytes() for key, p in assets.items()},
            "handoff.json": (canonical(record) + "\n").encode("utf8"),
            "README-VI.md": GUIDE.encode("utf8"),
        }
        if hashlib.sha256(payload["master.glb"]).hexdigest() != record["glb_sha256"]:
            raise ValueError("GLB changed during handoff")
        for key, raw in sorted(payload.items()):
            _written(z, key, raw)
        sums = "".join(f"{hashlib.sha256(payload[k]).hexdigest()}  {k}\n" for k in sorted(payload))
        _written(z, "SHA256SUMS", sums.encode("ascii"))
    return verify(out, source_key, pin, record["glb_sha256"])


def verify(path: Path, source_key: str, pin: str, glb: str):
    if any(not re.fullmatch(r"[0-9a-f]{64}", part) for part in (source_key, pin, glb)):
        raise ValueError("invalid handoff links")
    if path.is_symlink() or path.is_junction() or path.stat().st_nlink != 1:
        raise ValueError("linked handoff")
    with ZipFile(path) as z:
        entries = z.infolist()
        if (
            len(entries) != len(MEMBERS) + 1
            or {i.filename for i in entries} != MEMBERS | {"SHA256SUMS"}
            or any(i.compress_type != ZIP_STORED or i.file_size > MAX_BYTES for i in entries)
        ):
            raise ValueError("invalid handoff members")
        actual = {}
        for key in sorted(MEMBERS):
            with z.open(key) as f:
                actual[key] = hashlib.file_digest(f, "sha256").hexdigest()
        record = json.loads(z.read("handoff.json"))
        if (
            z.read("SHA256SUMS") != "".join(f"{h}  {k}\n" for k, h in actual.items()).encode()
            or glb != actual["master.glb"]
            or not isinstance(record, dict)
            or record.get("format") != "xce-3d-handoff.1"
            or record.get("art") != "ART_REVIEW_REQUIRED"
            or record.get("source_key") != source_key
            or record.get("inventory_sha256") != pin
            or record.get("glb_sha256") != glb
        ):
            raise ValueError("unrelated or changed handoff")
    return digest(path)
