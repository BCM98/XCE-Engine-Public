"""Contract tests for XCE foot-contact and plant-drift measurements."""

import json

import numpy as np
import pytest

from premium41.foot_contact import measure_foot_samples


def test_authored_stance_wraps_and_preserves_world_coordinates():
    time = np.asarray([0.0, 0.25, 0.5, 0.75, 1.0])
    root = np.c_[np.zeros(5), np.zeros(5), time]
    marker = np.c_[np.zeros(5), np.zeros(5), [0.0, 0.0, 0.5, 1.0, 1.0]]
    mask = np.asarray([True, True, False, True, True])
    report = measure_foot_samples(
        time,
        {"L": ([0.0, 0.0, 0.01, 0.0, 0.0], marker)},
        stance={"L": mask},
        root_xyz=root,
        loop=True,
    )
    foot = report["feet"]["L"]
    assert report["stance_source"] == "authored"
    assert report["root_end_offset_m"] == [0.0, 0.0, 1.0]
    assert (foot["stance_samples"], foot["missed_contact_samples"]) == (3, 0)
    assert foot["loop_seam_error_m"] == 0
    assert foot["max_stance_drift_m"] == 0
    [window] = foot["windows"]
    assert window["wraps"]
    assert (window["start_s"], window["end_s_unwrapped"]) == (0.75, 1.25)
    json.dumps(report, allow_nan=False)


def test_authored_stance_detects_sliding_missed_floor_and_penetration():
    time = [0.0, 0.25, 0.5, 0.75, 1.0]
    marker = np.c_[np.zeros(5), np.zeros(5), [0.0, 0.01, 0.04, 0.02, 0.0]]
    report = measure_foot_samples(
        time,
        {"L": ([0.0, 0.004, 0.0, -0.002, 0.0], marker)},
        stance={"L": [True] * 5},
    )
    foot = report["feet"]["L"]
    assert foot["missed_contact_samples"] == 1
    assert foot["max_penetration_m"] == pytest.approx(0.002)
    assert foot["max_stance_drift_m"] == pytest.approx(0.04)
    assert foot["max_stance_step_m"] == pytest.approx(0.03)
    assert foot["windows"][0]["end_drift_m"] == 0


def test_proximity_is_not_an_authored_contact_or_a_confirmed_lock():
    time = [0.0, 0.25, 0.5]
    report = measure_foot_samples(time, {"R": ([0.01, 0.0, 0.01], np.zeros((3, 3)))})
    foot = report["feet"]["R"]
    assert report["stance_source"] == "floor_proximity"
    assert foot["missed_contact_samples"] is None
    assert foot["max_stance_drift_m"] is None
    assert foot["windows"][0]["samples"] == 1


@pytest.mark.parametrize("bad", [[1, 0], [True], [False, True, False]])
def test_rejects_invalid_stance_flags(bad):
    with pytest.raises(ValueError, match="bool vector"):
        measure_foot_samples([0, 1], {"L": ([0, 0], np.zeros((2, 3)))}, stance={"L": bad})
