import json
import struct

import pytest

from xce.animation_review import inspect_glb, main, require_loops


def glb(tmp_path, clips):
    doc = {
        "asset": {"version": "2.0"},
        "nodes": [{"name": "Body", "children": [1]}, {"name": "Head"}],
        "skins": [{"joints": [0, 1]}],
        "accessors": [],
        "bufferViews": [],
        "animations": [],
    }
    blob = bytearray()

    def add(rows, shape, component=5126):
        fmt = "f" if component == 5126 else "h"
        start = len(blob)
        for row in rows:
            blob.extend(struct.pack("<" + fmt * len(row), *row))
        doc["bufferViews"].append({"buffer": 0, "byteOffset": start,
                                   "byteLength": len(blob) - start})
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "count": len(rows),
                                 "componentType": component, "type": shape,
                                 **({"normalized": True} if component != 5126 else {})})
        return len(doc["accessors"]) - 1

    for name, raw_tracks in clips:
        clip = {"name": name, "channels": [], "samplers": []}
        for node, kind, times, keys, interp, component in raw_tracks:
            shape = "VEC4" if kind == "rotation" else "VEC3"
            a = add([(t,) for t in times], "SCALAR")
            b = add(keys, shape, component)
            clip["channels"].append({"sampler": len(clip["samplers"]),
                                     "target": {"node": node, "path": kind}})
            clip["samplers"].append({"input": a, "output": b, "interpolation": interp})
        doc["animations"].append(clip)
    doc["buffers"] = [{"byteLength": len(blob)}]
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    blob += b"\x00" * (-len(blob) % 4)
    chunks = struct.pack("<I4s", len(raw), b"JSON") + raw
    chunks += struct.pack("<I4s", len(blob), b"BIN\x00") + blob
    path = tmp_path / "example.glb"
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, len(chunks) + 12) + chunks)
    return path


def test_dense_tracks_and_sign_equivalent_loop(tmp_path):
    track = (1, "rotation", [0.25, 0.75], [(0, 0, 0, 1), (0, 0, 0, -1)], "LINEAR", 5126)
    r = inspect_glb(glb(tmp_path, [("Idle", [track])]), gap_seconds=0.49)
    clip, = r["animations"]
    key, = clip["tracks"]
    assert clip["duration_seconds"] == 0.75
    assert clip["keyed_skin_joints"] == 1
    assert clip["unkeyed_skin_joints"] == [{"node": 0, "name": "Body"}]
    assert key["scope"] == "skin_joint" and key["leading_clamp_seconds"] == 0.25
    assert key["max_key_gap_seconds"] == 0.5 and key["gaps_over_threshold"] == 1
    assert clip["loop_status"] == "endpoints_match"
    assert not require_loops(r, ["Idle"])


def test_cubic_endpoints_exclude_tangents(tmp_path):
    seq = [(12, 0, 0), (1, 2, 3), (7, 0, 0), (6, 0, 0), (1, 2, 3), (9, 0, 0)]
    cubic = (0, "translation", [0, 1], seq, "CUBICSPLINE", 5126)
    clip, = inspect_glb(glb(tmp_path, [("Cubic", [cubic])]))["animations"]
    assert clip["tracks"][0]["scope"] == "skin_root"
    assert clip["tracks"][0]["endpoint_delta"] == 0
    assert clip["loop_status"] == "endpoints_match"


def test_non_loop_and_missing_name_exit_status(tmp_path, capsys):
    bad = (0, "translation", [0, 2], [(0, 0, 0), (1.5, 0, 0)], "STEP", 5126)
    path = glb(tmp_path, [("Walk", [bad])])
    assert main([str(path), "--require-loop", "Walk", "--require-loop", "Run"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["required_loop_failures"] == ["Walk: mismatch", "Run: missing or ambiguous animation name"]
    assert report["animations"][0]["tracks"][0]["endpoint_delta"] == 1.5


def test_unsupported_is_not_a_pass(tmp_path):
    q = (1, "rotation", [0, 1], [(0, 0, 0, 32767), (0, 0, 0, 32767)], "LINEAR", 5122)
    r = inspect_glb(glb(tmp_path, [("Quantized", [q])]))
    clip, = r["animations"]
    assert clip["duration_seconds"] == 1
    assert clip["loop_status"] == "unverified"
    assert "non-FLOAT" in clip["tracks"][0]["review_limit"]
    assert require_loops(r, ["Quantized"])


@pytest.mark.parametrize("times", [[0, 0], [-1, 0], [0, float("inf")]])
def test_bad_time_accessors_are_rejected(tmp_path, times):
    q = (0, "translation", times, [(0, 0, 0), (0, 0, 0)], "LINEAR", 5126)
    with pytest.raises(ValueError):
        inspect_glb(glb(tmp_path, [("Bad", [q])]))


def test_reject_truncation_without_crash(tmp_path, capsys):
    path = tmp_path / "truncated.glb"
    path.write_bytes(b"glTF")
    assert main([str(path)]) == 2
    assert "truncated GLB" in json.loads(capsys.readouterr().err)["error"]
