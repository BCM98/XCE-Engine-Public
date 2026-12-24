import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from providers import charactergen as cg
from xce_extra_catalog import plan


class TestCharacterGen(unittest.TestCase):
    def test_plan_two_stages_and_weight_manifest(self):
        s=cg.spec();p=cg.stage_plan()
        self.assertFalse(s['ready']);self.assertTrue(s['stage3_ready'])
        self.assertEqual([p['stage2']['stage2_order'][i] for i in p['stage3']['producer_indices']],list(cg.VIEWS))
        self.assertEqual(p['stage3']['upstream_result'],'3D_Stage/outputs/@YYYYmmdd-HHMMSS/output.glb')
        with tempfile.TemporaryDirectory() as t:
            src=plan('charactergen','source',t); weights=plan('charactergen','weights',t)
            self.assertEqual(src['files'][0]['bytes'],78323838)
            self.assertEqual(weights['total_bytes'],4707426666)
            self.assertEqual({r['path'] for r in weights['files']},set(cg.STAGE3))
            self.assertFalse(any('random_states' in x['path'] for x in s['weights']))

    def test_fails_closed_single_image(self):
        for j in ({},{'views':{}},{'image':'test.png'}):
            with self.assertRaisesRegex(ValueError,'Single-image stage blocked'): cg.command(j)
        r=subprocess.run([sys.executable,str(Path(cg.__file__)),'plan'],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(json.loads(r.stdout)['commit'],cg.COMMIT)

    def test_command_and_unsafe_views(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);repo=d/'src';model=d/'model';out=d/'out'
            for x in (repo,model,out):x.mkdir()
            views={}
            for i,n in enumerate(cg.VIEWS):
                im=Image.new('RGBA',(16,24),(30*i,0,0,255));im.putpixel((0,0),(0,0,0,0));p=d/(n+'.png');im.save(p);views[n]=str(p)
            job={'python':sys.executable,'repo':repo,'model':model,'output':out,'seed':1,'tier':'high','views':views}
            cmd=cg.command(job)
            self.assertEqual(cmd[1:3],['-I','-B']);self.assertEqual(cmd[-4:],list(views.values()))
            self.assertTrue(all(not x.startswith('http') and 'webui.py' not in x for x in cmd))
            variants=[dict(views,back=views['left']),dict(front=views['front']),dict(views,extra=views['front'])]
            rgb=d/'rgb.png';Image.new('RGB',(16,24)).save(rgb);variants.append(dict(views,right=rgb))
            link=d/'fake.png';link.symlink_to(views['back']);variants.append(dict(views,back=link))
            for v in variants:
                with self.assertRaises(ValueError):cg.stage3_command(job,v)
            for k,v in [('tier','--x'),('seed',True),('mesh','model.glb')]:
                with self.assertRaises(ValueError):cg.command(dict(job,**{k:v}))
            (out/'stage3').mkdir()
            with self.assertRaisesRegex(ValueError,'already exists'):cg.command(job)

    def test_unverified_assets_fail_before_torch(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            with self.assertRaises(ValueError):cg._stage_source(root,root/'work')
            f=root/'fake.ckpt';f.write_bytes(b'not a valid model')
            with self.assertRaisesRegex(ValueError,'size differs'):cg._snapshot(f,root/'dest',cg.STAGE3['3D_Stage/models/lrm.ckpt'])
            with self.assertRaisesRegex(ValueError,'digest differs'):cg._snapshot(f,root/'alt',(len(f.read_bytes()),'0'*64))
            with mock.patch('socket.if_nameindex',return_value=[(1,'lo'),(2,'eth0')]):
                with self.assertRaisesRegex(ValueError,'network namespace'):cg._require_offline_os()

    @unittest.skipUnless(os.environ.get('XCE_CHARACTERGEN_AUDIT_ZIP'),'optional official archive audit')
    def test_official_archive_subset(self):
        src=Path(os.environ['XCE_CHARACTERGEN_AUDIT_ZIP'])
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(),cg.ARCHIVE_SHA)
        with tempfile.TemporaryDirectory() as t:
            out=Path(t);root=out/'repo';work=out/'work'
            with zipfile.ZipFile(src) as z:
                for i in z.infolist():
                    if i.is_dir():continue
                    n=i.filename.split('/',1)[1]
                    if n in cg.DIRECT or n.startswith('3D_Stage/lrm/'):
                        p=root/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(i))
            frozen=cg._stage_source(root,work)
            self.assertTrue((frozen/'lrm/systems/multiview_lrm.py').is_file())
            self.assertFalse((frozen/'webui.py').exists())
            (root/'3D_Stage/lrm/unexpected.py').write_bytes(b'')
            with self.assertRaisesRegex(ValueError,'file set'):cg._stage_source(root,out/'work2')


if __name__=='__main__':unittest.main()
