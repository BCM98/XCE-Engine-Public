"""Coverage for the normal saved recipe and Studio validation boundary."""
import unittest

from premium41.face_reference import FACE_REF, FACE_TRIAL, effective_edit
from premium41.master import Edit
from studio_jobs42 import settings


class NaturalFaceEntry(unittest.TestCase):
    def test_trials_seal_exact_versioned_edit_and_require_explicit_selection(self):
        legacy = Edit(profile="real-female", rig_bones=256)
        self.assertIsNone(effective_edit(legacy).face_reference)
        self.assertEqual(effective_edit(legacy, fresh=True).face_reference, FACE_REF)
        trial = effective_edit(Edit(profile="real-female", face_reference=FACE_TRIAL), fresh=True)
        self.assertEqual((trial.face_reference, trial.rig_bones), (FACE_TRIAL, 256))
        self.assertEqual(effective_edit(Edit.model_validate(trial.receipt())).receipt(), trial.receipt())

    def test_refuses_overrides_without_mutating_original(self):
        for kwargs in (
            {"rig_bones": 56}, {"build": 1.01}, {"identity": "mist-wanderer-v1"},
            {"proportions": {"version": "1.0", "face": {"eye_spacing": 0.1}, "body": {}}},
        ):
            with self.subTest(kwargs=kwargs):
                edit = Edit(profile="real-female", face_reference=FACE_TRIAL, **kwargs)
                before = edit.receipt()
                with self.assertRaises(ValueError):
                    effective_edit(edit)
                self.assertEqual(edit.receipt(), before)
        with self.assertRaises(ValueError):
            Edit(profile="real-male", face_reference=FACE_TRIAL)

    def test_studio_passes_effective_trial_settings_to_its_worker(self):
        request = {"profile": "real-female", "face_reference": FACE_TRIAL}
        edits, _ = settings({"edit": request, "hardware": "AUTO"})
        self.assertEqual(edits["face_reference"], FACE_TRIAL)
        self.assertEqual(edits["rig_bones"], 256)
        self.assertEqual(edits, effective_edit(Edit.model_validate(edits)).receipt())
