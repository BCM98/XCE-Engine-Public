"""Indexed Y-up surfaces in metres. Bind frames differ by translation only."""

import io
import json
import struct

import numpy as np
from PIL import Image

from .surface_maps import validate as validate_surface_maps


def normalize(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-10)


def grid(steps, sides):
    u, t = np.meshgrid(np.linspace(-np.pi, np.pi, sides + 1), np.linspace(0, 1, steps + 1))
    return u, t


def interpolate(rows, t):
    a = np.array(rows, dtype=float)
    return [np.interp(t, a[:, 0], col) for col in a.T[1:]]


def loft(rows, steps=36, sides=48, pleats=0):
    u, v = grid(steps, sides)
    t = rows[0][0] + (rows[-1][0] - rows[0][0]) * v
    x, z, rx, rz = interpolate(rows, t)
    folds = 1 + pleats * v * (np.cos(22 * u + v) + 0.45 * np.cos(13 * u - v))
    return np.stack([x + rx * np.sin(u) * folds, 1 - t, z + rz * np.cos(u) * folds], axis=2)


def egg(center, radii, steps=20, sides=32):
    u, v = grid(steps, sides)
    phi = 0.002 + v * (np.pi - 0.004)
    return (
        np.array(center)
        + np.stack([np.sin(phi) * np.sin(u), np.cos(phi), np.sin(phi) * np.cos(u)], 2) * radii
    )


def normals(p):
    across = np.roll(p, -1, axis=1) - np.roll(p, 1, axis=1)
    across[:, 0] = across[:, -1] = p[:, 1] - p[:, -2]
    return normalize(np.cross(np.gradient(p, axis=0), across))


class Character:
    def __init__(self, height):
        self.height = height
        self.look = "legacy"
        self.joints = {}
        self.meshes = []
        self.clips = {}
        self.sockets = {}
        self.colliders = []

    def bone(self, name, parent, position):
        if name in self.joints or (parent is not None and parent not in self.joints):
            raise ValueError("bad joint")
        self.joints[name] = (parent, np.float32(position) * self.height)

    def surface(self, name, p, color, binding, texture=None, material="silk", source="generated"):
        if any(m["name"] == name for m in self.meshes) or not np.isfinite(p).all():
            raise ValueError("invalid mesh")
        h, w = p.shape[:2]
        u, v = np.meshgrid(np.linspace(0, 1, w), np.linspace(0, 1, h))
        ids = np.arange(w * h).reshape(h, w)[:-1, :-1].reshape(-1, 1)
        triangles = (ids + np.array([0, w, 1, 1, w, w + 1])).reshape(-1, 3)
        weights = np.zeros((h, w, 4), np.float32)
        joints = np.zeros((h, w, 4), np.uint16)
        if isinstance(binding, str):
            joints[:, :, 0] = list(self.joints).index(binding)
            weights[:, :, 0] = 1
        else:
            # Piecewise weights along a fitted chain, in normalized height units.
            order = [list(self.joints).index(k) for k, _ in binding]
            t = np.interp(1 - p[:, :, 1], [s for _, s in binding], range(len(order)))
            j = t.astype(int)
            joints[:, :, 0] = np.take(order, j)
            joints[:, :, 1] = np.take(order, np.minimum(j + 1, len(order) - 1))
            weights[:, :, 1] = t - j
            weights[:, :, 0] = 1 - weights[:, :, 1]
        self.meshes.append(
            {
                "name": name,
                "material": material,
                "source": source,
                "rgb": np.array(color, dtype=float) / 255,
                "texture": texture,
                "position": np.float32(p.reshape(-1, 3) * self.height),
                "normal": np.float32(normals(p).reshape(-1, 3)),
                "uv": np.float32(np.stack([u, v], 2).reshape(-1, 2)),
                "triangles": triangles.astype("<u4"),
                "joints": joints.reshape(-1, 4),
                "weights": weights.reshape(-1, 4),
            }
        )

    def matrices(self, clip=None, frame=0):
        from scipy.spatial.transform import Rotation

        pose = self.clips[clip]["channels"] if clip else {}
        matrices = {}
        for name, (parent, pos) in self.joints.items():
            r = Rotation.from_quat(pose[name][frame]).as_matrix() if name in pose else np.eye(3)
            m = np.eye(4)
            m[:3, :3] = r
            m[:3, 3] = pos - r @ pos
            if not parent and clip and "root_delta" in self.clips[clip]:
                m[:3, 3] += self.clips[clip]["root_delta"][frame]
            matrices[name] = matrices[parent] @ m if parent else m
        return np.float32(list(matrices.values()))

    def qa(self):
        used = np.zeros(len(self.joints))
        rows = {}
        for m in self.meshes:
            pos = m["position"]
            a, b, c = pos[m["triangles"]].transpose(1, 0, 2)
            area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
            used += np.bincount(
                m["joints"].ravel(), weights=m["weights"].ravel(), minlength=len(used)
            )
            if (
                not all(np.isfinite(m[k]).all() for k in ("weights", "position", "uv", "normal"))
                or np.max(m["joints"]) >= len(self.joints)
                or np.min(m["uv"]) < 0
                or np.max(m["uv"]) > 1
            ):
                raise ValueError("invalid attributes " + m["name"])
            if np.max(np.abs(np.linalg.norm(m["normal"], axis=1) - 1)) > 1e-4:
                raise ValueError("non-unit normals")
            err = float(abs(m["weights"].sum(1) - 1).max())
            if (
                err > 1e-5
                or (m["weights"] < 0).any()
                or not np.isfinite(m["normal"]).all()
                or not (area > 0).all()
            ):
                raise ValueError("bad skin or topology " + m["name"])
            rows[m["name"]] = {
                "vertices": len(pos),
                "triangles": len(area),
                "weight_error": err,
                "min_double_area": float(area.min()),
                "source": m["source"],
                "material": m["material"],
            }
        if (used == 0).any():
            raise ValueError("unused joints " + str(np.array(list(self.joints))[used == 0]))
        return rows


