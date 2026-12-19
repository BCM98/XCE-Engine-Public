"""Inspect the local proposed female layout bundle, never import it into geometry."""
import argparse
import csv
import hashlib
import io
import json
from math import dist, isclose, isfinite
from pathlib import Path, PurePosixPath
import re
import stat
from zipfile import ZipFile

MAX_ARCHIVE = 64 * 1024 * 1024
MAX_DATA = 2 * 1024 * 1024
STATUS = "proposed_seed_not_scan_not_built"
CSV_SOURCE = "proposed_3d_seed_not_measured"
TARGET_FILES = ("xce_character_parameters.json", "xce_face_landmark_parameters.csv")
ID = re.compile(r"[A-Za-z0-9_-]{1,96}")
AXES = "xyz"
CSV_FIELDS = {"parameter_id", "region", "side", "axis", "default_mm", "min_mm",
              "max_mm", "editable", "anchor_kind", "source"}


def limited(stream, size):
    data = stream.read(size + 1)
    if not 0 < len(data) <= size:
        raise ValueError("reference file exceeds private data bounds")
    return data


def pairs(rows):
    out = {}
    for key, value in rows:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def load_object(data):
    value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=pairs)
    if type(value) is not dict:
        raise ValueError("expected JSON object")
    return value


def number(value):
    if type(value) not in (int, float) or not -5000 <= value <= 5000 or not isfinite(value):
        raise ValueError("reference coordinate not a finite mm value")
    return float(value)


def canon(name):
    return re.sub(r"\s*\(\d+\)(?=\.[^.]+$)", "", name.lower())


def read_pack(zip_path, data_json, data_csv):
    expected = {}
    for i, path in enumerate((data_json, data_csv)):
        if canon(path.name) != TARGET_FILES[i] or path.is_symlink() or not path.is_file():
            raise ValueError("use the two named local standalone reference files")
        with path.open("rb") as f:
            expected[TARGET_FILES[i]] = limited(f, MAX_DATA)
    if zip_path.is_symlink() or not zip_path.is_file() or not 0 < zip_path.stat().st_size <= MAX_ARCHIVE:
        raise ValueError("expected a bounded local reference ZIP")
    observed = {}
    with ZipFile(zip_path) as archive:
        members = archive.infolist()
        if not 0 < len(members) <= 100:
            raise ValueError("invalid ZIP inventory size")
        names = set()
        for item in members:
            path = PurePosixPath(item.filename)
            if item.filename in names or path.is_absolute() or "\\" in item.filename or ":" in item.filename or ".." in path.parts:
                raise ValueError("duplicate or unsafe local ZIP member")
            names.add(item.filename)
            key = canon(path.name)
            if item.is_dir() or key not in expected:
                continue  # Artwork, documentation and scripts are neither read nor extracted.
            if key in observed or stat.S_ISLNK(item.external_attr >> 16) or not 0 < item.file_size <= MAX_DATA:
                raise ValueError("duplicate or unsafe ZIP data member")
            with archive.open(item) as f:
                observed[key] = limited(f, MAX_DATA)
    if observed != expected:
        raise ValueError("ZIP and standalone tables must match byte-for-byte")
    return audit_tables(expected[TARGET_FILES[0]], expected[TARGET_FILES[1]])


