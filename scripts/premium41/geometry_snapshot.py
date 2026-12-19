"""Bounded data-only Character snapshot for an independently hashed render input."""
import json
import math
import re

import numpy as np

from .mesh import Character
from .surface_maps import validate as validate_surface_maps

MAX_BYTES = 128 * 1024 * 1024
MAX_HEADER = 8 * 1024 * 1024
DTYPES = frozenset(("<f4", "<f8", "<i2", "<i4", "<i8", "<u2", "<u4", "<u8", "|u1", "|i1", "|b1"))
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")


def write_character(folder, character):
    catalog = []
    offset = 0
    with (folder / "arrays.bin").open("xb") as stream:
        def pack(value):
            nonlocal offset
            if isinstance(value, np.ndarray):
                array = np.ascontiguousarray(value, dtype=value.dtype.newbyteorder("<"))
                code = array.dtype.str
                if code not in DTYPES or not 1 <= array.ndim <= 3 or not array.size:
                    raise ValueError("unsupported snapshot array")
                if len(catalog) >= 4096 or offset + array.nbytes > MAX_BYTES:
                    raise ValueError("snapshot too large")
                descriptor = {"offset": offset, "dtype": code, "shape": list(array.shape)}
                index = len(catalog)
                catalog.append(descriptor)
                stream.write(memoryview(array).cast("B"))
                offset += array.nbytes
                return {"$array": index}
            if isinstance(value, np.generic):
                return pack(value.item())
            if isinstance(value, dict):
                return {k: pack(v) for k, v in value.items()}
            if isinstance(value, (tuple, list)):
                return [pack(v) for v in value]
            if value is None or type(value) in (bool, str, int, float):
                return value
            raise ValueError("unsupported snapshot value")

        # Order is significant for joints, draw objects and clips. Never sort these maps.
        state = pack({
            k: getattr(character, k)
            for k in ("height", "look", "joints", "meshes", "clips", "sockets", "colliders")
        })
        header = json.dumps({"version": 1, "arrays": catalog, "state": state},
                            allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(header) > MAX_HEADER:
        raise ValueError("snapshot header too large")
    (folder / "snapshot.json").write_bytes(header)


def read_character(folder):
    header, blob = folder / "snapshot.json", folder / "arrays.bin"
    if not 0 < header.stat().st_size <= MAX_HEADER or not 0 < blob.stat().st_size <= MAX_BYTES:
        raise ValueError("snapshot limits exceeded")
    index = json.loads(header.read_bytes())
    if index["version"] != 1 or not 1 <= len(index["arrays"]) <= 4096:
        raise ValueError("unknown snapshot format")
    data = blob.read_bytes()
    if len(data) > MAX_BYTES:
        raise ValueError("snapshot limits exceeded")
    cursor, arrays = 0, []
    for spec in index["arrays"]:
        code, shape = spec["dtype"], spec["shape"]
        if (
            code not in DTYPES or not isinstance(shape, list) or not 1 <= len(shape) <= 3
            or any(type(n) is not int or not 1 <= n <= 8_000_000 for n in shape)
            or type(spec["offset"]) is not int or spec["offset"] != cursor
        ):
            raise ValueError("invalid snapshot array index")
        dtype, count = np.dtype(code), math.prod(shape)
        nbytes = count * dtype.itemsize
        if cursor + nbytes > len(data):
            raise ValueError("snapshot array outside file")
        array = np.frombuffer(data, dtype=dtype, count=count, offset=cursor).reshape(shape)
        if dtype.kind == "f" and not np.isfinite(array).all():
            raise ValueError("non-finite snapshot array")
        arrays.append(array)
        cursor += nbytes
    if cursor != len(data):
        raise ValueError("trailing snapshot bytes")
    used = set()

    def unpack(value, depth=0):
        if depth > 16:
            raise ValueError("snapshot nesting exceeded")
        if isinstance(value, dict):
            if "$array" in value:
                n = value["$array"]
                if set(value) != {"$array"} or type(n) is not int or not 0 <= n < len(arrays) or n in used:
                    raise ValueError("invalid snapshot array reference")
                used.add(n)
                return arrays[n]
            return {k: unpack(v, depth + 1) for k, v in value.items()}
        if isinstance(value, list):
            return [unpack(v, depth + 1) for v in value]
        if type(value) is float and not math.isfinite(value):
            raise ValueError("non-finite snapshot value")
        return value

    state = unpack(index["state"])
    if len(used) != len(arrays) or set(state) != {
        "height", "look", "joints", "meshes", "clips", "sockets", "colliders"
    }:
        raise ValueError("incomplete snapshot")
    character = Character(state.pop("height"))
    for k, value in state.items():
        setattr(character, k, value)
    validate_character(character)
    return character


def validate_character(ch):
    if not 0 < ch.height < 10 or ch.look not in ("legacy", "studio-soft", "studio-contrast"):
        raise ValueError("invalid snapshot dimensions/look")
    if not 1 <= len(ch.joints) <= 256 or not 1 <= len(ch.meshes) <= 255:
        raise ValueError("snapshot exceeds palette/id bounds")

    def array(value, shape, kind):
        if not isinstance(value, np.ndarray) or value.shape != shape or value.dtype.kind not in kind:
            raise ValueError("invalid snapshot shape or dtype")

    parents = set()
    for name, (parent, position) in ch.joints.items():
        if not IDENTIFIER.fullmatch(name) or (parent is not None and parent not in parents):
            raise ValueError("invalid snapshot joint")
        array(position, (3,), "f")
        parents.add(name)
    if sum(parent is None for parent, _ in ch.joints.values()) != 1:
        raise ValueError("invalid snapshot root count")
    parts = set()
    for mesh in ch.meshes:
        name, material = mesh["name"], mesh["material"]
        if not IDENTIFIER.fullmatch(name) or not IDENTIFIER.fullmatch(material) or name in parts:
            raise ValueError("invalid snapshot mesh/material")
        parts.add(name)
        n = len(mesh["position"])
        if not 3 <= n <= 1_000_000:
            raise ValueError("snapshot vertex limit exceeded")
        for k, width, dtype in (
            ("position", 3, "f"), ("normal", 3, "f"), ("uv", 2, "f"),
            ("joints", 4, "u"), ("weights", 4, "f"),
        ):
            array(mesh[k], (n, width), dtype)
        array(mesh["rgb"], (3,), "f")
        tri = mesh["triangles"]
        array(tri, (len(tri), 3), "u")
        if tri.dtype.str != "<u4" or not len(tri) or int(tri.max()) >= n:
            raise ValueError("invalid snapshot triangles")
        validate_surface_maps(mesh)
        for tex in (mesh["texture"], mesh.get("normal_tex")):
            if tex is not None:
                if not isinstance(tex, np.ndarray) or tex.ndim != 3:
                    raise ValueError("invalid snapshot texture")
                array(tex, (tex.shape[0], tex.shape[1], 3), "u")
                if tex.dtype.str != "|u1" or max(tex.shape[:2]) > 8192:
                    raise ValueError("invalid snapshot texture")
    for name, clip in ch.clips.items():
        if not IDENTIFIER.fullmatch(name):
            raise ValueError("invalid snapshot clip name")
        times = clip["time"]
        n = len(times)
        array(times, (n,), "f")
        if not 2 <= n <= 100_000 or times[0] != 0 or np.any(times[1:] <= times[:-1]):
            raise ValueError("invalid snapshot clip times")
        for joint, values in clip["channels"].items():
            if joint not in ch.joints:
                raise ValueError("unknown snapshot track")
            array(values, (n, 4), "f")
        if "root_delta" in clip:
            array(clip["root_delta"], (n, 3), "f")
