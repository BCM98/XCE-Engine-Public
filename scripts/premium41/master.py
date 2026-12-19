"""Versioned development master and bounded CPU render plan."""

import json
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from xce.animation_preset import AnimationPreset
from xce.assets import digest, fingerprint
from xce.contracts import ID, CharacterSpec, Hash

from .face_reference import FaceReferenceChoice
from .proportion_config import ProportionRecipe

ROOT = Path(__file__).resolve().parents[2]
RECIPE = json.loads((ROOT / "recipes/production41.json").read_text())
RigBoneTier = Literal[20, 56, 64, 96, 128, 192, 256]
RIG_BONE_TIERS = get_args(RigBoneTier)
IdentityPreset = Literal["jade-scholar-v1", "ember-guard-v1", "mist-wanderer-v1"]
IDENTITY_PRESETS = get_args(IdentityPreset)
IDENTITY_PROFILES = ("real-female", "real-male")
MotionRetargetProfile = Literal["male", "variant", "real-male", "real-female"]
MOTION_RETARGET_PROFILES = get_args(MotionRetargetProfile)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Plan(Strict):
    count: int = Field(default=32, ge=1, le=360)
    size: int = Field(default=512, ge=128, le=2048)
    hero: Literal[0, 2048, 4096, 8192] = 0
    ram_mb: int = Field(ge=1024, le=32768, default=4096)

    @model_validator(mode="after")
    def budget(self):
        if (
            self.count * self.size**2 > 180_000_000
            or self.ram_mb * 1024**2 < 1536 * 1024**2 + 16 * self.hero**2
        ):
            raise ValueError("reduce render or raise RAM budget")
        return self


class Edit(Strict):
    profile: Literal["female", "male", "variant", "creature", "real-female", "real-male"]
    motion_from: MotionRetargetProfile | None = None
    anatomy: float = Field(default=0, ge=0, le=1)
    wind: float = Field(default=1, ge=0, le=2)
    arm: float = Field(default=1, ge=0.94, le=1.06)
    build: float = Field(default=1, ge=0.9, le=1.1)
    hair_length: float = Field(default=1, ge=0.98, le=1.14)
    color: str = Field(default="", pattern=r"^(#[0-9a-fA-F]{6})?$")
    rig_bones: RigBoneTier | None = Field(default=None, exclude_if=lambda value: value is None)
    animation: AnimationPreset | None = Field(default=None, exclude_if=lambda value: value is None)
    identity: IdentityPreset | None = Field(default=None, exclude_if=lambda value: value is None)
    proportions: ProportionRecipe | None = Field(default=None, exclude_if=lambda value: value is None)
    face_reference: FaceReferenceChoice | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("rig_bones", mode="before")
    @classmethod
    def validate_rig_tier_type(cls, value):
        if value is not None and type(value) is not int:
            raise ValueError("rig_bones must be an integer")
        return value

    @model_validator(mode="after")
    def validate_rig_tier_profile(self):
        if self.face_reference is not None and self.profile != "real-female":
            raise ValueError("this face reference requires the real-female adult profile")
        if self.proportions is not None and self.profile not in IDENTITY_PROFILES:
            raise ValueError("proportion edits require an anatomical adult profile")
        if self.identity is not None and self.profile not in IDENTITY_PROFILES:
            raise ValueError("identity presets require an anatomical adult profile")
        if self.rig_bones is not None and self.profile == "creature":
            raise ValueError("rig_bones only applies to humanoids")
        if self.animation is not None and (self.profile == "creature" or self.motion_from):
            raise ValueError("animation presets require non-retargeted humanoid production")
        if (self.animation is not None and self.animation.walk.hand_curl is not None
                and (self.rig_bones is None or self.rig_bones < 56)):
            raise ValueError("Walk finger curl requires a rig of 56–256 bones")
        return self

    def receipt(self):
        """Return stable edit parameters; the legacy profile tier stays implicit."""
        return self.model_dump(mode="json")

    def with_rig_bones(self, bones: int | None):
        if bones is None:
            return self
        if self.rig_bones is not None and self.rig_bones != bones:
            raise ValueError("--rig-bones does not match the edit JSON tier")
        return type(self).model_validate({**self.receipt(), "rig_bones": bones})

    def with_identity(self, identity: str | None):
        if identity is None:
            return self
        if self.identity is not None and self.identity != identity:
            raise ValueError("--identity does not match the edit JSON preset")
        return type(self).model_validate({**self.receipt(), "identity": identity})

    def with_proportions(self, recipe: ProportionRecipe | None):
        if recipe is None:
            return self
        if self.proportions is not None and self.proportions != recipe:
            raise ValueError("--proportions distances must match the edit JSON recipe")
        return type(self).model_validate({**self.receipt(), "proportions": recipe.model_dump()})

    def with_face_reference(self, choice: str | None):
        if choice is None:
            return self
        if self.face_reference is not None and self.face_reference != choice:
            raise ValueError("--face-reference must match the edit JSON reference")
        return type(self).model_validate({**self.receipt(), "face_reference": choice})

    def with_animation(self, preset: AnimationPreset | None):
        if preset is None:
            return self
        if self.animation is not None and self.animation != preset:
            raise ValueError("--animation-preset does not match animation in the edit JSON")
        return type(self).model_validate({**self.receipt(), "animation": preset.model_dump(mode="json")})

    def apply(self, config):
        values = dict(config)
        if self.motion_from and (
            self.profile not in MOTION_RETARGET_PROFILES or self.motion_from == self.profile
        ):
            raise ValueError("motion transfer requires two different compatible XCE humanoid profiles")
        if self.anatomy:
            if self.profile not in ("male", "variant"):
                raise ValueError("anatomy study limited to procedural human profiles")
            values["anatomy"] = self.anatomy
        if self.profile == "creature":
            if (self.arm, self.build, self.hair_length) != (1, 1, 1):
                raise ValueError("humanoid controls unavailable")
        else:
            for key, mul in (
                ("length", self.hair_length),
                ("arm", self.arm),
                ("build", self.build),
            ):
                values[key] *= mul
        if self.color:
            values["coat" if self.profile == "creature" else "silk"] = list(
                bytes.fromhex(self.color[1:])
            )
        return values


