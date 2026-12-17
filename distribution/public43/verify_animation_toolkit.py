"""Check animation quality from independently generated XCE CLI build receipts.

This verifies the packaged GLB channels, not merely claims in an edit JSON.
No files are modified. A matching quality gate does not require byte identity.
"""
import argparse
from bisect import bisect_left
import hashlib
import json
import math
from pathlib import Path
import re
import struct


CLIPS = ("Idle", "Bow", "Walk", "Look")
COMPONENTS = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}
PATH_TYPES = {"rotation": "VEC4", "translation": "VEC3", "scale": "VEC3"}
SHA = re.compile(r"[a-f0-9]{64}")
MAX_GLB_BYTES = 96 * 1024 * 1024


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def checksum(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_bytes())


def read_receipt(path):
    raw = path.read_text(encoding="utf8")
    try:
        receipt = json.loads(raw)
    except json.JSONDecodeError:
        # Some shells combine the verified JSON receipt with Godot's stdout diagnostics.
        matches = []
        for line in raw.splitlines():
            if not line.lstrip().startswith("{"):
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and {"glb", "inventory", "master"} <= value.keys():
                matches.append(value)
        require(len(matches) == 1, "expected exactly one XCE build receipt")
        receipt = matches[0]
    require(isinstance(receipt, dict), "expected an XCE build receipt")
    return receipt


def parse_glb(path):
    require(0 < path.stat().st_size <= MAX_GLB_BYTES, "out-of-budget GLB size")
    raw = path.read_bytes()
    require(len(raw) >= 20, "truncated GLB")
    magic, version, length = struct.unpack_from("<4sII", raw)
    require((magic, version, length) == (b"glTF", 2, len(raw)), "GLB header mismatch")
    chunks = {}
    offset = 12
    while offset < len(raw):
        require(offset + 8 <= len(raw), "truncated GLB chunk")
        size, kind = struct.unpack_from("<I4s", raw, offset)
        offset += 8
        require(size % 4 == 0 and offset + size <= len(raw) and kind not in chunks,
                "bad GLB chunk")
        chunks[kind] = memoryview(raw)[offset:offset + size]
        offset += size
    require(list(chunks) == [b"JSON", b"BIN\x00"], "expected one embedded XCE GLB binary")
    return json.loads(bytes(chunks[b"JSON"])), chunks[b"BIN\x00"]


def floats(doc, data, index, kind):
    require(type(index) is int and 0 <= index < len(doc["accessors"]), "invalid accessor index")
    accessor = doc["accessors"][index]
    require(accessor["type"] == kind and accessor["componentType"] == 5126
            and "sparse" not in accessor and not accessor.get("normalized"),
            "expected a dense float animation accessor")
    width = COMPONENTS[kind]
    count = accessor["count"]
    view_index = accessor["bufferView"]
    require(type(view_index) is int and 0 <= view_index < len(doc["bufferViews"]),
            "invalid animation buffer view")
    view = doc["bufferViews"][view_index]
    stride = view.get("byteStride", width * 4)
    relative = accessor.get("byteOffset", 0)
    start = view.get("byteOffset", 0) + relative
    end = start + (count - 1) * stride + width * 4
    require(view.get("buffer") == 0 and 2 <= count <= 100_000 and stride >= width * 4
            and relative >= 0 and start >= 0 and end <= min(len(data), start - relative + view["byteLength"]),
            "animation accessor is outside the GLB buffer")
    values = [struct.unpack_from("<" + "f" * width, data, start + i * stride) for i in range(count)]
    require(all(math.isfinite(value) for row in values for value in row),
            "animation contains non-finite values")
    return values


def distance(path, a, b):
    if path == "rotation":
        # q and -q represent the same orientation. Work in radians rather than tuple error.
        a, b = norm(a), norm(b)
        chord = min(math.dist(a, b), math.dist(a, tuple(-v for v in b)))
        return 4 * math.asin(min(1.0, chord / 2))
    return math.dist(a, b)


def norm(q):
    magnitude = math.sqrt(sum(v * v for v in q))
    require(magnitude > 0, "animation contains a zero quaternion")
    return tuple(v / magnitude for v in q)


