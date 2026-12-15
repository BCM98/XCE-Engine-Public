"""Versioned wire contracts. Unknown versions and extra fields fail closed."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")]
Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Label = Annotated[str, Field(min_length=1, max_length=512, pattern=r"\S")]
Color = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Size = Annotated[int, Field(ge=1, le=8192)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    version: Literal["1.0"]


class BodySpec(Contract):
    body_id: ID
    pose: Literal["A", "T", "rest"]
    height_cm: float = Field(gt=0, le=400)
    rig_id: ID


class FaceSpec(Contract):
    face_id: ID
    texture_sha256: Hash
    landmarks: dict[ID, tuple[float, float]] = Field(min_length=1)


class HairSpec(Contract):
    hair_id: ID
    layers: list[ID] = Field(min_length=1)
    color: Color


class CostumeSpec(Contract):
    costume_id: ID
    body_ids: list[ID] = Field(min_length=1)
    layers: list[ID] = Field(min_length=1)
    mask: Hash


class EquipmentSpec(Contract):
    equipment_id: ID
    socket: ID
    rigs: list[ID] = Field(min_length=1)


class RigSpec(Contract):
    rig_id: ID
    parents: dict[ID, ID | None] = Field(min_length=1, max_length=1024)

    @model_validator(mode="after")
    def tree(self) -> Self:
        if list(self.parents.values()).count(None) != 1:
            raise ValueError("one root required")
        for bone in self.parents:
            node: str | None = bone
            seen = set()
            while node is not None:
                if node in seen or node not in self.parents:
                    raise ValueError("invalid hierarchy")
                seen.add(node)
                node = self.parents[node]
        return self


class AnimationSpec(Contract):
    clip_id: ID
    rig_id: ID
    fps: int = Field(ge=1, le=240)
    frames: int = Field(ge=1, le=100000)


class DirectionSpec(Contract):
    count: int = Field(ge=1, le=360)
    size: Size
    pivot: tuple[float, float] = (0.5, 0.5)
    projection: Literal["orthographic"] = "orthographic"

    @model_validator(mode="after")
    def valid(self) -> Self:
        if not all(0 <= x <= 1 for x in self.pivot):
            raise ValueError("pivot out of bounds")
        return self

    def angles(self) -> list[float]:
        return [360 * i / self.count for i in range(self.count)]


class MaterialSpec(Contract):
    material_id: ID
    base_color: Color
    roughness: float = Field(ge=0, le=1)
    metallic: float = Field(ge=0, le=1)


class CharacterDNA(Contract):
    body_id: ID
    face_id: ID
    hair_id: ID
    costume_id: ID
    equipment: list[ID]
    skin_tone: Color
    hair_color: Color
    eye_color: Color
    material: ID
    rig: ID
    motion: ID
    physics: ID
    direction: ID
    lod: ID
    seed: int = Field(ge=0, lt=2**63)
    recipe_version: ID


class CharacterSpec(Contract):
    character_id: ID
    dna: CharacterDNA
    directions: DirectionSpec
    description: Label


class AssetManifest(Contract):
    sha256: Hash
    kind: Literal["source", "derived"]
    license: Label
    origin: Label
    category: ID
    revision: int = Field(ge=1)
    provenance: Literal["unknown", "native", "rendered", "upscaled", "AI-refined"]
    parents: list[Hash]

    @model_validator(mode="after")
    def lineage(self) -> Self:
        if (self.kind == "source") == bool(self.parents) or self.sha256 in self.parents:
            raise ValueError("invalid lineage")
        if self.license.strip().lower() in {"unknown", "none", "n/a", "unverified"}:
            raise ValueError("license required")
        return self


class FormulaSpec(Contract):
    formula_id: ID
    revision: ID
    input_schema: ID
    output_schema: ID
    dependencies: list[ID]
    conditions: Label
    limits: Label
    tests: list[Label] = Field(min_length=1)
    status: Literal["TESTED", "REVIEW_REQUIRED", "APPROVED"]


class JobSpec(Contract):
    source: Hash
    formula_id: ID
    revision: ID
    profile: Literal["CLOUD_CPU", "LOCAL_LOW_VRAM"] = "CLOUD_CPU"
    tile: int = Field(ge=32, le=2048, default=512)
    scale: Literal[1, 2, 4] = 1
    key: Color | None = None
    mask: Hash | None = None

    @model_validator(mode="after")
    def exclusive(self) -> Self:
        if self.key and self.mask:
            raise ValueError("choose one matte input")
        return self


class QAReport(Contract):
    technical: Literal["TECH_PASS", "TECH_FAIL", "NOT_TESTED", "BLOCKED"]
    art: Literal["ART_REVIEW_REQUIRED", "ART_PASS", "ART_FAIL"]
    checks: dict[ID, bool] = Field(min_length=1)
    reviewer: Label | None = None

    @model_validator(mode="after")
    def gate(self) -> Self:
        if self.art != "ART_REVIEW_REQUIRED" and not self.reviewer:
            raise ValueError("human review required")
        if self.technical == "TECH_PASS" and not all(self.checks.values()):
            raise ValueError("failed checks")
        return self


class ExportManifest(Contract):
    job: Hash
    recipe: FormulaSpec
    inputs: list[AssetManifest] = Field(min_length=1)
    files: dict[ID, Hash] = Field(min_length=1)
    width: Size
    height: Size
    provenance: Literal["unknown", "native", "rendered", "upscaled", "AI-refined"]
    qa: QAReport


class PluginManifest(Contract):
    plugin_id: ID
    api: Literal["1"]
    digest: Hash
    permissions: list[Literal["read-input", "write-staging"]]
    dependencies: list[ID]


MODELS = {
    k: v
    for k, v in globals().copy().items()
    if isinstance(v, type) and issubclass(v, Contract) and v is not Contract
}
