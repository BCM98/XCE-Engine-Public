"""Inspect animation coverage and endpoint closure in local XCE GLB exports.

This is a structural review, not a full glTF validator, renderer, or loop
quality grade. No assets are fetched and no source file is modified.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import struct
import sys


MAX_FILE = 256 * 1024 * 1024
MAX_JSON = 16 * 1024 * 1024
MAX_KEYS = 200_000
MAX_TRACKS = 10_000
TOLERANCE = 1e-4
SIZES = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}
PATH_TYPES = {"translation": "VEC3", "rotation": "VEC4", "scale": "VEC3", "weights": "SCALAR"}


class UnsupportedTrack(ValueError):
    """Legitimate representation outside the offline reviewer's scope."""


def integer(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a non-negative integer")
    return value


def item(sequence, index):
    index = integer(index)
    if not isinstance(sequence, list) or index >= len(sequence):
        raise ValueError("GLB index out of range")
    return sequence[index]


def parse(path):
    with Path(path).open("rb") as f:
        header = f.read(12)
        if len(header) != 12:
            raise ValueError("truncated GLB header")
        magic, version, size = struct.unpack("<4sII", header)
        if (magic, version) != (b"glTF", 2) or not 20 <= size <= MAX_FILE:
            raise ValueError("expected a glTF 2.0 binary file up to 256 MiB")
        payload = f.read(size - 12)
        if len(payload) != size - 12 or f.read(1):
            raise ValueError("GLB size mismatch")
    pos = 0
    data, binary = None, None
    while pos < len(payload):
        if pos + 8 > len(payload):
            raise ValueError("truncated GLB chunk header")
        length, kind = struct.unpack_from("<I4s", payload, pos)
        start, end = pos + 8, pos + 8 + length
        if end > len(payload) or length % 4:
            raise ValueError("invalid GLB chunk bounds")
        if kind == b"JSON":
            if pos or length > MAX_JSON:
                raise ValueError("unexpected GLB JSON chunk")
            data = json.loads(payload[start:end])
        elif kind == b"BIN\x00":
            if data is None or binary is not None:
                raise ValueError("unexpected GLB BIN chunk")
            binary = memoryview(payload)[start:end]
        elif pos == 0:
            raise ValueError("the first GLB chunk must be JSON")
        pos = end
    if not isinstance(data, dict) or data.get("asset", {}).get("version") != "2.0":
        raise ValueError("missing glTF 2.0 asset")
    return data, binary


@dataclass(frozen=True)
class FloatAccessor:
    binary: memoryview
    offset: int
    stride: int
    count: int
    fmt: struct.Struct

    def row(self, index):
        row = self.fmt.unpack_from(self.binary, self.offset + index * self.stride)
        if not all(map(math.isfinite, row)):
            raise ValueError("non-finite animation value")
        return row


def accessor(doc, binary, index, expected_type):
    a = item(doc.get("accessors", []), index)
    if a["type"] != expected_type:
        raise ValueError("unexpected animation accessor shape")
    if a.get("sparse") is not None or "bufferView" not in a:
        raise UnsupportedTrack("sparse or implicit accessor")
    if a["componentType"] != 5126 or a.get("normalized"):
        raise UnsupportedTrack("non-FLOAT animation accessor")
    view = item(doc.get("bufferViews", []), a["bufferView"])
    buffer = item(doc.get("buffers", []), view["buffer"])
    if integer(view["buffer"]) != 0 or binary is None or "uri" in buffer:
        raise UnsupportedTrack("animation data is not in the embedded BIN chunk")
    fmt = struct.Struct("<" + "f" * SIZES[expected_type])
    count = integer(a["count"])
    start = integer(view.get("byteOffset", 0))
    length = integer(view["byteLength"])
    offset = integer(a.get("byteOffset", 0))
    stride = integer(view.get("byteStride", fmt.size))
    if (
        count == 0
        or stride < fmt.size
        or stride % 4
        or (start + offset) % 4
        or start + length > min(integer(buffer["byteLength"]), len(binary))
        or offset + (count - 1) * stride + fmt.size > length
    ):
        raise ValueError("invalid animation accessor bounds")
    return FloatAccessor(binary, start + offset, stride, count, fmt)


def timeline(a, threshold):
    if a.count > MAX_KEYS:
        raise UnsupportedTrack(f"more than {MAX_KEYS} keys in a sampler")
    first = previous = a.row(0)[0]
    if first < 0:
        raise ValueError("negative animation time")
    biggest, gaps = 0.0, 0
    for i in range(1, a.count):
        current = a.row(i)[0]
        gap = current - previous
        if gap <= 0:
            raise ValueError("animation times must increase strictly")
        biggest = max(biggest, gap)
        if threshold is not None and gap > threshold:
            gaps += 1
        previous = current
    report = {"keys": a.count, "first_seconds": first, "last_seconds": previous,
              "max_key_gap_seconds": biggest}
    if threshold is not None:
        report["gaps_over_threshold"] = gaps
    return report


def morph_count(doc, node):
    n = item(doc.get("nodes", []), node)
    mesh = item(doc.get("meshes", []), n["mesh"])
    counts = {len(p.get("targets", [])) for p in mesh["primitives"]}
    if len(counts) != 1 or not next(iter(counts)):
        raise ValueError("inconsistent or missing morph targets")
    count = next(iter(counts))
    if count > 4096:
        raise UnsupportedTrack("too many morph targets for review")
    return count


def compare_endpoints(a, keys, width, interpolation, kind):
    cubic = interpolation == "CUBICSPLINE"
    stride = 3 if cubic else 1
    if a.count != keys * width * stride or (cubic and keys < 2):
        raise ValueError("animation output count does not match input")

    def value(key):
        start = (stride * key + int(cubic)) * width
        return tuple(c for i in range(width) for c in a.row(start + i))

    first, last = value(0), value(keys - 1)
    if kind != "rotation":
        return max(abs(x - y) for x, y in zip(first, last)), "max_component"
    norm_a, norm_b = math.hypot(*first), math.hypot(*last)
    if min(norm_a, norm_b) < 1e-8:
        raise ValueError("zero-length rotation quaternion")
    unit_a = tuple(x / norm_a for x in first)
    unit_b = tuple(x / norm_b for x in last)
    # q and -q encode the same orientation; use the shorter chord.
    chord = min(math.dist(unit_a, unit_b), math.dist(unit_a, tuple(-x for x in unit_b)))
    return 4 * math.asin(min(1, chord / 2)), "radians"


def inspect_glb(path, *, gap_seconds=None):
    if gap_seconds is not None and (not math.isfinite(gap_seconds) or gap_seconds <= 0):
        raise ValueError("gap-seconds must be positive and finite")
    doc, binary = parse(path)
    nodes = doc.get("nodes", [])

    def names(i):
        return item(nodes, i).get("name", f"node_{i}")

    joints, roots = set(), set()
    parents = {child: i for i, n in enumerate(nodes) for child in n.get("children", [])}
    for skin in doc.get("skins", []):
        members = {integer(i) for i in skin["joints"]}
        joints.update(members)
        roots.update(i for i in members if parents.get(i) not in members)
    clips, timelines = [], {}
    total_tracks = 0
    for clip_i, clip in enumerate(doc.get("animations", [])):
        tracks, keyed, seen = [], set(), set()
        for c in clip["channels"]:
            total_tracks += 1
            if total_tracks > MAX_TRACKS:
                raise ValueError("too many animation tracks for review")
            target = c["target"]
            node, kind = target.get("node"), target.get("path")
            sampler = item(clip["samplers"], c["sampler"])
            interp = sampler.get("interpolation", "LINEAR")
            if interp not in {"STEP", "LINEAR", "CUBICSPLINE"}:
                raise ValueError("unknown animation interpolation")
            track = {"node": node, "node_name": names(node) if node is not None else None,
                     "path": kind, "interpolation": interp,
                     "scope": "skin_root" if node in roots else "skin_joint" if node in joints else "scene"}
            if node is not None and kind in PATH_TYPES:
                if (node, kind) in seen:
                    raise ValueError("duplicate animation target")
                seen.add((node, kind))
                if node in joints:
                    keyed.add(node)
            try:
                input_i = integer(sampler["input"])
                if input_i not in timelines:
                    timelines[input_i] = timeline(accessor(doc, binary, input_i, "SCALAR"), gap_seconds)
                track.update(timelines[input_i])
                if node is None or kind not in PATH_TYPES or target.get("extensions"):
                    raise UnsupportedTrack("nonstandard or unspecified animation target")
                output = accessor(doc, binary, sampler["output"], PATH_TYPES[kind])
                delta, unit = compare_endpoints(
                    output, track["keys"], morph_count(doc, node) if kind == "weights" else 1, interp, kind,
                )
                track.update(endpoint_delta=delta, endpoint_delta_unit=unit, endpoint_match=delta <= TOLERANCE)
            except UnsupportedTrack as exc:
                track.update(endpoint_match=None, review_limit=str(exc))
            tracks.append(track)
        duration = max((x.get("last_seconds", 0) for x in tracks), default=0)
        for track in tracks:
            if "first_seconds" in track:
                track["leading_clamp_seconds"] = track["first_seconds"]
                track["trailing_clamp_seconds"] = duration - track["last_seconds"]
        checks = {x["endpoint_match"] for x in tracks}
        if False in checks:
            status = "mismatch"
        elif not tracks or None in checks or duration == 0:
            status = "unverified"
        else:
            status = "endpoints_match"
        clips.append({"index": clip_i, "name": clip.get("name", f"animation_{clip_i}"),
                      "duration_seconds": duration,
                      "duration_complete": all("last_seconds" in x for x in tracks),
                      "keyed_skin_joints": len(keyed),
                      "unkeyed_skin_joints": [{"node": i, "name": names(i)} for i in sorted(joints - keyed)],
                      "loop_status": status, "tracks": tracks})
    return {"file": Path(path).name, "skin_joint_count": len(joints), "animations": clips,
            "gap_threshold_seconds": gap_seconds, "endpoint_tolerance": TOLERANCE,
            "scope": "Checks keyed endpoint poses, not velocity continuity, visual quality, or inherited movement."}


def require_loops(report, names):
    failures = []
    for name in names:
        matching = [x for x in report["animations"] if x["name"] == name]
        if len(matching) != 1:
            failures.append(f"{name}: missing or ambiguous animation name")
        elif matching[0]["loop_status"] != "endpoints_match":
            failures.append(f"{name}: {matching[0]['loop_status']}")
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xce review-animation")
    parser.add_argument("path", type=Path)
    parser.add_argument("--gap-seconds", type=float)
    parser.add_argument("--require-loop", action="append", default=[], metavar="NAME")
    args = parser.parse_args(argv)
    try:
        report = inspect_glb(args.path, gap_seconds=args.gap_seconds)
        failures = require_loops(report, args.require_loop)
        if args.require_loop:
            report["required_loop_failures"] = failures
        print(json.dumps(report, ensure_ascii=True, allow_nan=False))
        return 1 if failures else 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
