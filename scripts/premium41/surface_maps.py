"""Optional PBR inputs for a genuinely UV-authored XCE surface.

ORM (linear byte RGB) follows glTF 2.0: ambient occlusion, roughness, metallic.
Tangents are float32 XYZW with a unit vector and handedness exactly ±1.
No feature values are invented for an existing character that has neither.
"""
import numpy as np

MAX_SIDE = 4096
MAX_VERTICES = 240_000


def validate(mesh):
    orm, tangent, strength = mesh.get("orm_tex"), mesh.get("tangent"), mesh.get("normal_strength")
    if orm is not None:
        if (not isinstance(orm, np.ndarray) or orm.ndim != 3 or orm.shape[2] != 3
                or orm.dtype != np.uint8 or not all(1 <= d <= MAX_SIDE for d in orm.shape[:2])):
            raise ValueError("surface ORM must be linear uint8 RGB up to 4096 by 4096")
    if tangent is not None:
        normals = mesh["normal"]
        if (not isinstance(tangent, np.ndarray) or tangent.dtype != np.float32 or tangent.shape != (len(normals), 4)
                or not np.isfinite(tangent).all() or not np.all(np.abs(tangent[:, 3]) == 1)
                or np.max(np.abs(np.linalg.norm(tangent[:, :3], axis=1) - 1)) > 1e-4
                or np.max(np.abs(np.einsum("ij,ij->i", tangent[:, :3], normals))) > 1e-4):
            raise ValueError("invalid or non-orthogonal glTF tangent basis")
    if strength is not None and (mesh.get("normal_tex") is None or tangent is None
                                 or type(strength) not in (int, float) or not 0 <= strength <= 1):
        raise ValueError("normal strength needs a validated tangent-space normal map")
    return orm, tangent, strength


def tangents_from_uv(position, normals, uv, triangles):
    """Area-weighted tangent fit for already split UV seams; not a MikkTSpace replacement.

    Refuses shared vertices across mirrored charts and invalid or unsupported UVs.
    Artist-baked tangents (e.g. Blender's per-loop MikkTSpace vectors) should be
    kept when exporting a matched, nonprocedural normal map.
    """
    p = np.asarray(position, dtype=float)
    n = np.asarray(normals, dtype=float)
    u = np.asarray(uv, dtype=float)
    i = np.asarray(triangles)
    if (p.ndim != 2 or p.shape[1] != 3 or not 3 <= len(p) <= MAX_VERTICES or n.shape != p.shape
            or u.shape != (len(p), 2) or i.ndim != 2 or i.shape[1] != 3 or not 1 <= len(i) <= 2*MAX_VERTICES
            or i.dtype.kind not in "ui" or i.min() < 0 or i.max() >= len(p)
            or not all(np.isfinite(a).all() for a in (p, n, u))
            or np.max(np.abs(np.linalg.norm(n,axis=1) - 1)) > 1e-4):
        raise ValueError("invalid tangent inputs")
    e1, e2 = p[i[:, 1]] - p[i[:, 0]], p[i[:, 2]] - p[i[:, 0]]
    a, b = u[i[:, 1]] - u[i[:, 0]], u[i[:, 2]] - u[i[:, 0]]
    det = a[:, 0]*b[:, 1] - b[:, 0]*a[:, 1]
    areas = np.linalg.norm(np.cross(e1,e2),axis=1)
    if np.any(np.abs(det) <= 1e-12) or np.any(areas <= 1e-12):
        raise ValueError("degenerate UV or surface triangle")
    multiplier = (areas/det)[:,None]
    t = (e1*b[:,1,None] - e2*a[:,1,None]) * multiplier
    bi = (e2*a[:,0,None] - e1*b[:,0,None]) * multiplier
    vertices = i.reshape(-1)
    orientations = np.repeat(np.sign(det),3)
    low = np.ones(len(p)); high = -np.ones(len(p))
    np.minimum.at(low,vertices,orientations); np.maximum.at(high,vertices,orientations)
    if np.any(low != high):
        raise ValueError("tangent basis requires each vertex used in one oriented UV chart")
    accum = np.zeros_like(p); across = np.zeros_like(p)
    for k in range(3):
        np.add.at(accum, i[:,k], t); np.add.at(across, i[:,k], bi)
    xyz = accum - n*np.einsum("ij,ij->i", n, accum)[:,None]
    lens = np.linalg.norm(xyz, axis=1)
    if np.min(lens) <= 1e-12:
        raise ValueError("ambiguous tangent")
    xyz /= lens[:,None]
    winding = np.einsum("ij,ij->i", np.cross(n,xyz),across)
    # Contributions are area-weighted and carry physical units. A tiny but
    # well-oriented authored eyelid corner must not fail an absolute epsilon.
    # The relative bound still rejects a bitangent parallel to the tangent.
    scale = np.linalg.norm(across,axis=1)
    if np.any(scale <= np.finfo(float).tiny) or np.min(np.abs(winding)/scale) <= 1e-7:
        raise ValueError("ambiguous tangent handedness")
    return np.ascontiguousarray(np.column_stack((xyz,np.sign(winding))),dtype=np.float32)

def split_mirrored_corners(mesh):
    """Separate the few shared vertices where opposite UV orientations meet.

    Positions, normals, UV values, material coverage and triangle ordering are
    unchanged. Only the index of a duplicated corner changes.
    """
    uv = np.asarray(mesh["uv"],dtype=float)
    tri = mesh["triangles"]
    a,b = uv[tri[:,1]]-uv[tri[:,0]], uv[tri[:,2]]-uv[tri[:,0]]
    determinant = a[:,0]*b[:,1]-b[:,0]*a[:,1]
    if np.any(abs(determinant) <= 1e-12):
        raise ValueError("cannot split singular UV tangent charts")
    neg = determinant < 0
    n = len(uv)
    mirrored = np.unique(tri[neg])
    straight = np.unique(tri[~neg])
    both = np.intersect1d(mirrored,straight,assume_unique=True)
    if not len(both):
        return 0
    if len(both) > min(4000,max(16,n//16)) or n+len(both) > MAX_VERTICES:
        raise ValueError("too many shared mirrored UV corners")
    lookup = np.arange(n,dtype=np.uint32)
    lookup[both] = np.arange(n,n+len(both),dtype=np.uint32)
    out = tri.copy()
    out[neg] = lookup[tri[neg]]
    for key in ("position", "normal", "uv", "weights", "joints"):
        values = mesh[key]
        mesh[key] = np.concatenate((values,values[both]),axis=0)
    mesh["triangles"] = out
    return len(both)
