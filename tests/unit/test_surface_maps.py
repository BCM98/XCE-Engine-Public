import io
import json
import struct

import numpy as np
import pytest
from PIL import Image

from premium41.geometry_snapshot import read_character, write_character
from premium41.mesh import Character, glb
from premium41.surface_maps import split_mirrored_corners, tangents_from_uv, validate


def sample(detail=False):
    ch = Character(1.7)
    ch.look = "studio-soft"
    ch.bone("Head", None, [0., 0.9, 0.])
    p = np.array([[-.28,.56,0], [.28,.56,0], [.28,1.22,0], [-.28,1.22,0]],np.float32)
    n = np.tile(np.float32([0,0,1]), (4,1))
    u = np.float32([[0,0],[1,0],[1,1],[0,1]])
    tri = np.array([[0,1,2],[0,2,3]],dtype="<u4")
    weights = np.zeros((4,4),np.float32); weights[:,0] = 1.
    mesh = {
        "name":"FaceTest", "material":"skin", "source":"unit UV surface", "rgb":np.array([.64,.46,.42]),
        "texture":None, "position":p, "normal":n, "uv":u, "triangles":tri,
        "joints":np.zeros((4,4),np.uint16), "weights":weights,
    }
    if detail:
        mesh["orm_tex"] = np.tile(np.uint8([170,94,0]),(12,16,1))
        mesh["normal_tex"] = np.tile(np.uint8([128,128,255]),(12,16,1))
        mesh["tangent"] = tangents_from_uv(p,n,u,tri)
        mesh["normal_strength"] = .24
    ch.meshes.append(mesh)
    return ch


def unpack_glb(path):
    raw=path.read_bytes()
    magic,version,total,size,kind=struct.unpack_from("<4sIIII",raw)
    assert (magic,version,total,kind)==(b"glTF",2,len(raw),0x4E4F534A)
    return json.loads(raw[20:20+size]), raw[28+size:]


def test_new_glb_pbr_data_is_opt_in_and_roundtrips_through_snapshot(tmp_path):
    old=sample()
    dst=tmp_path/"old.glb"; glb(old,dst)
    d0,_=unpack_glb(dst)
    assert "TANGENT" not in d0["meshes"][0]["primitives"][0]["attributes"]
    assert "metallicRoughnessTexture" not in d0["materials"][0]["pbrMetallicRoughness"]
    ch=sample(True)
    write_character(tmp_path,ch)
    restored=read_character(tmp_path)
    assert np.array_equal(restored.meshes[0]["orm_tex"],ch.meshes[0]["orm_tex"])
    assert np.array_equal(restored.meshes[0]["tangent"],ch.meshes[0]["tangent"])
    p=tmp_path/"new.glb"; glb(restored,p); d,b=unpack_glb(p)
    attrs=d["meshes"][0]["primitives"][0]["attributes"]
    t=d["accessors"][attrs["TANGENT"]]
    assert t["type"]=="VEC4" and t["componentType"]==5126 and t["count"]==4
    mat=d["materials"][0]; mr=mat["pbrMetallicRoughness"]
    assert (mr["metallicFactor"],mr["roughnessFactor"])==(1,1)
    idx=mr["metallicRoughnessTexture"]["index"]
    assert mat["occlusionTexture"]["index"]==idx and mat["normalTexture"]["scale"]==.24
    view=d["bufferViews"][d["images"][d["textures"][idx]["source"]]["bufferView"]]
    raw=b[view["byteOffset"]:view["byteOffset"]+view["byteLength"]]
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(raw))),ch.meshes[0]["orm_tex"])


def test_tangent_handedness_and_input_guards():
    m=sample(True).meshes[0]
    p,n,u,tri=(m[k] for k in ("position","normal","uv","triangles"))
    assert np.allclose(m["tangent"],[1,0,0,1])
    mirror=u.copy(); mirror[:,0]=1-mirror[:,0]
    assert np.allclose(tangents_from_uv(p,n,mirror,tri),[-1,0,0,-1])
    with pytest.raises(ValueError,match="degenerate"):
        tangents_from_uv(p,n,np.zeros_like(u),tri)
    with pytest.raises(ValueError,match="ORM"):
        validate({**m,"orm_tex":m["orm_tex"].astype(np.float32)})
    with pytest.raises(ValueError,match="tangent"):
        validate({**m,"tangent":np.ones((4,4),np.float32)})
    with pytest.raises(ValueError,match="normal strength"):
        validate({**m,"tangent":None})


def test_new_map_changes_real_xce_rgb_without_changing_coverage():
    pytest.importorskip("moderngl")
    from premium41.render import View
    def image(detail):
        q=View(sample(detail),size=96,aa=False)
        try:
            return np.asarray(q.shot(96,96))
        finally:
            q.close()
    a,b=image(False),image(True)
    assert np.array_equal(a[:,:,3],b[:,:,3])
    inside=a[:,:,3]>0
    assert inside.any() and np.abs(a[:,:,:3].astype(float)-b[:,:,:3]).max()>10

def test_static_art_glb_has_no_bones_skin_or_clips(tmp_path):
    ch=sample(True)
    out=tmp_path/"art.glb"
    glb(ch,out,static=True)
    d,_=unpack_glb(out)
    p=d["meshes"][0]["primitives"][0]["attributes"]
    assert set(p)=={"POSITION","NORMAL","TEXCOORD_0","TANGENT"}
    assert "skins" not in d and "animations" not in d
    assert d["nodes"]==[{"name":"FaceTest","mesh":0}]
    assert d["scenes"]==[{"nodes":[0]}]
    ch.clips["invalid"]=None
    with pytest.raises(ValueError,match="static art"):
        glb(ch,tmp_path/"not-art.glb",static=True)

def test_mirrored_chart_splits_only_corners_not_actual_surface():
    mesh=sample().meshes[0]
    mesh["uv"][3]=[1,0]  # one UV triangle mirrors; same nondegenerate 3D surface.
    ob=mesh["position"][mesh["triangles"]].tobytes()
    oe=mesh["uv"][mesh["triangles"]].tobytes()
    assert split_mirrored_corners(mesh)==2
    assert mesh["position"][mesh["triangles"]].tobytes()==ob
    assert mesh["uv"][mesh["triangles"]].tobytes()==oe
    assert len(tangents_from_uv(mesh["position"],mesh["normal"],mesh["uv"],mesh["triangles"]))==6
