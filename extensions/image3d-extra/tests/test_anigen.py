import copy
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
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from providers import anigen
from xce_extra_catalog import plan


def miniature(path,counts_as_rig=True):
    chunks=bytearray(); acc=[];views=[]
    def add(raw,n,t,ct):
        while len(chunks)%4: chunks.append(0)
        views.append({'buffer':0,'byteOffset':len(chunks),'byteLength':len(raw)})
        acc.append({'bufferView':len(views)-1,'count':n,'type':t,'componentType':ct});chunks.extend(raw)
        return len(acc)-1
    pos=add(struct.pack('<9f',0,0,0,1,0,0,0,1,0),3,'VEC3',5126)
    jo=add(struct.pack('<12H',0,1,0,0,0,1,0,0,0,1,0,0),3,'VEC4',5123)
    we=add(struct.pack('<12f',1,0,0,0,.5,.5,0,0,0,1,0,0),3,'VEC4',5126)
    model={'asset':{'version':'2.0'},'scene':0,'scenes':[{'nodes':[0,2]}],'nodes':[{'children':[1]},{},{'mesh':0,'skin':0}],
           'skins':[{'joints':[0,1]}],'meshes':[{'primitives':[{'attributes':{'POSITION':pos,'JOINTS_0':jo,'WEIGHTS_0':we}}]}],
           'accessors':acc,'bufferViews':views,'buffers':[{'byteLength':len(chunks)}]}
    if not counts_as_rig:model['nodes'][2].pop('skin')
    j=json.dumps(model,separators=(',',':')).encode();j+=b' '*(-len(j)%4)
    while len(chunks)%4:chunks.append(0)
    path.write_bytes(struct.pack('<4sII',b'glTF',2,28+len(j)+len(chunks))+struct.pack('<I4s',len(j),b'JSON')+j+struct.pack('<I4s',len(chunks),b'BIN\0')+chunks)

class AniGenTests(unittest.TestCase):
    def job(self):
        return dict(python='/usr/bin/python3',repo='/job/_repo',model='/models',image='/image.png',output='/job',seed=8,tier='high',use_case='noncommercial-research',accept_license=True,local_model_trust=True,aux={'dsine_repo':'/dsine'})
    def test_catalog_and_plan(self):
        s=anigen.spec();self.assertEqual(len(s['commit']),40);self.assertEqual(s['gpu']['min_vram_gb'],18)
        self.assertFalse(s['license']['commercial_allowed']);self.assertEqual(s['weights'][0]['required_local_bytes'],9500750133)
        for kind in ['source','weights']:
            with tempfile.TemporaryDirectory() as d:self.assertFalse(plan('anigen',kind,d,'commercial')['allowed'])
    def test_fixed_upstream_arguments(self):
        job=self.job()
        cmd=anigen.command(job);self.assertEqual(cmd[:3],[job['python'],'-I','-B']);self.assertEqual(cmd[4:],[job['repo']+'/example.py','--image_path',job['image'],'--ss_flow_path','ckpts/anigen/ss_flow_solo','--slat_flow_path','ckpts/anigen/slat_flow_auto','--output_dir',job['output'],'--output_name','anigen-result','--seed','8','--device','cuda','--deterministic'])
        for t in anigen.TIERS:self.assertEqual(anigen.command(dict(job,tier=t)),cmd)
    def test_consent_and_inputs(self):
        for key,value in [('use_case','commercial'),('use_case','personal'),('accept_license',False),('local_model_trust',False),('mesh','old.glb'),('views',{'front':'a.png'}),('tier','hybrid'),('seed',True),('aux',{})]:
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):anigen.command(dict(self.job(),**{key:value}))
    def test_scoped_models(self):
        m=anigen._lock();self.assertTrue(all(p.startswith('ckpts/') for p in m['model']))
        self.assertNotIn('setup.sh',m['dsine']);self.assertTrue(all(n>0 and len(h) in (40,64) for n,h in m['model'].values()))
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/'source.json';p.write_bytes(b'{"version":1}');b=p.read_bytes()
            anigen._stage(p,d/'copy.json',[len(b),hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()])
            self.assertEqual(b,(d/'copy.json').read_bytes())
            with self.assertRaises(ValueError):anigen._stage(p,d/'unverified.json',[len(b),'0'*64])
            self.assertFalse((d/'unverified.json').exists())
    def test_rgba_not_flat(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'opaque.png';Image.new('RGBA',(16,16),(1,2,3,255)).save(p)
            with self.assertRaisesRegex(ValueError,'transparent background'):anigen.prepare(dict(self.job(),image=str(p)))
    def test_rigged_and_unbound(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'sample.glb'
            miniature(p);r=anigen.validate_output(p);self.assertEqual((r['skinned_vertices'],r['triangles'],r['distinct_influencing_joints']),(3,1,2))
            miniature(p,False)
            with self.assertRaisesRegex(ValueError,'positive influences'):anigen.validate_output(p)
    @unittest.skipUnless(sys.platform.startswith('linux'),'Linux-only provider')
    def test_offline_preflight(self):
        # No network requests; kernel denies creation of the test sockets.
        p=subprocess.run([sys.executable,'-I','-B','-c',"import runpy,sys;runpy.run_path(sys.argv[1])['no_internet']()",str(HERE/'providers'/'anigen_offline.py')],capture_output=True,text=True)
        if p.returncode and 'libseccomp' in p.stderr:self.skipTest('Linux libseccomp unavailable')
        self.assertEqual(p.returncode,0,p.stderr)
