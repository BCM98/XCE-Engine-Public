import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from xce.animation_preset import AnimationPreset, load_preset
from xce.cli import main


def test_cli_template_round_trip(tmp_path, capsys):
    assert main(["animation-preset"]) == 0
    data = capsys.readouterr().out
    source = tmp_path / "walk.json"
    source.write_text(data)
    assert load_preset(source) == AnimationPreset(version="1.0")
    assert main(["animation-preset", str(source)]) == 0
    assert capsys.readouterr().out == data


@pytest.mark.parametrize("bad", [
    {"version": "2.0"},
    {"version": "1.0", "unknown": True},
    {"version": "1.0", "walk": {"style": "legacy"}},
    {"version": "1.0", "walk": {"fps": True}},
    {"version": "1.0", "walk": {"lift": float("inf")}},
    {"version": "1.0", "walk": {"stance_ratio": 0.99}},
])
def test_bad_presets_rejected(bad):
    with pytest.raises(ValidationError):
        AnimationPreset.model_validate(bad)


def test_local_file_is_bounded(tmp_path):
    source = tmp_path / "walk.json"
    source.write_bytes(b" " * 16_385)
    with pytest.raises(ValueError, match="16 KiB"):
        load_preset(source)


def test_optional_master_params_preserve_legacy(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    from premium41.master import Edit
    from flow_g02 import resolve_edit

    source = b'{"profile":"male","rig_bones":56}'
    baseline, unmodified = resolve_edit("male", source)
    assert unmodified == source and "animation" not in baseline.receipt()
    preset = AnimationPreset(version="1.0")
    edit, resolved = resolve_edit("male", source, 56, preset)
    assert edit.rig_bones == 56 and json.loads(resolved)["animation"] == preset.model_dump()
    assert resolve_edit("male", resolved, 56, preset)[1] == resolved
    assert Edit.model_validate_json(resolved).animation == preset
    unequal = AnimationPreset.model_validate({"version": "1.0", "walk": {"stride": 0.9}})
    with pytest.raises(ValueError, match="must match"):
        resolve_edit("male", resolved, 56, unequal)
    with pytest.raises(ValueError, match="non-retargeted humanoid"):
        resolve_edit("creature", None, animation=preset)
