import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from xce.contracts import MODELS, DirectionSpec, QAReport, RigSpec


@pytest.mark.parametrize("name", sorted(MODELS))
def test_contract(name):
    cls = MODELS[name]
    data = json.loads(Path("schemas", name + ".json").read_text())
    Draft202012Validator.check_schema(data)
    data.pop("$schema")
    assert data == cls.model_json_schema()
    for invalid in ({}, {"version": "2.0"}, {"version": "1.0", "extra": False}):
        with pytest.raises(ValidationError):
            cls.model_validate(invalid)


def test_gates():
    with pytest.raises(ValidationError):
        QAReport(version="1.0", technical="TECH_PASS", art="ART_PASS", checks={"alpha": True})
    with pytest.raises(ValidationError):
        RigSpec(version="1.0", rig_id="a", parents={"a": None, "b": "b"})
    assert len(MODELS) == 17
    assert DirectionSpec(version="1.0", count=32, size=4096).angles() == [
        11.25 * i for i in range(32)
    ]