class Master(Strict):
    version: Literal["4.1-study.1"]
    character_id: ID
    formula: ID
    key: Hash
    source: dict
    parameters: Edit
    dna: dict
    plan: Plan
    geometry: dict
    skeleton: dict
    sockets: dict
    physics: dict
    motion: list[ID]
    render: dict
    glb: Hash
    art: Literal["ART_REVIEW_REQUIRED"]

    @model_validator(mode="after")
    def validate_links(self):
        if not self.geometry or not self.motion or len(self.render["views"]) != self.plan.count:
            raise ValueError("incomplete assets")
        if (
            self.parameters.rig_bones is not None
            and len(self.skeleton) != self.parameters.rig_bones
        ):
            raise ValueError("skeleton size does not match rig_bones")
        if any(k not in self.skeleton for k, _ in self.sockets.values()):
            raise ValueError("socket missing binding")
        if self.character_id != self.parameters.profile or self.formula != RECIPE["id"]:
            raise ValueError("wrong profile")
        if (
            self.source["mode"] != RECIPE["profiles"][self.character_id]["mode"]
            or self.source.get("approved") is not False
        ):
            raise ValueError("unsupported provenance")
        if any(
            v["file"] != f"view-{i:03}.png" or v["angle"] != 360 * i / self.plan.count
            for i, v in enumerate(self.render["views"])
        ):
            raise ValueError("invalid views")
        return self


def migrate_v1(raw):
    v = CharacterSpec.model_validate_json(raw)
    data = v.model_dump(mode="json")
    return {
        "version": "4.1-intake.1",
        "character_id": v.character_id,
        "legacy": data,
        "legacy_digest": fingerprint(data),
        "state": "REVIEW_REQUIRED",
        "angles": v.directions.angles(),
    }


def inventory(root):
    if root.is_symlink():
        raise ValueError("symlink")
    files = {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            raise ValueError("symlink")
        if p.is_file() and p != root / "SHA256SUMS":
            files[p.relative_to(root).as_posix()] = digest(p)
    return "".join(f"{h}  {k}\n" for k, h in files.items())


def verify(root, pin):
    sums = root / "SHA256SUMS"
    if digest(sums) != pin or inventory(root) != sums.read_text():
        raise ValueError("changed product")
    m = Master.model_validate_json((root / "master.json").read_bytes())
    e = json.loads((root / "engine.json").read_text())
    if (
        m.glb != digest(root / "master.glb")
        or e["file"] != m.glb
        or set(m.motion) != set(e["playback"])
        or set(m.skeleton) != set(e["bones"])
        or e["meshes"] != len(m.geometry)
    ):
        raise ValueError("import mismatch")
    return m
