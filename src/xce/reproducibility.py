"""Portable XCE repeatability records. This verifier never runs a recorded workflow."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
from typing import Literal, Self

from pydantic import BaseModel, Field, JsonValue, ValidationError, model_validator

from .contracts import Contract, Hash, ID, Label

# Stable IDs; these are acceptance gates, not assertions of tested support.
GATES = {
    "formula-catalog": ("versioned-registry", "manifest-integrity", "readonly-discovery"),
    "reference-research": ("build-capability", "input-rights", "model-pins", "fixture-result"),
    "asset-library": ("input-rights", "asset-integrity", "independent-workspace"),
    "cutout-2d": ("input-rights", "png-alpha", "fresh-repeat"),
    "render-2d": ("image-coverage", "artifact-integrity", "fresh-repeat"),
    "character-3d": ("rig-weights", "engine-import", "artifact-integrity", "fresh-repeat"),
    "animation": ("clip-motion", "loop-seam", "engine-import", "fresh-repeat"),
    "locomotion": ("clip-motion", "loop-seam", "stance-slip", "engine-import", "fresh-repeat"),
    "studio": ("isolated-session", "preset-roundtrip", "actual-preview", "actual-export"),
    "handoff": ("artifact-integrity", "embedded-integrity", "engine-import"),
    "workspace-queue": ("isolated-session", "resume-integrity", "no-stale-output"),
    "setup": ("fresh-user", "scope-consent", "pinned-dependencies", "component-smoke"),
    "release-update": ("publisher-trust", "isolated-user", "native-smoke", "rollback-integrity"),
}

Operation = Literal[
    "formula-catalog", "reference-research", "asset-library", "cutout-2d", "render-2d", "character-3d", "animation",
    "locomotion", "studio", "handoff", "workspace-queue", "setup", "release-update",
]
Status = Literal["PASS", "FAIL", "BLOCKED", "NOT_RUN", "NOT_APPLICABLE"]


class RecordPart(BaseModel):
    model_config = Contract.model_config


class Input(RecordPart):
    sha256: Hash
    license: Label


class Recipe(Contract):
    kind: Literal["xce.recipe"]
    operation: Operation
    revision: ID
    parameters: dict[ID, JsonValue]
    inputs: dict[ID, Input] = Field(default_factory=dict)


class Check(RecordPart):
    status: Status
    reason: Label | None = None
    evidence: list[ID] = Field(default_factory=list)
    metrics: dict[ID, int | float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_evidence(self) -> Self:
        if self.status == "PASS" and not self.evidence:
            raise ValueError("PASS requires an evidence artifact")
        if self.status != "PASS" and not self.reason:
            raise ValueError("non-PASS requires a reason")
        return self


class Acceptance(Contract):
    kind: Literal["xce.acceptance"]
    operation: Operation
    recipe_sha256: Hash
    build: ID
    platform: ID
    tools: dict[ID, ID] = Field(min_length=1)
    artifacts: dict[ID, Hash] = Field(default_factory=dict)
    checks: dict[ID, Check]
    art: Literal["NOT_APPLICABLE", "ART_REVIEW_REQUIRED", "PASS", "FAIL"] = "ART_REVIEW_REQUIRED"

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        if not set(GATES[self.operation]) <= self.checks.keys():
            raise ValueError("report is missing a required gate")
        if any(set(c.evidence) - self.artifacts.keys() for c in self.checks.values()):
            raise ValueError("unknown evidence artifact")
        return self


def _pairs(rows):
    result = {}
    for key, value in rows:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _bad_constant(value):
    raise ValueError("non-finite JSON number")


def _read(path: Path):
    with path.open("rb") as source:
        data = source.read(1_048_577)
    if len(data) > 1_048_576:
        raise ValueError("record exceeds 1 MiB")
    return json.loads(data, object_pairs_hook=_pairs, parse_constant=_bad_constant)


def recipe_sha256(recipe: Recipe) -> str:
    """Stable for equivalent normalized JSON in XCE, not a signature."""
    data = json.dumps(recipe.model_dump(), allow_nan=False, ensure_ascii=False,
                      separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _local_file(root: Path, relative: str) -> Path:
    # Mapping stays local. Reject links and unsafe cross-platform path forms.
    parts = relative.split("/")
    if any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. -]{0,254}", x)
           or x.endswith((".", " "))
           or re.fullmatch(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", x, re.I)
           for x in parts):
        raise ValueError("artifact mapping must use safe relative paths")
    current = root
    for section in parts:
        current = current / section
        if current.is_symlink() or getattr(current.lstat(), "st_file_attributes", 0) & 0x400:
            raise ValueError("artifact mapping cannot traverse links")
    if not stat.S_ISREG(current.stat().st_mode):
        raise ValueError("artifact is not a regular file")
    return current


def validate(recipe: Recipe, report: Acceptance, root: Path, mapping: dict) -> dict:
    if recipe.operation != report.operation or recipe_sha256(recipe) != report.recipe_sha256:
        raise ValueError("report does not match recipe")
    if not isinstance(mapping, dict) or set(mapping) != set(report.artifacts):
        raise ValueError("provide exactly the recorded artifact IDs in the local map")
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("artifact root must be a directory")
    for name, expected in report.artifacts.items():
        if not isinstance(mapping[name], str):
            raise ValueError("artifact mapping value must be a relative filename")
        with _local_file(root, mapping[name]).open("rb") as artifact:
            if hashlib.file_digest(artifact, "sha256").hexdigest() != expected:
                raise ValueError(f"artifact digest mismatch: {name}")
    required = {name: report.checks[name].status for name in GATES[recipe.operation]}
    return {
        "record_valid": True,
        "artifact_integrity": True,
        "recorded_required_gates_pass": all(s == "PASS" for s in required.values()),
        "required_gates": required,
        "art": report.art,
        "artifacts_verified": len(report.artifacts),
        "scope": "record and evidence integrity only; does not rerun the recorded checks",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="xce workflow-standard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list-gates")
    fingerprint = commands.add_parser("fingerprint")
    fingerprint.add_argument("recipe", type=Path)
    verify = commands.add_parser("verify")
    for name in ("recipe", "report", "root", "map"):
        verify.add_argument(name, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "list-gates":
            result = GATES
        else:
            recipe = Recipe.model_validate(_read(args.recipe))
            if args.command == "fingerprint":
                result = {"recipe_sha256": recipe_sha256(recipe)}
            else:
                result = validate(recipe, Acceptance.model_validate(_read(args.report)),
                                  args.root, _read(args.map))
        print(json.dumps(result, allow_nan=False, sort_keys=True))
    except (OSError, ValueError, ValidationError, RecursionError):
        print(json.dumps({"error": "invalid workflow record, mapping or evidence"}), file=sys.stderr)
        return 2
    return 0 if result.get("recorded_required_gates_pass", True) else 3


if __name__ == "__main__":
    raise SystemExit(main())
