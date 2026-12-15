"""Local reference-sheet intake. Sealed source archive and separate, opt-in diagnostics."""

import argparse
import hashlib
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image
from reference import ROOT, RULES, dump, source_image

from xce.assets import digest

CFG = json.loads((ROOT / "recipes/reference-sheets-v3.json").read_text())
ROLES = ("portrait", "figure")


def external(path):
    path = path.resolve()
    if path.is_relative_to(ROOT) or any(
        (p / ".git").is_file() or (p / ".git" / "HEAD").is_file() for p in path.parents
    ):
        raise ValueError("use a private directory outside any checkout")
    if path.exists():
        raise FileExistsError(path)
    return path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def register(files, dest, origin, grant, count):
    dest = external(dest)
    if not origin.strip() or len(origin) > 160 or not 1 <= count <= CFG["max_panels"]:
        raise ValueError("origin and expected panel count required")
    if grant not in ("archive_only", "internal_analysis"):
        raise ValueError("unsupported scope")
    entries = {}
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "sources.zip"
        with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_STORED) as z:
            for role, file in files.items():
                if (
                    role not in ROLES
                    or file.is_symlink()
                    or not file.is_file()
                    or file.stat().st_size > CFG["max_sheet_bytes"]
                ):
                    raise ValueError("invalid source")
                raw = file.read_bytes()
                if not 0 < len(raw) <= CFG["max_sheet_bytes"]:
                    raise ValueError("source size")
                entries[role] = {"sha256": sha(raw), "bytes": len(raw), "count": count}
                z.writestr(role + ".bin", raw)
            meta = {"version": 1, "origin": origin, "grant": grant, "sources": entries}
            z.writestr("receipt.json", json.dumps(meta).encode())
        verify(path)
        path.chmod(0o400)
        os.link(path, dest)
    return digest(dest)


def verify(path):
    if path.is_symlink() or path.stat().st_size > 2 * CFG["max_sheet_bytes"] + 65536:
        raise ValueError("invalid package")
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if (
            len(names) != len(set(names))
            or "receipt.json" not in names
            or z.getinfo("receipt.json").file_size > 8192
        ):
            raise ValueError("invalid inventory")
        meta = json.loads(z.read("receipt.json"))
        entries = meta["sources"]
        if (
            meta["version"] != 1
            or not isinstance(entries, dict)
            or not entries
            or set(entries) - set(ROLES)
            or set(names) != {"receipt.json", *(k + ".bin" for k in entries)}
            or not isinstance(meta["origin"], str)
            or not meta["origin"].strip()
            or len(meta["origin"]) > 160
            or meta["grant"] not in ("archive_only", "internal_analysis")
        ):
            raise ValueError("invalid receipt")
        blobs = {}
        for role, item in entries.items():
            name = role + ".bin"
            if (
                not 0 < z.getinfo(name).file_size <= CFG["max_sheet_bytes"]
                or type(item["count"]) is not int
                or not 1 <= item["count"] <= CFG["max_panels"]
            ):
                raise ValueError("invalid size or panel count")
            raw = z.read(name)
            if len(raw) != item["bytes"] or sha(raw) != item["sha256"]:
                raise ValueError("changed original")
            blobs[role] = raw
    return meta, blobs


