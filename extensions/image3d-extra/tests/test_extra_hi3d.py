"""Offline contract tests for Hi3D. No GPU, network or upstream code execution."""
from __future__ import annotations
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sp=importlib.util.spec_from_file_location("xce_test_hi3d", Path(__file__).resolve().parents[1]/"providers"/"hi3d.py")
hi=importlib.util.module_from_spec(sp)
sp.loader.exec_module(hi)


def coarse(p,external=False,triangles=True):
    payload=struct.pack("<9f",0,0,0,1,0,0,0,1,0)
    tree={"asset":{"version":"2.0"},"buffers":[{"byteLength":len(payload)}],
          "bufferViews":[{"buffer":0,"byteLength":len(payload)}],
          "accessors":[{"bufferView":0,"componentType":5126,"count":3,"type":"VEC3","max":[1,1,0],"min":[0,0,0]}],
          "meshes":[{"primitives":[{"attributes":{"POSITION":0},"mode":4 if triangles else 0}]}],
          "nodes":[{"mesh":0}],"scenes":[{"nodes":[0]}],"scene":0}
    if external:tree["images"]=[{"uri":"outside.png"}]
    blob=json.dumps(tree).encode();blob+=b' '*((-len(blob))%4)
    p.write_bytes(struct.pack("<4sIIII",b"glTF",2,28+len(blob)+len(payload),len(blob),0x4e4f534a)+blob+
                  struct.pack("<II",len(payload),0x004e4942)+payload)


class Adapter(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)
        repo=self.root/"repo";(repo/"demo").mkdir(parents=True)
        self.entry=repo/"demo"/"refine_mesh.py";self.entry.write_bytes(b'# inert test fixture\n')
        self.out=self.root/"output";self.out.mkdir()
        self.mesh=self.root/"coarse.glb";coarse(self.mesh)
        self.image=self.root/"image.png";self.image.write_bytes(b'PNG fixture')
        self.job={"repo":repo,"python":sys.executable,"model":self.root/"model","output":self.out,
                  "image":self.image,"mesh":self.mesh,"aux":{"dino":self.root/"dino","clip":self.root/"clip"},
                  "tier":"medium","seed":42}

    def fixture_pins(self):
        def create(directory,original_rows):
            directory.mkdir()
            rows=[]
            for row in original_rows:
                p=directory/row['path'];p.parent.mkdir(parents=True,exist_ok=True)
                tiny=(directory.name+':'+row['path']).encode()
                p.write_bytes(tiny)
                rows.append({'path':row['path'],'bytes':len(tiny),'sha256':hashlib.sha256(tiny).hexdigest()})
            return rows
        model=create(self.job['model'],hi.ARTIFACTS)
        enc={k:create(v,hi.ENCODERS[k]) for k,v in self.job['aux'].items()}
        patcher=patch.multiple(hi,ARTIFACTS=model,ENCODERS=enc,ENTRY_SHA=hashlib.sha256(self.entry.read_bytes()).hexdigest())
        patcher.start();self.addCleanup(patcher.stop)

    def test_real_pins_and_limits(self):
        s=hi.spec()
        self.assertEqual(len(s['weights']),8)
        self.assertEqual(sum(i['bytes']for i in s['weights']),7727991427)
        self.assertEqual(s['source']['bytes'],13722906)
        self.assertIn(s['commit'],s['source']['url'])
        for row in s['weights']:
            self.assertIn(s['model_revision'],row['url']);self.assertRegex(row['sha256'],r'^[0-9a-f]{64}$')
        self.assertEqual(s['license']['attribution'],'Powered by Hi3D 1.0')
        self.assertEqual(s['license']['attribution_url'],'http://hi3d.ai/')
        self.assertEqual(s['gpu']['ultra_policy_vram_gb'],96)
        self.assertFalse(s['gpu']['cpu_supported'])
        for encoder in s['aux_models'].values():
            self.assertEqual([r['path']for r in encoder['files']],['config.json','model.safetensors'])
            for r in encoder['files']:self.assertIn(encoder['revision'],r['url'])
        self.assertEqual(s['outputs'],['refined.glb'])
        self.assertEqual(s['mode'],'refine')
        self.assertEqual(s['tiers'],{'low':512,'medium':1024,'high':1024,'ultra':1536})

    def test_four_real_commands_no_exec(self):
        self.fixture_pins()
        for tier,res in [('low',512),('medium',1024),('high',1024),('ultra',1536)]:
            with self.subTest(tier=tier):
                argv=hi.command(dict(self.job,tier=tier))
                self.assertEqual(argv,[str(Path(sys.executable).absolute()),str(self.entry),
                    '--model',str(self.job['model']),'--image',str(self.image),'--coarse-mesh',str(self.mesh),
                    '--output',str(self.out/'refined.glb'),'--resolution',str(res),'--num-inference-steps','25',
                    '--seed','42','--device','cuda','--local-files-only','--dino-model',str(self.job['aux']['dino']),
                    '--clip-model',str(self.job['aux']['clip'])])
        self.assertEqual(list(self.out.iterdir()),[])

    def test_malformed_handoffs(self):
        self.fixture_pins()
        for changes in ({'tier':'more'},{'seed':True},{'mesh':None},
                        {'aux':{'clip':self.job['aux']['clip']}},{'model':'https://example.invalid/model'},
                        {'aux':dict.fromkeys(['dino','clip'],self.job['aux']['clip'])}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):hi.command(dict(self.job,**changes))
        coarse(self.mesh,external=True)
        with self.assertRaisesRegex(ValueError,'external'):hi.command(self.job)
        coarse(self.mesh,triangles=False)
        with self.assertRaisesRegex(ValueError,'triangle'):hi.command(self.job)

    def test_pinned_bytes_and_no_overwrite(self):
        self.fixture_pins()
        p=self.job['aux']['dino']/'model.safetensors'
        kept=p.read_bytes();p.write_bytes(bytes(len(kept)))
        with self.assertRaisesRegex(ValueError,'SHA-256'):hi.command(self.job)
        p.write_bytes(kept)
        self.entry.write_bytes(b'# changed file')
        with self.assertRaisesRegex(ValueError,'entry point mismatch'):hi.command(self.job)
        (self.out/'refined.glb').write_bytes(b'original')
        with self.assertRaisesRegex(ValueError,'already exist'):hi.command(self.job)
        self.assertEqual((self.out/'refined.glb').read_bytes(),b'original')

if __name__=='__main__':unittest.main()
