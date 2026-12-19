"""Versioned portable settings for locally edited adult geometry."""
from math import isfinite
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

FACE_CONTROLS = ('eye_spacing', 'eye_elevation', 'eye_width', 'eye_aperture', 'eye_outer_tilt', 'brow_height', 'nasal_root_depth', 'nasal_bridge_depth', 'nasal_bridge_width', 'nasal_tip_projection', 'nasal_tip_height', 'nasal_alar_width', 'nasal_base_height', 'ear_projection', 'ear_height', 'ear_length', 'ear_lobe_length', 'mouth_width', 'upper_lip_fullness', 'lower_lip_fullness', 'philtrum_length', 'mouth_corner_height', 'cheek_width', 'cheek_projection', 'maxilla_projection', 'jaw_width', 'chin_projection', 'chin_height')
BODY_CONTROLS = ('shoulder_width', 'waist_width', 'hip_width', 'upper_arm_girth', 'leg_girth')
MAX_RECIPE_BYTES = 16 * 1024


class ProportionRecipe(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    version: Literal["1.0"]
    face: dict[str, float] = Field(default_factory=dict)
    body: dict[str, float] = Field(default_factory=dict)

    @field_validator("face", "body", mode="before")
    @classmethod
    def canonical(cls, value, info):
        allowed = FACE_CONTROLS if info.field_name == "face" else BODY_CONTROLS
        if type(value) is not dict or not set(value) <= set(allowed):
            raise ValueError("unknown proportion control")
        out = {}
        for name, amount in sorted(value.items()):
            if type(amount) not in (int, float) or not -1 <= amount <= 1 or not isfinite(amount):
                raise ValueError("proportion values must be finite numbers within [-1, 1]")
            if amount != 0:
                out[name] = float(amount)
        return out


def load_proportion_recipe(path: Path):
    with path.open("rb") as f:
        data = f.read(MAX_RECIPE_BYTES + 1)
    if not 0 < len(data) <= MAX_RECIPE_BYTES:
        raise ValueError("proportion recipe must be at most 16 KiB")
    return ProportionRecipe.model_validate_json(data)
