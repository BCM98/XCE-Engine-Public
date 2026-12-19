"""Offline QA of the real opt-in adult head; does not change default presets."""
import sys
from pathlib import Path
import unittest

try:
    import numpy as np
    import scipy
except ImportError:
    raise unittest.SkipTest("requires XCE Factory native dependencies")

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from premium41.face_reference import effective_edit, spec
from premium41.forms import human
from premium41.master import Edit, RECIPE
from premium41.motion import animate
from premium41.realhuman import licensed, shape
from premium41.realism_face import sculpt
from premium41.rig_tiers import expand_rig


class TestExperimentalRealismFace(unittest.TestCase):
    def test_scoped_topology_pose_and_apertures(self):
        edit=effective_edit(Edit(profile="real-female",rig_bones=256),fresh=True)
        original,_=spec()
        ch=human(edit.apply(RECIPE["profiles"][edit.profile]["dna"]),
                 look="studio-soft",real_profile=edit.profile)
        shape(ch,edit.profile,licensed(edit.profile)[0],identity=original["face_base_identity"],
              features=edit.proportions.face)
        animate(ch);expand_rig(ch,256)
        meshes={m["name"]:{k:v.copy() for k,v in m.items() if isinstance(v,np.ndarray)} for m in ch.meshes}
        matrices={clip:ch.matrices(clip,0).copy() for clip in ch.clips}
        stats=sculpt(ch)
        self.assertGreater(stats["vertices_moved_over_tenth_mm"],900)
        self.assertLess(stats["maximum_face_shift_mm"],3.)
        self.assertEqual(stats["non_head_vertices_moved"],0)
        self.assertEqual(stats["source_apparent_eye_openings_mm"],stats["trial_apparent_eye_openings_mm"])
        ch.qa()
        for m in ch.meshes:
            for k,v in meshes[m["name"]].items():
                if m["name"]!="Face" or k not in ("position","normal"):
                    np.testing.assert_array_equal(v,m[k])
        for clip,values in matrices.items():
            np.testing.assert_array_equal(values,ch.matrices(clip,0))

if __name__=="__main__":
    unittest.main()
