"""Portable animation presets for the procedural production pipeline."""
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class WalkPreset(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, frozen=True,
        json_schema_extra={
            "allOf": [{
                "if": {"required": ["motion"], "properties": {"motion": {"const": "travel"}}},
                "then": {"required": ["travel_m"], "properties": {"travel_m": {"type": "number"}}},
                "else": {"properties": {"travel_m": {"type": "null"}}},
            }],
        },
    )

    style: Literal["stance"] = "stance"
    fps: int = Field(default=24, ge=12, le=60)
    period: float = Field(default=1.0, ge=0.65, le=3.0)
    stance_ratio: float = Field(default=0.60, ge=0.50, le=0.80)
    stride: float = Field(default=1.0, ge=0.50, le=1.25)
    lift: float = Field(default=1.0, ge=0.50, le=1.25)
    pelvis_sway: float = Field(default=1.0, ge=0.0, le=1.25)

    motion: Literal["in_place", "travel"] = Field(
        default="in_place", exclude_if=lambda value: value == "in_place"
    )
    travel_m: float | None = Field(
        default=None, ge=0.02, le=0.20, exclude_if=lambda value: value is None
    )

    hand_curl: float | None = Field(default=None, ge=0.05, le=1, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_travel(self):
        if (self.motion == "travel") != (self.travel_m is not None):
            raise ValueError("travel needs travel_m; in_place does not accept a travel distance")
        return self

    def gait_options(self):
        return self.model_dump(exclude={"style", "hand_curl"})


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
