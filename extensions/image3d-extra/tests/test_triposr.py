"""TripoSR adapter tests. Fixtures are artificial unit data, never model output."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[3]
EXTRA=ROOT/'extensions/image3d-extra'
sys.path[:0]=[str(ROOT/'src'),str(EXTRA),str(EXTRA/'providers')]
from providers import triposr as sr
import triposr_infer as worker
from PIL import Image, ImageDraw


def fixture_glb(path, *, faces=(0,1,2), color=True, uri=False, collapsed=False):
    # Non-model, authored triangle validates mesh inspector mechanics only.
    verts=(0.,0.,0.,1.,0.,0.,0.,1.,.25 if not collapsed else 0.)
    if collapsed: verts=(0.,)*9
    pos=struct.pack('<9f',*verts); index=struct.pack('<3I',*faces)
    rgba=bytes((255,0,0,255,0,255,0,255,0,0,255,255))
    binary=pos+index+rgba
    acc=[{'bufferView':0,'componentType':5126,'count':3,'type':'VEC3'},
         {'bufferView':1,'componentType':5125,'count':3,'type':'SCALAR'},
         {'bufferView':2,'componentType':5121,'count':3,'type':'VEC4','normalized':True}]
    attrs={'POSITION':0};
    if color: attrs['COLOR_0']=2
    d={'asset':{'version':'2.0'},'buffers':[{'byteLength':len(binary)}],
       'bufferViews':[{'buffer':0,'byteOffset':0,'byteLength':36},
                      {'buffer':0,'byteOffset':36,'byteLength':12},
                      {'buffer':0,'byteOffset':48,'byteLength':12}],
       'accessors':acc,'meshes':[{'primitives':[{'indices':1,'attributes':attrs}]}]}
    if uri:d['buffers'][0]['uri']='https://invalid.example/texture.png'
    js=json.dumps(d,separators=(',',':')).encode();js+=b' '*((-len(js))%4)
    path.write_bytes(struct.pack('<4s4I',b'glTF',2,28+len(js)+len(binary),len(js),0x4e4f534a)+js+struct.pack('<II',len(binary),0x004e4942)+binary)


class TripoSRTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name); self.repo=self.root/'repo'; self.repo.mkdir();self.model=self.root/'model';self.model.mkdir()
        self.output=self.root/'out';self.output.mkdir();self.image=self.root/'subject.png'
        im=Image.new('RGBA',(32,48));ImageDraw.Draw(im).rectangle((8,5,23,42),fill=(46,100,160,255));im.save(self.image)
        self.job={'repo':str(self.repo),'model':str(self.model),'output':str(self.output),'python':sys.executable,
                  'image':str(self.image),'use_case':'commercial','accept_license':True,'local_model_trust':True,'device':'cpu','tier':'low','seed':7}

    def test_spec_is_pinned(self):
        s=sr.spec();self.assertEqual(s['id'],'triposr');self.assertTrue(s['license']['commercial_allowed'])
        self.assertEqual(s['model_revision'],'5b521936b01fbe1890f6f9baed0254ab6351c04a')
        self.assertEqual(s['model_files'][1]['bytes'],1677246742)
        self.assertTrue(s['gpu']['cpu_supported']);self.assertEqual(s['tiers'],{'low':96,'medium':128,'high':192,'ultra':256})
        self.assertEqual(s['outputs'],['mesh.glb','mesh.obj'])
        self.assertTrue(all(len(a['sha256'])==64 for a in s['weights']))
        self.assertIn('MPL-2.0',s['license']['torchmcubes'])
        self.assertIn('runtime/torchmcubes-source.zip',[a['path'] for a in s['weights']])

    def test_permission_and_explicit_device(self):
        base=sr.command(self.job);self.assertEqual(base[1:3],['-I','-B']);self.assertEqual(base[-2:],['--device','cpu'])
        self.assertEqual(sr.command(dict(self.job,device='cuda'))[-2:],['--device','cuda'])
        for bad in ({'accept_license':False},{'local_model_trust':False},{'seed':True},{'device':'auto'},{'tier':'invalid'},{'mesh':'x'},{'aux':{'x':'y'}}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):sr.command(dict(self.job,**bad))

    def test_model_verification_denies_missing_and_tampered(self):
        with self.assertRaises(ValueError):sr.verify_artifacts(self.model)
        payload=b'unit fixture (not real weights)';p=self.model/'fixture';p.write_bytes(payload)
        pins=[{'path':'fixture','bytes':len(payload),'sha256':hashlib.sha256(payload).hexdigest()}]
        with patch.object(sr,'FILES',pins):
            self.assertEqual(sr.verify_artifacts(self.model),self.model)
            p.write_bytes(b'X'*len(payload))
            with self.assertRaisesRegex(ValueError,'SHA-256'):sr.verify_artifacts(self.model)

    def test_verify_source_and_prepare_reject_overwrite(self):
        with self.assertRaises(ValueError):sr.verify_entries(self.repo)
        with patch.object(sr,'verify_entries'),patch.object(sr,'verify_artifacts'):
            self.assertEqual(sr.prepare(self.job),{'input_mode':'alpha','resolution':96,'device':'cpu'})
            (self.output/'mesh.obj').write_text('preserve existing')
            with self.assertRaises(ValueError):sr.prepare(self.job)
            self.assertEqual((self.output/'mesh.obj').read_text(),'preserve existing')

    def test_preprocess_foreground_and_no_matting_download(self):
        img=worker.process_image(self.image,self.output/'input.png')
        self.assertEqual(img.size,(512,512));self.assertEqual(img.mode,'RGB');self.assertEqual(img.getpixel((0,0)),(127,127,127))
        self.assertNotEqual(img.getpixel((256,256)),(127,127,127));self.assertEqual(sr.validate_image(self.image),'alpha')
        a=self.root/'opaque.png'; Image.new('RGB',(40,40),'green').save(a)
        with self.assertRaises(ValueError):sr.validate_image(a)
        im=Image.new('RGB',(40,40),(127,127,127));ImageDraw.Draw(im).rectangle((10,10,30,30),fill=(32,45,100));im.save(a)
        self.assertEqual(sr.validate_image(a),'gray-matte')
        Image.new('RGBA',(40,40),(0,0,0,0)).save(a)
        with self.assertRaises(ValueError):sr.validate_image(a)

    def test_resolver_local_config_only_and_tensor_checkpoint(self):
        f=worker.local_hf_resolver(self.model)
        self.assertEqual(f('facebook/dino-vitb16','config.json'),str(self.model/'dino/config.json'))
        for pair in [('anything-else','config.json'),('facebook/dino-vitb16','pytorch_model.bin')]:
            with self.assertRaises(RuntimeError):f(*pair)
        calls=[];w=worker.tensor_checkpoint(lambda *a,**kw:calls.append((a,kw)),self.model)
        w(str(self.model/'model.ckpt'),map_location='cpu',weights_only=False)
        self.assertTrue(calls[-1][1]['weights_only'])
        with self.assertRaises(RuntimeError):w('/tmp/unapproved.pth')

    def test_output_real_surface_not_metadata_only(self):
        p=self.output/'mesh.glb';fixture_glb(p)
        self.assertEqual(sr.validate_output(p),{'vertices':3,'triangles':1,'primitives':1,'vertex_colored_primitives':1,'rigged':False})
        for bad in ({'faces':(0,1,9)},{'color':False},{'uri':True},{'collapsed':True},{'faces':(0,0,0)}):
            with self.subTest(bad=bad):
                fixture_glb(p,**bad)
                with self.assertRaises(ValueError):sr.validate_output(p)

    def test_real_worker_entrypoint_fails_closed(self):
        # Even without isolated dependencies/weights, exercise exact generated
        # argv in a subprocess: cannot return success or write fake outputs.
        r=subprocess.run(sr.command(self.job),capture_output=True,text=True,timeout=60,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        self.assertNotEqual(r.returncode,0)
        self.assertTrue('Blocked isolation' in r.stderr or 'Missing local' in r.stderr,r.stderr)
        self.assertFalse((self.output/'mesh.glb').exists());self.assertFalse((self.output/'mesh.obj').exists())


if __name__=='__main__':unittest.main()