def audit_tables(json_bytes, csv_bytes):
    raw = load_object(json_bytes)
    if (raw.get("schema_version") != "1.0.0" or raw.get("profile_id") != "XCE_ORIGINAL_FANTASY_WOMAN_001"
            or raw.get("status") != STATUS):
        raise ValueError("unknown source pack version/profile/status")
    units = raw.get("units")
    if type(units) is not dict or units.get("landmark") != "mm" or units.get("body") != "mm" or units.get("scene") != "m":
        raise ValueError("source pack units do not match this reference")
    raw_points = raw.get("landmarks")
    if type(raw_points) is not list or len(raw_points) != 290:
        raise ValueError("unexpected number of proposed landmarks")
    points = {}
    for p in raw_points:
        if type(p) is not dict:
            raise ValueError("expected landmark object")
        xyz, bounds = p.get("xyz_mm"), p.get("delta_limit_mm")
        ident, region, side, anchor = (p.get(k) for k in ("id", "region", "side", "anchor_kind"))
        if (not all(isinstance(v,str) and ID.fullmatch(v) for v in (ident, region, anchor))
                or side not in {"L", "R", "mid"} or ident in points
                or type(xyz) is not list or len(xyz) != 3 or type(bounds) is not list or len(bounds) != 3):
            raise ValueError("bad or duplicate source landmark")
        p0, limits = tuple(map(number, xyz)), tuple(map(number, bounds))
        if min(limits) < 0:
            raise ValueError("negative landmark limit")
        points[ident] = p0, limits, region, side, anchor
    try:
        csv_data = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"), newline=""), strict=True)
        header = csv_data.fieldnames or []
        if set(header) not in (CSV_FIELDS, CSV_FIELDS | {"index"}) or len(header) != len(set(header)):
            raise ValueError("unexpected CSV header")
        seen, editable = set(), 0
        for row in csv_data:
            key = row["parameter_id"]
            if None in row or any(row[k] is None for k in CSV_FIELDS) or "." not in key:
                raise ValueError("invalid reference CSV row")
            ident, axis = key.rsplit(".",1)
            if key in seen or ident not in points or axis not in tuple(AXES) or row["axis"] != axis:
                raise ValueError("duplicate or unknown reference CSV axis")
            p0, limits, region, side, anchor = points[ident]
            i = AXES.index(axis)
            val = tuple(number(float(row[k])) for k in ("default_mm","min_mm","max_mm"))
            exp = (p0[i], p0[i]-limits[i], p0[i]+limits[i])
            flag = row["editable"].strip().lower()
            if (not all(isclose(a,b,rel_tol=0,abs_tol=1e-9) for a,b in zip(val,exp))
                    or (row["region"],row["side"],row["anchor_kind"]) != (region,side,anchor)
                    or row["source"] != CSV_SOURCE or flag not in ("true","false")
                    or (flag == "true") != (limits[i] > 0)):
                raise ValueError("reference CSV does not match the proposed coordinate model")
            seen.add(key)
            editable += flag == "true"
    except (csv.Error, TypeError) as exc:
        raise ValueError("invalid local reference CSV") from exc
    if seen != {f"{i}.{axis}" for i in points for axis in AXES}:
        raise ValueError("missing reference landmark axes")
    metrics, body = raw.get("facial_measurements"), raw.get("body_measurements")
    if type(metrics) is not list or len(metrics) != 29 or type(body) is not list or len(body) != 36:
        raise ValueError("unexpected reference measurements")
    consumed = set()
    for item in metrics:
        if type(item) is not dict:
            raise ValueError("invalid derived proposed measurement")
        ident, a, b, axes = map(item.get, ("id","landmark_a","landmark_b","axes"))
        if (not isinstance(ident,str) or not ID.fullmatch(ident) or ident in consumed or a not in points or b not in points
                or type(axes) is not list or not axes or len(axes) != len(set(axes)) or not all(x in tuple(AXES) for x in axes)):
            raise ValueError("invalid derived proposed measurement")
        mm = dist([points[a][0][AXES.index(i)] for i in axes], [points[b][0][AXES.index(i)] for i in axes])
        if not isclose(number(item.get("target_mm")),mm,rel_tol=0,abs_tol=1e-6) or number(item.get("tolerance_mm")) < 0:
            raise ValueError("derived proposed measurement disagrees with its seed")
        consumed.add(ident)
    return {
      "schema":"xce.private-reference-audit/1","profile_id":raw["profile_id"],"reference_only":True,
      "landmarks":len(points),"axis_rows":len(seen),"editable_flags_not_controls":editable,
      "derived_proposed_face_measurements":len(metrics),"body_targets_not_applied":len(body),
      "source_frame":{"unit":"mm","x":"left","y":"anterior","z":"superior"},
      "geometry_inputs_applied":0,"external_downloads":0,
      "source_hashes":{"json":hashlib.sha256(json_bytes).hexdigest(),"csv":hashlib.sha256(csv_bytes).hexdigest()},
    }


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("zip",type=Path);p.add_argument("json",type=Path);p.add_argument("csv",type=Path)
    a=p.parse_args()
    try:
        print(json.dumps(read_pack(a.zip,a.json,a.csv),indent=2))
    except (OSError,ValueError,TypeError,KeyError) as exc:
        p.error(str(exc))


if __name__=="__main__":
    main()
