"""V4 interchange. A view has a stable slot and content-addressed visible planes."""

import hashlib
import io
from pathlib import Path
from typing import Literal, Self
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import ID, CharacterDNA, CharacterSpec, Hash

Part = Literal["hair", "skin", "face", "cloth", "accessories", "hands", "unknown"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class View(Strict):
    slot: ID
    source: Hash
    provenance: Literal[
        "COMPOSITE",
        "RECONSTRUCTED",
        "ORIGINAL",
        "NATIVE_RENDER",
        "NATIVE_GENERATION",
        "UPSCALED",
        "AI_REFINED",
    ]
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    pivot: tuple[float, float]
    image: Hash
    layers: dict[Part, Hash] = Field(min_length=1)
    registration: Literal["REVIEW_REQUIRED", "BLOCKED"]

    @model_validator(mode="after")
    def bounds(self) -> Self:
        x, y = self.pivot
        if self.width * self.height > 8_000_000 or not (
            0 <= x <= self.width and 0 <= y <= self.height
        ):
            raise ValueError("outside sprite budget")
        if self.registration == "BLOCKED" and self.provenance == "COMPOSITE":
            raise ValueError("blocked portrait composite")
        return self


class Character(Strict):
    version: Literal["4.0"]
    character_id: ID
    dna: CharacterDNA | None = None
    inputs: dict[ID, Hash] = Field(min_length=1, max_length=32)
    license: Literal["internal_analysis"]
    formula: ID
    revision: ID
    coordinates: Literal["px-right-down-top-left-straight-sRGB"]
    camera: Literal["UNCALIBRATED"]
    hidden: Literal["UNKNOWN"]
    art: Literal["ART_REVIEW_REQUIRED"]
    views: list[View] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def slots(self) -> Self:
        if len({v.slot for v in self.views}) != len(self.views) or len(
            {v.source for v in self.views}
        ) != len(self.views):
            raise ValueError("duplicate slot or source panel")
        return self

    def objects(self) -> set[str]:
        return {h for v in self.views for h in [v.image, *v.layers.values()]}


def link_legacy(package: Character, spec: CharacterSpec) -> Character:
    """Attach declared V1 DNA. Preserve legacy settings separately from observed views."""
    if spec.character_id != package.character_id or package.dna not in (None, spec.dna):
        raise ValueError("incompatible identity")
    return Character.model_validate({**package.model_dump(), "dna": spec.dna})


def write(path: Path, record: Character, objects: dict[str, Path]) -> None:
    if record.objects() != set(objects):
        raise ValueError("unbound assets")
    with ZipFile(path, "x") as z:
        z.writestr(ZipInfo("character.json"), record.model_dump_json())
        for h, p in sorted(objects.items()):
            if p.is_symlink() or p.stat().st_size > 40_000_000:
                raise ValueError("invalid blob")
            data = p.read_bytes()
            if hashlib.sha256(data).hexdigest() != h:
                raise ValueError("changed blob")
            z.writestr(ZipInfo(h + ".png"), data)


def inspect(path: Path, pin: str) -> Character:
    """Strict readback without archive extraction. Check every visible pixel and its alpha."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 512 * 1024**2:
        raise ValueError("invalid package")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != pin:
            raise ValueError("package digest mismatch")
        stream.seek(0)
        with ZipFile(stream) as z:
            names = z.namelist()
            if (
                len(names) != len(set(names))
                or not 2 <= len(names) <= 129
                or "character.json" not in names
                or any(
                    m.compress_type != ZIP_STORED or m.file_size > 40_000_000 or m.flag_bits & 1
                    for m in z.infolist()
                )
                or z.getinfo("character.json").file_size > 100000
            ):
                raise ValueError("invalid inventory")
            record = Character.model_validate_json(z.read("character.json"))
            if set(names) != {"character.json", *(h + ".png" for h in record.objects())}:
                raise ValueError("unbound paths")

            def decode(h: str, size: tuple[int, int]) -> Image.Image:
                blob = z.read(h + ".png")
                if hashlib.sha256(blob).hexdigest() != h:
                    raise ValueError("asset digest")
                with Image.open(io.BytesIO(blob), formats=["PNG"]) as im:
                    if im.size != size or im.mode != "RGBA" or getattr(im, "is_animated", False):
                        raise ValueError("invalid plane")
                    return im.copy()

            for view in record.views:
                size = (view.width, view.height)
                base = decode(view.image, size)
                merged = Image.new("RGBA", size)
                for h in view.layers.values():
                    plane = decode(h, size)
                    a = plane.getchannel("A")
                    if not a.getbbox() or ImageChops.darker(a, merged.getchannel("A")).getbbox():
                        raise ValueError("empty or overlapping layer")
                    merged.paste(plane, mask=a.point([0] + [255] * 255))
                if ImageChops.difference(merged, base).getbbox(alpha_only=False):
                    raise ValueError("layer mismatch")
            return record
