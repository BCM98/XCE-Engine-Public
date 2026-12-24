from pathlib import Path
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

EXT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(EXT))
from providers import humannova as hn, pshuman as ps


class HumanAdapters(unittest.TestCase):
    def test_humannova_blocks_without_touching_paths(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertFalse(hn.spec()["ready"])
            with self.assertRaisesRegex(ValueError,"never reads"):
                hn.command({"output":t})
            self.assertEqual(list(Path(t).iterdir()),[])

    def test_pshuman_exact_public_data_only(self):
        s=ps.spec(); w=[r for r in s["weights"] if "path" in r]
        self.assertEqual(len(w),18); self.assertEqual(sum(x["bytes"] for x in w),3953636637)
        self.assertTrue(all("/resolve/"+ps.HF_REV+"/" in x["url"] and x["path"].startswith("diffusion/") and len(x["sha256"])==64 for x in w))
        self.assertFalse(s["source"]["allow_download"])
        self.assertNotIn("smpl_related",str(w))
        self.assertEqual(s["outputs"],["subject.obj"])

    def test_fixed_command_and_gate(self):
        job=dict(python=sys.executable,repo="/tmp/r space",model="/tmp/m",output="/tmp/o",image="/tmp/photo.png",seed=42,
                 use_case="noncommercial-research",accept_license=True,local_model_trust=True,confirm_isolated_runtime=True)
        cmd=ps.command(job)
        self.assertEqual(cmd[:3],[sys.executable,"-I","-B"]);self.assertIn("/tmp/r space",cmd)
        self.assertNotIn("bash",cmd)
        self.assertIn("with_smpl=false",ps._argv(42))
        for k,v in [("seed",True),("seed",-1),("model","remote/model"),("use_case","commercial"),("local_model_trust",False),("confirm_isolated_runtime",False)]:
            with self.assertRaises(ValueError): ps.command({**job,k:v})

    def test_aux_manifest_not_optional(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(ValueError,"required asset"): ps._trust_assets(Path(t))
            (Path(t)/"local-aux-trust.json").write_text('{"schema":"xce-pshuman-local-aux/1","sha256":{}}')
            with self.assertRaisesRegex(ValueError,"Incomplete"): ps._trust_assets(Path(t))

    def test_offline_gate_and_output_safety(self):
        with patch.object(ps.socket,"if_nameindex",return_value=[(1,"lo"),(2,"eth0")]):
            with self.assertRaisesRegex(ValueError,"loopback only"): ps._run(*([Path("/not/probed")]*4),42)

    def test_rgba_foreground(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"in.png";out=Path(t)/"out.png"
            im=Image.new("RGBA",(16,16),(0,0,0,0));im.paste((120,10,80,255),(1,1,15,15));im.save(p)
            ps._single_image(p,out)
            with Image.open(out) as observed: self.assertEqual(observed.getpixel((5,5)),(120,10,80,255))
            for mode,clr in [("RGB",(12,34,1)),("RGBA",(0,0,0,255)),("RGBA",(0,0,0,0))]:
                Image.new(mode,(16,16),clr).save(p)
                with self.assertRaises(ValueError): ps._single_image(p,out)

    def test_vertex_colored_obj(self):
        obj="v 0 0 0 1 0 0\nv 0 1 0 0 1 0\nv 1 0 0 0 0 1\nf 1 2 3\n"
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"subject.obj";p.write_text(obj)
            self.assertEqual(ps.validate_output(p),dict(vertices=3,faces=1))
            with_vn=obj.replace("f 1 2 3","vn 0 0 1\nf 1//1 2//1 3//1")
            p.write_text(with_vn); self.assertEqual(ps.validate_output(p),dict(vertices=3,faces=1))
            for bad in [with_vn.replace("3//1","3//2"),obj.replace(" 1 2 3"," 1 2 4"),obj.replace("v 0 0","v nan 0"),obj+"mtllib x.mtl\n",obj.replace("f 1 2 3","f 1 2 2")]:
                p.write_text(bad)
                with self.assertRaises(ValueError): ps.validate_output(p)

    def test_xce_entrypoint_whole_download_contract(self):
        cli=EXT.parents[1]/"scripts"/"xce_image3d_extra.py"
        for provider,kind,use,count in [('pshuman','weights','noncommercial-research',18),('pshuman','weights','commercial',0),('pshuman','source','noncommercial-research',0),('humannova','source','personal',0),('humannova','weights','personal',0)]:
            with tempfile.TemporaryDirectory() as t:
                p=subprocess.run([sys.executable,"-B",str(cli),"download-plan",provider,kind,"--use-case",use,"--cache",t],capture_output=True,text=True,check=True)
                d=json.loads(p.stdout); self.assertEqual(len(d["files"]),count)
                self.assertEqual(d["allowed"],count>0);self.assertEqual(list(Path(t).iterdir()),[])

    @unittest.skipUnless(os.environ.get('XCE_HUMAN_SOURCE_AUDIT'), 'optional: point to separately acquired pinned upstream trees')
    def test_actual_cli_source_contract(self):
        base=Path(os.environ['XCE_HUMAN_SOURCE_AUDIT'])
        txt=(base/'HumanNOVA/run.py').read_text(); a=ast.parse(txt)
        self.assertIn('"--model-save-format"',txt)
        attrs={n.attr for n in ast.walk(a) if isinstance(n,ast.Attribute)}
        self.assertFalse(attrs & {'model_save_format','extract_mesh','export'})
        self.assertIn('render.mp4',txt)
        actual=ast.parse((base/'PSHuman/inference.py').read_text())
        calls=[n for n in ast.walk(actual) if isinstance(n,ast.Call)]
        self.assertTrue(any(isinstance(c.func,ast.Name) and c.func.id=='SMPLDataset' for c in calls))
        self.assertTrue(any(isinstance(c.func,ast.Attribute) and c.func.attr=='optimize_case' for c in calls))
        self.assertIn("result_clr_scale{self.opt.scale}_{case}.obj",(base/'PSHuman/reconstruct.py').read_text())


if __name__=="__main__": unittest.main()