def glb(character, dest, *, static=False):
    """glTF 2.0, preserving exact indexed primitives; static art exports omit all rig data."""
    data = bytearray()
    doc = {
        k: []
        for k in (
            "nodes",
            "meshes",
            "materials",
            "textures",
            "images",
            "accessors",
            "bufferViews",
            "animations",
        )
    }

    def blob(b):
        data.extend(bytes(-len(data) % 4))
        i = len(doc["bufferViews"])
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(b)})
        data.extend(b)
        return i

    def acc(a, kind):
        a = np.ascontiguousarray(a)
        i = len(doc["accessors"])
        item = {
            "bufferView": blob(a.tobytes()),
            "componentType": {"float32": 5126, "uint32": 5125, "uint16": 5123}[a.dtype.name],
            "type": kind,
            "count": len(a),
        }
        if kind in ("SCALAR", "VEC3"):
            item.update(min=np.atleast_1d(a.min(0)).tolist(), max=np.atleast_1d(a.max(0)).tolist())
        doc["accessors"].append(item)
        return i

    ch = character
    ch.qa()
    names = list(ch.joints)
    inv = []
    nodes = doc["nodes"]
    roots = []
    if static:
        if ch.clips or ch.sockets or len(names) != 1:
            raise ValueError("static art export requires an authored one-part coordinate frame, not a posed rig")
        doc.pop("animations")
    else:
        for name, (parent, p) in ch.joints.items():
            d = p.copy()
            if parent:
                d -= ch.joints[parent][1]
                nodes[names.index(parent)].setdefault("children", []).append(len(nodes))
            else:
                roots.append(len(nodes))
            nodes.append({"name": name, "translation": d.tolist()})
            mat = np.eye(4)
            mat[3, :3] = -p
            inv.append(mat)
        doc["skins"] = [
            {
                "joints": list(range(len(names))),
                "inverseBindMatrices": acc(np.float32(inv), "MAT4"),
                "skeleton": roots[0],
            }
        ]
        for key, (bone, offset) in ch.sockets.items():
            nodes[names.index(bone)].setdefault("children", []).append(len(nodes))
            nodes.append({"name": key, "translation": offset})
    shared_normals = {}
    for i, m in enumerate(ch.meshes):
        orm, tangent, strength = validate_surface_maps(m)
        attrs = {
            k: acc(m[n], kind)
            for k, n, kind in [
                ("POSITION", "position", "VEC3"),
                ("NORMAL", "normal", "VEC3"),
                ("TEXCOORD_0", "uv", "VEC2"),
                ("JOINTS_0", "joints", "VEC4"),
                ("WEIGHTS_0", "weights", "VEC4"),
            ]
            if not static or k not in ("JOINTS_0", "WEIGHTS_0")
        }
        if static:
            # Do not create skinned accessors for the Art Master GLB.
            for key in ("JOINTS_0", "WEIGHTS_0"):
                if key in attrs:
                    raise ValueError("static mesh selection included skin attributes")
        if tangent is not None:
            attrs["TANGENT"] = acc(tangent, "VEC4")
        doc["meshes"].append(
            {
                "name": m["name"],
                "primitives": [
                    {
                        "attributes": attrs,
                        "indices": acc(m["triangles"].ravel(), "SCALAR"),
                        "material": i,
                    }
                ],
            }
        )
        roots.append(len(nodes))
        node = {"name": m["name"], "mesh": i}
        if not static:
            node["skin"] = 0
        nodes.append(node)
        gold = m["material"] == "gold"
        mat = {
            "metallicFactor": 0.6 if gold else 0,
            "roughnessFactor": 0.3 if gold else 0.72,
            "baseColorFactor": [*np.power(m["rgb"], 2.2).tolist(), 1],
        }
        if getattr(ch, "look", "legacy") != "legacy":
            mat["roughnessFactor"] = {
                "gold": 0.34,
                "silk": 0.57,
                "skin": 0.58,
                "hair": 0.55,
                "fur": 0.85,
                "eye": 0.18,
            }.get(m["material"], 0.72)
        if m["texture"] is not None:
            buf = io.BytesIO()
            Image.fromarray(m["texture"]).save(buf, format="PNG")
            mat["baseColorTexture"] = {"index": len(doc["textures"])}
            texture = {"source": len(doc["images"])}
            if getattr(ch, "look", "legacy") != "legacy":
                doc.setdefault(
                    "samplers",
                    [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
                )
                texture["sampler"] = 0
            doc["textures"].append(texture)
            doc["images"].append({"bufferView": blob(buf.getvalue()), "mimeType": "image/png"})
        occlusion = None
        if orm is not None:
            buf = io.BytesIO()
            Image.fromarray(orm).save(buf, format="PNG")
            slot = len(doc["textures"])
            doc["textures"].append({"source": len(doc["images"])})
            doc["images"].append({"bufferView": blob(buf.getvalue()), "mimeType": "image/png"})
            mat.update(metallicFactor=1., roughnessFactor=1., metallicRoughnessTexture={"index": slot})
            if np.any(orm[:, :, 0] != 255):
                occlusion = {"index": slot}
        normal = None
        if m.get("normal_tex") is not None:
            tex = m["normal_tex"]
            normal_key = (tex.shape, tex.tobytes())
            if normal_key not in shared_normals:
                buf = io.BytesIO()
                Image.fromarray(tex).save(buf, format="PNG")
                shared_normals[normal_key] = len(doc["textures"])
                doc["textures"].append({"source": len(doc["images"])})
                doc["images"].append({"bufferView": blob(buf.getvalue()), "mimeType": "image/png"})
            scale = strength if strength is not None else 0.17 if m["material"] == "skin" else 0.35
            normal = {"index": shared_normals[normal_key], "scale": scale}
        doc["materials"].append(
            {
                **({"normalTexture": normal} if normal is not None else {}),
                **({"occlusionTexture": occlusion} if occlusion is not None else {}),
                "name": m["name"] + "." + m["material"],
                "doubleSided": True,
                "pbrMetallicRoughness": mat,
            }
        )
    for title, clip in ch.clips.items():
        sampler = []
        channels = []
        time = acc(clip["time"], "SCALAR")
        for k, values in clip["channels"].items():
            channels.append(
                {"sampler": len(sampler), "target": {"node": names.index(k), "path": "rotation"}}
            )
            sampler.append(
                {"input": time, "output": acc(values, "VEC4"), "interpolation": "LINEAR"}
            )
        if "root_delta" in clip:
            channels.append(
                {"sampler": len(sampler), "target": {"node": roots[0], "path": "translation"}}
            )
            values = clip["root_delta"] + ch.joints[names[roots[0]]][1]
            sampler.append(
                {"input": time, "output": acc(values, "VEC3"), "interpolation": "LINEAR"}
            )
        export = {"name": title, "samplers": sampler, "channels": channels}
        if "travel_m" in clip:
            export["extras"] = {"xce_root_motion_m": float(clip["travel_m"])}
        doc["animations"].append(export)
    data.extend(bytes(-len(data) % 4))
    doc.update(
        asset={"version": "2.0", "generator": "XCE 4.1 study"},
        buffers=[{"byteLength": len(data)}],
        scene=0,
        scenes=[{"nodes": roots}],
    )
    if static:
        for key in ("textures", "images"):
            if not doc[key]:
                doc.pop(key)
    header = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
    header += b" " * (-len(header) % 4)
    with dest.open("xb") as f:
        f.write(
            struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + len(data), len(header), b"JSON")
        )
        f.write(header)
        f.write(struct.pack("<I4s", len(data), b"BIN\0"))
        f.write(data)
    return len(data)