def track_sample(path, times, values, phase):
    target = times[0] + phase * (times[-1] - times[0])
    hi = bisect_left(times, target)
    if hi == 0 or hi == len(times):
        return values[0 if hi == 0 else -1]
    lo = hi - 1
    t = (target - times[lo]) / (times[hi] - times[lo])
    a, b = values[lo], values[hi]
    if path == "rotation" and sum(x * y for x, y in zip(a, b)) < 0:
        b = tuple(-z for z in b)
    mixed = tuple(x + t * (y - x) for x, y in zip(a, b))
    return norm(mixed) if path == "rotation" else mixed


def animations(doc, data):
    report, poses = {}, {}
    for animation in doc["animations"]:
        name = animation["name"]
        require(name not in report, "duplicate clip name")
        channels = {}
        frames, seconds = None, None
        gap, changed, exact = {"rotation": 0.0, "translation": 0.0, "scale": 0.0}, 0.0, True
        for channel in animation["channels"]:
            target = channel["target"]
            node, path = target["node"], target["path"]
            require(type(node) is int and 0 <= node < len(doc["nodes"]) and path in PATH_TYPES,
                    "unexpected animation channel")
            key = (doc["nodes"][node]["name"], path)
            require(key not in channels, "duplicate animation channel")
            sampler_idx = channel["sampler"]
            require(type(sampler_idx) is int and 0 <= sampler_idx < len(animation["samplers"]),
                    "invalid animation sampler index")
            sampler = animation["samplers"][sampler_idx]
            require(sampler.get("interpolation", "LINEAR") == "LINEAR",
                    "unexpected XCE animation interpolation")
            times = tuple(t for (t,) in floats(doc, data, sampler["input"], "SCALAR"))
            values = floats(doc, data, sampler["output"], PATH_TYPES[path])
            require(len(times) == len(values) and times[0] == 0
                    and all(a < b for a, b in zip(times, times[1:])),
                    "mismatched or non-monotonic clip timeline")
            timeline = (len(times), times[-1])
            require(frames is None or (frames, seconds) == timeline,
                    "inconsistent animation tracks")
            frames, seconds = timeline
            gap[path] = max(gap[path], distance(path, values[0], values[-1]))
            changed = max(changed, max(distance(path, values[0], value) for value in values))
            exact &= values[0] == values[-1] or (
                path == "rotation" and values[0] == tuple(-v for v in values[-1])
            )
            channels[key] = [track_sample(path, times, values, i / 16) for i in range(17)]
        require(frames is not None and changed > 1e-4, "empty or static XCE clip: " + name)
        report[name] = {
            "channels": len(channels), "frames": frames, "seconds": seconds,
            "exact_endpoints": exact, "seam": gap, "motion_sample": changed,
        }
        poses[name] = channels
    return report, poses


def nested_get(data, path):
    for key in path.split("."):
        data = data[key]
    return data


def authored_contacts(qa, key, tolerance):
    report = nested_get(qa, key)
    require(report["stance_source"] == "authored", "expected authored stance, not a proximity estimate")
    for side in ("L", "R"):
        foot = report["feet"][side]
        drift = foot["max_stance_drift_m"]
        gap = foot["loop_seam_error_m"]
        require(foot["stance_samples"] >= 2 and foot["windows"] and foot["missed_contact_samples"] == 0
                and type(drift) in (float, int) and 0 <= drift <= tolerance
                and 0 <= foot["max_penetration_m"] <= tolerance
                and foot["loop_stance_repeats"] is True
                and type(gap) in (float, int) and 0 <= gap <= tolerance,
                "planted foot failed stance/ground/seam gate: " + side)
    offset = report["root_end_offset_m"]
    require(isinstance(offset, list) and len(offset) == 3
            and all(type(v) in (float, int) and math.isfinite(v) for v in offset)
            and math.hypot(*offset) <= tolerance, "in-place gait root did not close")
    return report


