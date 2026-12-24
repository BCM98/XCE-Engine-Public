"""TripoSG local provider guard and geometry tests — never model downloads."""
import hashlib,json,math,os,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
EXTRA=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(EXTRA))
from providers import triposg as g

# Synthetic test-only triangle file for validator; never represented as an
# inference result.
def fixture_glb(path,indices=(0,1,2),vertices=((0,0,0),(1,0,0),(0,1,0)),metadata=None):
    pos=b''.join(struct.pack('<3f',*v) for v in vertices)
    idx=struct.pack('<'+'H'*len(indices),*indices)
    payload=pos+idx;bl=len(payload);payload+=b'\0'*(-len(payload)%4)
    doc={'asset':{'version':'2.0'},'scenes':[{'nodes':[0]}],'scene':0,'nodes':[{'mesh':0}],
     'meshes':[{'primitives':[{'attributes':{'POSITION':0},'indices':1}]}],
     'buffers':[{'byteLength':bl}],
     'bufferViews':[{'buffer':0,'byteOffset':0,'byteLength':len(pos)},{'buffer':0,'byteOffset':len(pos),'byteLength':len(idx)}],
     'accessors':[{'bufferView':0,'componentType':5126,'count':len(vertices),'type':'VEC3'},{'bufferView':1,'componentType':5123,'count':len(indices),'type':'SCALAR'}]}
    if metadata:doc.update(metadata)
    js=json.dumps(doc).encode();js+=b' '*(-len(js)%4)
    path.write_bytes(struct.pack('<4s4I',b'glTF',2,28+len(js)+len(payload),len(js),0x4e4f534a)+js+
                     struct.pack('<II',len(payload),0x004e4942)+payload)

class TripoSGTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)
        self.im=self.path/'foreground.png'
        im=Image.new('RGBA',(32,32),(0,0,0,0))
        im.paste((100,149,220,255),(8,4,24,28));im.save(self.im)
        self.repo=self.path/'repo';self.repo.mkdir()
        self.model=self.path/'model';self.model.mkdir()
        self.out=self.path/'out';self.out.mkdir()
        self.job={'repo':str(self.repo),'model':str(self.model),'output':str(self.out),
            'image':str(self.im),'python':sys.executable,'tier':'high','seed':42,
            'accept_license':True,'use_case':'personal','device':'cuda'}
    def tearDown(self):self.tmp.cleanup()
    def test_pinned_spec_no_other_models(self):
        s=g.spec()
        self.assertEqual(s['commit'],'a2fce33522cebc080247ad35ab811aeeedc19581')
        self.assertEqual(s['model_revision'],'2c1c516d22d58db486a058d98d31bb6177344e06')
        self.assertEqual(len(s['weights']),9)
        self.assertEqual(sum(x['bytes'] for x in s['weights']),7946491209)
        for x in s['weights']:
            self.assertRegex(x['sha256'],'^[a-f0-9]{64}$')
            self.assertIn('/resolve/'+g.MODEL_REV+'/',x['url'])
            self.assertNotIn('RMBG',x['url'])
        self.assertEqual(s['source']['sha256'],g.SOURCE_SHA)
        self.assertFalse(s['gpu']['cpu_supported'])
        self.assertEqual(g.TIERS['high'],g.TIERS['ultra'])
        self.assertNotIn('diso',str(s['runtime']['pip_requirements']))
    def test_alpha_real_and_normalized(self):
        ref=g.segmented_image(self.im)
        self.assertEqual(ref.mode,'RGB')
        self.assertEqual(ref.width,ref.height)
        self.assertEqual(ref.getpixel((0,0)),(255,255,255))
        self.assertEqual(ref.getpixel((ref.width//2,ref.height//2)),(100,149,220))
        for mode,color in [('RGBA',(0,0,0,255)),('RGBA',(0,0,0,0)),('RGB',(100,100,100))]:
            Image.new(mode,(32,32),color).save(self.im)
            with self.assertRaises(ValueError):g.segmented_image(self.im)
    def test_argv_is_local_and_fixed(self):
        cmd=g.command(self.job)
        self.assertEqual(cmd[1],'-I');self.assertEqual(cmd[3],'worker');self.assertIn('--accept-license',cmd)
        self.assertIn('--confirm-isolated',cmd);self.assertTrue(all('https://'not in x for x in cmd))
        for job in [dict(self.job,accept_license=False),dict(self.job,device='cpu'),dict(self.job,seed=-1),dict(self.job,tier='bad'),dict(self.job,aux={'rmbg':'x'})]:
            with self.assertRaises(ValueError):g.command(job)
        self.assertFalse((self.out/'mesh.glb').exists())
    def test_prepare_rejects_unpinned_source(self):
        with self.assertRaises(ValueError):g.prepare(self.job)
    def test_missing_or_unexpected_model_blocks(self):
        with self.assertRaises(ValueError):g._exact_model(self.model)
        (self.model/'evil.py').write_text('raise Exception("unreviewed")')
        with self.assertRaises(ValueError):g._exact_model(self.model)
    def test_preflight_and_direct_entry_reject_no_consent(self):
        cmd=g.command(self.job)
        cmd.remove('--accept-license')
        p=subprocess.run(cmd,text=True,capture_output=True,timeout=10)
        self.assertNotEqual(p.returncode,0)
        self.assertIn('acknowledgement',p.stderr)
        self.assertFalse((self.out/'mesh.glb').exists())
    def test_actual_worker_no_gpu_environment_is_fail_closed(self):
        # On current unauthorised/scoped host, run a genuine worker command,
        # no fake weights: isolation/Python/runtime/GPU must refuse output.
        env=dict(os.environ)
        p=subprocess.run(g.command(self.job),text=True,capture_output=True,timeout=30,env=env)
        self.assertNotEqual(p.returncode,0)
        self.assertFalse((self.out/'mesh.glb').exists())
        self.assertTrue(any(s in p.stderr for s in ('network namespace','Python 3.10','CUDA','model inventory','model directory')),p.stderr)
    def test_mesh_validator_rejects_invalid_geometry(self):
        path=self.out/'mesh.glb'
        fixture_glb(path)
        self.assertEqual(g.validate_output(path)['triangles'],1)
        for kwargs in [{'indices':(0,1,3)},{'indices':(1,1,1)},{'vertices':((0,0,0),(1,0,0),(float('nan'),0,0))},{'metadata':{'skins':[{}]}},{'metadata':{'buffers':[{'byteLength':42,'uri':'https://evil.example/asset.bin'}]}}]:
            fixture_glb(path,**kwargs)
            with self.assertRaises(ValueError):g.validate_output(path)

if __name__=='__main__':unittest.main()
