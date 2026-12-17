"""Portable animation presets for the procedural production pipeline."""
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class WalkPreset(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)

    style: Literal["stance"] = "stance"
    fps: int = Field(default=24, ge=12, le=60)
    period: float = Field(default=1.0, ge=0.65, le=3.0)
    stance_ratio: float = Field(default=0.60, ge=0.50, le=0.80)
    stride: float = Field(default=1.0, ge=0.50, le=1.25)
    lift: float = Field(default=1.0, ge=0.50, le=1.25)
    pelvis_sway: float = Field(default=1.0, ge=0.0, le=1.25)

    def gait_options(self):
        return self.model_dump(exclude={"style"})


class AnimationPreset(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)

    version: Literal["1.0"]
    walk: WalkPreset = Field(default_factory=WalkPreset)


def load_preset(path: Path) -> AnimationPreset:
    """Read a small local data file; no paths, commands, or network options are allowed inside."""
    with path.open("rb") as file:
        raw = file.read(16_384 + 1)
    if len(raw) > 16_384:
        raise ValueError("animation preset exceeds 16 KiB")
    try:
        return AnimationPreset.model_validate_json(raw)
    except ValidationError:
        raise ValueError("invalid animation preset; expected version 1.0 and bounded walk settings") from None