def read_verified(receipt_path, *, expect_bones=None, require_clips=CLIPS, tolerance=1e-5,
                  require_exact=False, expect_params=None, expect_qa=None,
                  max_qa=None, expect_duration=None, expect_frames=None, require_fresh=False,
                  exact_clips=(), stance_report=None, stance_tolerance=0.001):
    receipt = read_receipt(receipt_path)
    require(not require_fresh or receipt.get("steps", {}).get("master") == "EXECUTED",
            "repeat test expected a freshly executed master, not cached/replayed output")
    product = Path(receipt["master"]).resolve(strict=True)
    manifest = product / "SHA256SUMS"
    require(SHA.fullmatch(receipt["inventory"]) and checksum(manifest) == receipt["inventory"],
            "master inventory pin mismatch")
    inventory = {}
    for line in manifest.read_text(encoding="utf8").splitlines():
        digest, name = line.split("  ", 1)
        require(SHA.fullmatch(digest) and not Path(name).is_absolute() and ".." not in Path(name).parts
                and "\\" not in name and ":" not in name and name not in inventory,
                "invalid master inventory member")
        item = product / name
        require(item.is_file() and not item.is_symlink() and item.resolve().is_relative_to(product),
                "unsafe master inventory member")
        require(checksum(item) == digest, "master inventory member SHA-256 mismatch: " + name)
        inventory[name] = digest
    require({"master.glb", "master.json", "engine.json", "qa.json"} <= inventory.keys(),
            "master inventory is incomplete")
    digest = inventory["master.glb"]
    master, engine, qa = (read_json(product / name) for name in ("master.json", "engine.json", "qa.json"))
    require(receipt["glb"] == master["glb"] == engine["file"] == digest, "GLB SHA-256 mismatch")
    doc, binary = parse_glb(product / "master.glb")
    require(len(doc["skins"]) == 1, "expected one skin in the XCE master")
    names = [doc["nodes"][i]["name"] for i in doc["skins"][0]["joints"]]
    require(len(names) == len(set(names)) and set(names) == set(master["skeleton"]) == set(engine["bones"]),
            "GLB and verified Godot skeleton/metadata disagree")
    require(expect_bones is None or len(names) == expect_bones, "bone count does not meet the quality gate")
    report, poses = animations(doc, binary)
    require(set(report) == set(master["motion"]) == set(engine["playback"]) == set(require_clips),
            "expected clip set differs among GLB, master and verified Godot metadata")
    require(set(exact_clips) <= report.keys(), "exact seam requested for an unknown clip")
    for name, clip in report.items():
        require(max(clip["seam"].values()) <= tolerance, "animation seam above tolerance: " + name)
        if require_exact or name in exact_clips:
            require(clip["exact_endpoints"], "animation seam is not exact: " + name)
        require(abs(clip["seconds"] - engine["playback"][name]["seconds"]) <= 1e-5
                and engine["playback"][name]["max_rotation_rad"] > 0.001,
                "Godot clip duration/movement mismatch: " + name)
    for key, value in (expect_params or {}).items():
        require(nested_get(master["parameters"], key) == value, "parameter differs: " + key)
    for key, value in (expect_qa or {}).items():
        require(nested_get(qa, key) == value, "QA value differs: " + key)
    for key, threshold in (max_qa or {}).items():
        measured = nested_get(qa, key)
        require(type(measured) in (int, float) and math.isfinite(measured) and measured <= threshold,
                "QA threshold exceeded: " + key)
    for clip, seconds in (expect_duration or {}).items():
        require(abs(report[clip]["seconds"] - seconds) <= 1e-5, "clip duration differs: " + clip)
    for clip, frames in (expect_frames or {}).items():
        require(report[clip]["frames"] == frames, "clip frame count differs: " + clip)
    contacts = authored_contacts(qa, stance_report, stance_tolerance) if stance_report else None
    return {
        "profile": master["character_id"], "parameters": master["parameters"],
        "bone_count": len(names), "sha256": digest, "inventory_sha256": receipt["inventory"],
        "clips": report, "godot_engine": engine["engine"], "art": master["art"],
        **({"authored_stance": contacts} if contacts is not None else {}),
    }, poses, product


def key_values(items):
    parsed = {}
    for item in items:
        key, separator, value = item.partition("=")
        require(key and separator and key not in parsed, "expected distinct KEY=JSON values")
        parsed[key] = json.loads(value)
    return parsed