def layout(im, count):
    """Detect narrow light separators; never fall back to equally spaced guessed crops."""
    w, h = im.size
    if (
        not 1 <= count <= CFG["max_panels"]
        or w < count * CFG["min_panel_width"]
        or h < CFG["min_height"]
    ):
        raise ValueError("insufficient resolution")
    if count == 1:
        return [(0, w)], []
    # Sample at most 512 rows, retaining native horizontal coordinates.
    data = np.asarray(im)[:: max(1, (h + 511) // 512)]
    rgb = data[:, :, :3]
    lo = rgb.min(axis=2)
    bright = (
        (lo >= CFG["separator_min_gray"])
        & (rgb.max(axis=2) - lo <= CFG["separator_max_chroma"])
        & (data[:, :, 3] > 240)
    )
    coverage = bright.mean(axis=0)
    runs = np.flatnonzero(
        np.diff(np.r_[False, coverage >= CFG["separator_row_fraction"], False])
    ).reshape(-1, 2)
    seams = []
    for a, b in runs.tolist():
        margin = max(4, round(w / count * 0.05))
        if (
            a < margin
            or b + margin > w
            or b - a > max(3, w / count * CFG["separator_max_width_fraction"])
        ):
            continue
        center = lo[:, a:b].astype(float).mean(1)
        contrast = min(
            float(np.median(center - band.mean(1)))
            for band in (lo[:, a - margin : a], lo[:, b : b + margin])
        )
        if contrast >= CFG["separator_contrast"]:
            seams.append(
                {"range": [a, b], "row_support": float(coverage[a:b].min()), "contrast": contrast}
            )
    if len(seams) != count - 1:
        raise ValueError("ambiguous separators")
    bounds = list(
        zip([0] + [v["range"][1] for v in seams], [v["range"][0] for v in seams] + [w], strict=True)
    )
    if any(
        not max(CFG["min_panel_width"], CFG["min_width_ratio"] * w / count)
        <= b - a
        <= CFG["max_width_ratio"] * w / count
        for a, b in bounds
    ):
        raise ValueError("inconsistent column widths")
    return bounds, seams


def silhouette(root):
    # Sampling the outside of the dressed figure is not body reconstruction.
    with Image.open(root / "background-full.png") as layer:
        foreground = np.array(layer) < 128
    ys, xs = np.nonzero(foreground)
    if not len(xs):
        return None
    top = int(ys.min())
    height = int(ys.max()) - top + 1
    widths = []
    for pct in range(10, 100, 10):
        row = top + round((height - 1) * pct / 100)
        cols = np.flatnonzero(foreground[row])
        widths.append(
            {
                "height_pct": pct,
                "width_over_height": float((cols[-1] - cols[0] + 1) / height)
                if len(cols)
                else None,
            }
        )
    return {
        "height_px": height,
        "touches_border": bool(foreground[[0, -1]].any() or foreground[:, [0, -1]].any()),
        "outer_widths": widths,
    }


def review_anchor(sheets):
    # Do not register, merge or reuse full-body pixels as a face texture.
    candidates = []
    for p in sheets.get("portrait", {}).get("panels", []):
        info = p.get("diagnostics", {})
        if info.get("frontal_review") == "REVIEW_REQUIRED":
            g = info["geometry"]
            candidates.append(
                (abs(g["nose_lateral_offset_over_span"]), -g["eye_span_px"], p["file"])
            )
    return min(candidates)[2] if candidates else None


def diagnostics(folder, im, role):
    from precision22 import run

    report = run(folder, im, im.with_suffix(""), "owner-declared internal analysis only")
    root = im.with_suffix("")
    with Image.open(im) as source:
        rgb = np.array(source.convert("RGB"))
    parts = {}
    for part in ["face", "hair", "cloth", "skin"]:
        with Image.open(root / (part + "-full.png")) as mask:
            alpha = np.array(mask)
            bbox = mask.getbbox()
        core = alpha >= 224
        score = report["parts"][part]["mean_confidence"]
        parts[part] = {
            "bbox_xyxy": bbox,
            "high_alpha_pixels": int(core.sum()),
            "coarse_score": score,
            "observed_srgb_median": np.median(rgb[core], axis=0).tolist()
            if core.sum() >= 64
            else None,
            "state": "UNKNOWN"
            if score is None or score < 0.6 or core.sum() < 64
            else "REVIEW_REQUIRED",
        }
    metrics = json.loads((root / "face-landmarks.json").read_text())["measurements"]
    issues = []
    if not metrics:
        issues.append("missing_landmarks")
    else:
        if metrics["eye_span_px"] < RULES["min_eye_span_px"]:
            issues.append("small_eye_span")
        if abs(metrics["nose_lateral_offset_over_span"]) > RULES["max_nose_offset"]:
            issues.append("oblique_projection")
    frontal_blocked = bool(issues) or parts["face"]["state"] == "UNKNOWN"
    for k in ["face", "hair"] if role == "portrait" else ["face", "hair", "cloth"]:
        if parts[k]["state"] == "UNKNOWN":
            issues.append(k + "_uncertain")
    return {
        "parts": parts,
        "geometry": metrics,
        "issues": issues,
        "frontal_review": "BLOCKED" if frontal_blocked else "REVIEW_REQUIRED",
        "dressed_silhouette": silhouette(root) if role == "figure" else None,
        "unknown_pixels": report["evidence"]["unknown_pixels"],
    }


def analyze(path, dest, expected, models=None):
    dest = external(dest)
    if digest(path) != expected:
        raise ValueError("package digest mismatch")
    meta, blobs = verify(path)
    if meta["grant"] != "internal_analysis":
        raise PermissionError("archive only")
    start = time.perf_counter()
    sheets = {}
    seen = set()
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "study"
        stage.mkdir(mode=0o700)
        for role, raw in blobs.items():
            image = source_image(raw)
            source = meta["sources"][role]
            row = sheets[role] = {"normalized_size": image.size, "panels": []}
            try:
                cuts, row["separators"] = layout(image, source["count"])
            except ValueError as exc:
                row.update(state="BLOCKED", reason=str(exc))
                continue
            row["state"] = "REVIEW_REQUIRED"
            for i, (a, b) in enumerate(cuts):
                crop = image.crop((a, 0, b, image.height))
                file = stage / f"{role}-{i + 1:02d}.png"
                crop.save(file)
                with Image.open(file) as decoded:
                    if decoded.tobytes() != crop.tobytes():
                        raise ValueError("changed crop")
                key = (crop.size, sha(crop.tobytes()))
                panel = {
                    "file": file.name,
                    "region_xyxy": [a, 0, b, image.height],
                    "sha256": digest(file),
                    "angle_deg": None,
                    "duplicate": key in seen,
                }
                if models and key not in seen:
                    try:
                        panel["diagnostics"] = diagnostics(models, file, role)
                    except ValueError as exc:
                        if str(exc) not in ("empty or misaligned source", "off-frame ROI"):
                            raise
                        panel["diagnostics"] = {"frontal_review": "BLOCKED", "issues": [str(exc)]}
                seen.add(key)
                row["panels"].append(panel)
        report = {
            "recipe": CFG,
            "package_sha256": expected,
            "declared": meta,
            "sheets": sheets,
            "portrait_review_candidate": review_anchor(sheets),
            "fusion": "BLOCKED",
            "unobserved": "UNKNOWN",
            "technical": "BLOCKED"
            if any(s["state"] == "BLOCKED" for s in sheets.values())
            else "REVIEW_REQUIRED",
            "analysis": "V2.2 offline ROI" if models else "layout only",
            "art": CFG["review"],
            "seconds": time.perf_counter() - start,
            "files": {
                p.relative_to(stage).as_posix(): digest(p)
                for p in sorted(stage.rglob("*"))
                if p.is_file()
            },
        }
        dump(stage / "study.json", report)
        if digest(path) != expected:
            raise ValueError("changed package")
        os.rename(stage, dest)
        return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    seal = sub.add_parser("seal")
    seal.add_argument("archive", type=Path)
    for role in ROLES:
        seal.add_argument("--" + role, type=Path)
    seal.add_argument("--origin", required=True)
    seal.add_argument(
        "--grant", choices=["archive_only", "internal_analysis"], default="archive_only"
    )
    seal.add_argument("--count", type=int, required=True)
    study = sub.add_parser("study")
    study.add_argument("archive", type=Path)
    study.add_argument("dest", type=Path)
    study.add_argument("--sha256", required=True)
    study.add_argument("--models", type=Path)
    a = p.parse_args()
    if a.action == "seal":
        print(
            register(
                {k: getattr(a, k) for k in ROLES if getattr(a, k)},
                a.archive,
                a.origin,
                a.grant,
                a.count,
            )
        )
    else:
        result = analyze(a.archive, a.dest, a.sha256, a.models)
        print(result["technical"], result["art"])
        if result["technical"] == "BLOCKED":
            raise SystemExit(2)


if __name__ == "__main__":
    main()
