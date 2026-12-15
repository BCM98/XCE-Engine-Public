"""Positive wire examples, not production assets or approval records."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from hashlib import sha256
from xce.contracts import MODELS
from xce.core import NORMALIZE


def v(**fields):
    return {"version": "1.0", **fields}


h = sha256(b"synthetic wire contract fixture").hexdigest()
asset = v(
    sha256=h,
    kind="source",
    license="CC0-1.0",
    origin="Synthetic public wire contract",
    category="image",
    revision=1,
    provenance="rendered",
    parents=[],
)
dna = v(
    body_id="b",
    face_id="f",
    hair_id="hair",
    costume_id="c",
    equipment=[],
    skin_tone="#bb8866",
    hair_color="#000000",
    eye_color="#234567",
    material="clay",
    rig="r",
    motion="idle",
    physics="none",
    direction="d",
    lod="near",
    seed=1,
    recipe_version="1.0",
)
direction = v(count=32, size=512)
qa = v(technical="NOT_TESTED", art="ART_REVIEW_REQUIRED", checks={"alpha": False})
examples = {
    "AssetManifest": asset,
    "BodySpec": v(body_id="b", pose="rest", height_cm=160, rig_id="r"),
    "FaceSpec": v(face_id="f", texture_sha256=h, landmarks={"point": [0.2, 0.3]}),
    "HairSpec": v(hair_id="hair", layers=["back"], color="#332211"),
    "CostumeSpec": v(costume_id="c", body_ids=["b"], layers=["base"], mask=h),
    "EquipmentSpec": v(equipment_id="hat", socket="head", rigs=["r"]),
    "RigSpec": v(rig_id="r", parents={"root": None, "neck": "root"}),
    "AnimationSpec": v(clip_id="idle", rig_id="r", fps=24, frames=30),
    "DirectionSpec": direction,
    "MaterialSpec": v(material_id="clay", base_color="#765432", roughness=0.4, metallic=0.0),
    "CharacterDNA": dna,
    "CharacterSpec": v(
        character_id="unit", dna=dna, directions=direction, description="Contract check"
    ),
    "FormulaSpec": NORMALIZE.model_dump(),
    "JobSpec": v(source=h, formula_id="normalize", revision="1.0.0"),
    "QAReport": qa,
    "ExportManifest": v(
        job=h,
        recipe=NORMALIZE.model_dump(),
        inputs=[asset],
        files={"rgba.png": h},
        width=128,
        height=128,
        provenance="rendered",
        qa=qa,
    ),
    "PluginManifest": v(plugin_id="unit", api="1", digest=h, permissions=[], dependencies=[]),
}


@pytest.mark.parametrize("name", sorted(MODELS))
def test_positive(name):
    raw = examples[name]
    obj = MODELS[name].model_validate_json(json.dumps(raw))
    validator = Draft202012Validator(json.loads(Path("schemas", name + ".json").read_text()))
    validator.validate(raw)
    validator.validate(json.loads(obj.model_dump_json()))