def compare_poses(before, after, clip):
    a, b = before[clip], after[clip]
    common = a.keys() & b.keys()
    require(common, "no shared clip channels to compare")
    maximum = max(distance(key[1], x, y) for key in common for x, y in zip(a[key], b[key]))
    return maximum


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("receipt", nargs="+", type=Path)
    cli.add_argument("--bones", type=int)
    cli.add_argument("--clips", nargs="+", default=CLIPS)
    cli.add_argument("--expect-param", action="append", default=[], metavar="KEY=JSON")
    cli.add_argument("--expect-qa", action="append", default=[], metavar="KEY=JSON")
    cli.add_argument("--max-qa", action="append", default=[], metavar="KEY=NUMBER")
    cli.add_argument("--expect-duration", action="append", default=[], metavar="CLIP=SECONDS")
    cli.add_argument("--expect-frames", action="append", default=[], metavar="CLIP=COUNT")
    cli.add_argument("--same-preset", action="store_true", help="require independent stores and the same settings")
    cli.add_argument("--require-profiles", nargs="+", default=[])
    cli.add_argument("--stance-report", metavar="QA_KEY", help="check authored planted feet from QA")
    cli.add_argument("--stance-tolerance", type=float, default=0.001, metavar="METRES")
    cli.add_argument("--seam-tolerance", type=float, default=1e-5, metavar="RAD_OR_METRES")
    cli.add_argument("--exact", action="store_true", help="require numerically exact seam for all clips")
    cli.add_argument("--exact-clip", action="append", default=[], metavar="CLIP",
                     help="require exact seam for a named clip (q and -q equivalent)")
    cli.add_argument("--different-from", type=Path, metavar="BASELINE_RECEIPT")
    cli.add_argument("--changed-clip", default="Walk")
    args = cli.parse_args()
    try:
        require(math.isfinite(args.seam_tolerance) and 0 <= args.seam_tolerance <= 0.1,
                "invalid seam tolerance")
        require(math.isfinite(args.stance_tolerance) and 0 <= args.stance_tolerance <= 0.01,
                "invalid stance tolerance")
        rows = []
        for path in args.receipt:
            rows.append(read_verified(
                path, expect_bones=args.bones, require_clips=args.clips,
                tolerance=args.seam_tolerance, require_exact=args.exact,
                expect_params=key_values(args.expect_param), expect_qa=key_values(args.expect_qa),
                max_qa=key_values(args.max_qa), expect_duration=key_values(args.expect_duration),
                expect_frames=key_values(args.expect_frames), require_fresh=args.same_preset,
                exact_clips=args.exact_clip, stance_report=args.stance_report,
                stance_tolerance=args.stance_tolerance,
            ))
        reports = [report for report, _, _ in rows]
        require(set(args.require_profiles) <= {r["profile"] for r in reports}, "missing requested fixtures")
        result = {"quality": "PASS", "artifacts": reports}
        if args.same_preset:
            paths = [path for _, _, path in rows]
            identities = {(st.st_dev, st.st_ino) for st in ((p / "master.glb").stat() for p in paths)}
            require(len(paths) >= 2 and len(paths) == len(set(paths)) == len(identities),
                    "repeat test requires different generated products, not repeated paths or hard links")
            contracts = [
                (r["profile"], r["parameters"], r["bone_count"], {
                    name: (v["seconds"], v["frames"], v["channels"]) for name, v in r["clips"].items()
                })
                for r in reports
            ]
            require(all(item == contracts[0] for item in contracts), "repeated preset differs")
            result["repeat"] = {"independent_products": len(paths), "quality_gates_equal": True,
                                "glb_byte_identical": len({r["sha256"] for r in reports}) == 1}
        if args.different_from:
            _, baseline, _ = read_verified(args.different_from, require_clips=args.clips,
                                          tolerance=args.seam_tolerance)
            movements = [compare_poses(baseline, poses, args.changed_clip) for _, poses, _ in rows]
            require(all(delta > 1e-4 for delta in movements), "requested setting did not change sampled GLB poses")
            result["measured_change"] = {"clip": args.changed_clip, "max_pose_delta": movements}
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, TypeError, struct.error) as exc:
        cli.exit(2, "Animation quality check failed: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
