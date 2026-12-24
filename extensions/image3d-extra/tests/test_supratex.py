import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from providers import supratex as mod


class SupraTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name).resolve()
        self.repo, self.model, self.out = d/'repo', d/'model', d/'out'
        for path in (self.repo, self.model, self.out):
            path.mkdir()
        e = self.repo/'scripts/run_example.py'
        e.parent.mkdir()
        e.write_text('# contract fixture only\n')
        self.image = d/'sprite.png'
        im = Image.new('RGBA', (4, 4), 'red')
        im.putpixel((0, 0), (0, 0, 0, 0))
        im.save(self.image)
        self.job = {'repo': self.repo, 'model': self.model, 'output': self.out,
                    'image': self.image, 'python': sys.executable, 'tier': 'medium', 'seed': 13,
                    'use_case': 'noncommercial-research', 'accept_license': True, 'mesh': None}

    def test_catalog_is_explicit_about_licenses_and_pins(self):
        s = mod.spec()
        self.assertEqual(s['allowed_uses'], ['noncommercial-research'])
        self.assertFalse(s['source']['allow_download'])
        self.assertFalse(s['license']['commercial_allowed'])
        self.assertEqual(len(s['model_files']), len(set(s['model_files'])))
        self.assertEqual(len(s['model_files']), 54)
        self.assertTrue(all(w['path'].startswith('project/') and len(w['sha256']) == 64
                            and mod.MODEL_REVISION in w['url'] for w in s['weights']))
        self.assertEqual(sum(x['bytes'] for x in s['weights']), 8514165326)
        self.assertEqual(s['payload_bytes'], 65048789536)
        self.assertTrue(next(x for x in s['dependencies'] if x['id'] == 'dino')['gated'])

    def test_no_product_or_personal_inference_or_unapproved_use(self):
        for case, opt in [('commercial', True), ('personal', True),
                          ('noncommercial-research', False), ('noncommercial-research', 1)]:
            with self.subTest(case=case, opt=opt), self.assertRaisesRegex(ValueError, 'restricted'):
                mod.command(dict(self.job, use_case=case, accept_license=opt))

    def test_commands_are_fixed_and_tiers_use_native_sizes(self):
        for tier, (tex, polys) in mod.TIERS.items():
            cmd = mod.command(dict(self.job, tier=tier))
            self.assertEqual(cmd[:2], [sys.executable, str(self.repo/'scripts/run_example.py')])
            self.assertEqual(cmd[cmd.index('--texture-size')+1], str(tex))
            self.assertEqual(cmd[cmd.index('--decimation-target')+1], str(polys))
            self.assertIn(int(cmd[cmd.index('--texture-size')+1]), {1024, 2048, 4096})
            self.assertIn(str(self.out/'model.glb'), cmd)
            self.assertNotIn('--dual-view', cmd)
            self.assertNotIn('--rmbg-model', cmd)
        self.assertFalse((self.out / mod.BINDINGS).exists())   # planning never writes
        for kw in (dict(tier='unknown'), dict(seed=True), dict(mesh=self.image), dict(views={'back': self.image}), dict(aux={'code': self.repo})):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                mod.command(dict(self.job, **kw))

    def test_job_plan_before_source_staging(self):
        out = self.out/'new-job'
        cmd = mod.command(dict(self.job, repo=out/'_repo', output=out))
        self.assertEqual(cmd[1], str(out/'_repo/scripts/run_example.py'))
        self.assertFalse(out.exists())

    def test_unverified_or_partial_receipt_is_rejected(self):
        folder = self.out/'model_work'
        folder.mkdir()
        q = folder/'run.json'
        with self.assertRaisesRegex(ValueError, 'receipt'):
            mod.collect(self.job)
        expected = dict(status='complete', stage='complete', output=str(self.out/'model.glb'),
                        input=str(self.image), seed=13, material_backend='qwen-image',
                        material_seed=42, dual_view=False)
        for key, value in [('status','failed'), ('input','other'), ('seed',1)]:
            q.write_text(json.dumps({**expected,key:value}))
            with self.assertRaisesRegex(ValueError, 'receipt'):
                mod.collect(self.job)
        q.write_text(json.dumps(expected))
        mod.collect(self.job)

    def test_rgba_foreground_policy_fails_closed(self):
        for mode, color in [('RGB', 'red'), ('RGBA', (3, 4, 5, 255)), ('RGBA', (3, 4, 5, 0))]:
            Image.new(mode, (4, 4), color).save(self.image)
            with self.subTest(mode=mode, color=color), self.assertRaisesRegex(ValueError, 'RGBA|alpha'):
                mod.command(self.job)

    def test_sha_git_oid_and_link_boundary(self):
        p = self.model/'small'
        p.write_bytes(b'abc')
        for row in [dict(path='small', bytes=3, sha256=hashlib.sha256(b'abc').hexdigest()),
                    dict(path='small', bytes=3, git_blob_sha1=hashlib.sha1(b'blob 3\0abc').hexdigest())]:
            self.assertEqual(mod._verify_row(self.model, row), p)
        row = dict(path='small', bytes=3, sha256='0'*64)
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            mod._verify_row(self.model, row)
        dest = self.model/'link'
        dest.symlink_to(self.image)
        with self.assertRaisesRegex(ValueError, 'externally linked'):
            mod._verify_row(self.model, dict(path='link', bytes=self.image.stat().st_size, sha256='0'*64))

    def test_binding_does_not_trust_models_json_or_extras(self):
        # Synthetic tiny files exercise real staging, never stand in for GPU weights.
        runtime = self.repo/'deployment/runtime'
        for path in ['geometry/pipeline.json', 'qwen/README', 'naf/hubconf.py']:
            t = runtime/path
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text('safe fixture')
        fake = []
        for name in ['project/completion/config.json', mod._PRIMARY, 'external/moge2/model.pt',
                     'external/geometry/ckpts/keep.json', 'external/naf/naf_release.pth', 'external/dino/config.json']:
            p = self.model/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b'abc')
            fake.append(dict(path=name, bytes=3, sha256=hashlib.sha256(b'abc').hexdigest()))
        (self.model/'models.json').write_text('{"qwen_runtime":"do-not-use"}')
        (self.model/'external/geometry/rogue.py').write_text('unused')
        with mock.patch.object(mod, '_pins', return_value={'project': fake, 'external': []}):
            self.assertEqual(mod.prepare(self.job)['pinned_model_files'], len(fake))
        private = self.out/mod.BINDINGS
        config = json.loads((private/'models.json').read_bytes())
        self.assertEqual(config['qwen_runtime'], str(runtime/'qwen'))
        self.assertFalse((private/'external/geometry/rogue.py').exists())
        self.assertFalse((private/'geometry/rogue.py').exists())
        self.assertEqual((private/'geometry/ckpts/keep.json').read_bytes(), b'abc')
        self.assertEqual((private/'torch/hub/checkpoints/naf_release.pth').read_bytes(), b'abc')
        self.assertEqual((private/'geometry/dino/config.json').read_bytes(), b'abc')


if __name__ == '__main__':
    unittest.main()
