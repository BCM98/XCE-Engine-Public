"""A single fictional adult face setting. No scan, photo or landmark pack is loaded."""
import json
from pathlib import Path
from typing import Literal, get_args

from .proportion_config import ProportionRecipe

FaceReferenceChoice = Literal["auto", "legacy", "female-face-ref-01"]
FACE_CHOICES = get_args(FaceReferenceChoice)
FACE_REF = "female-face-ref-01"
RECIPE = Path(__file__).resolve().parents[2] / "recipes" / "female-face-ref-01.json"


def spec():
    data = json.loads(RECIPE.read_text(encoding="utf-8"))
    if data.get("id") != FACE_REF or data.get("version") != "1.0" or data.get("profile") != "real-female":
        raise ValueError("invalid bundled face reference")
    fitted = ProportionRecipe.model_validate(data["proportions"])
    if not fitted.face or fitted.body:
        raise ValueError("bundled face reference must contain fitted face-only controls")
    return data, fitted


def effective_edit(edit, *, fresh=False):
    """Separate raw fresh requests from saved legacy settings and resolved recipes."""
    if edit.profile != "real-female":
        return edit
    requested = edit.face_reference
    if requested == "legacy" or (requested is None and not fresh):
        return edit
    explicit_ratios = edit.proportions is not None and bool(edit.proportions.face or edit.proportions.body)
    if requested == FACE_REF:
        _, fitted = spec()
        if explicit_ratios and edit.proportions != fitted:
            # Custom controls win over the reference; do not claim its measured fit.
            return type(edit).model_validate({**edit.receipt(), "face_reference": "legacy"})
        return type(edit).model_validate({**edit.receipt(), "face_reference": FACE_REF,
                                          "proportions": fitted.model_dump(mode="json")})
    if (requested == "auto" or fresh) and edit.identity is None and not explicit_ratios:
        _, fitted = spec()
        return type(edit).model_validate({**edit.receipt(), "face_reference": FACE_REF,
                                          "proportions": fitted.model_dump(mode="json")})
    if requested == "auto":
        return type(edit).model_validate({**edit.receipt(), "face_reference": "legacy"})
    return edit
