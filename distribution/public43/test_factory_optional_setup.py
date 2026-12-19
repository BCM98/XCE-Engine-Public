"""Exact packaged Factory/Godot/optional Blender plan; no actual tool downloads."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch, Mock
import importlib, json, re, shutil, sys, tempfile

SOURCE = Path(sys.argv.pop(1)).resolve() if __name__=="__main__" and len(sys.argv)>1 and Path(sys.argv[1]).is_dir() else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SOURCE/"distribution/public43"))
from factory import FactorySetup, retry_download
from package import patch as build_package

class OneConsent(TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.app = Path(temp.name).resolve()/"app"
        shutil.copytree(SOURCE,cls.app,ignore=shutil.ignore_patterns(".git","__pycache__"))
        for name in ("start.py","tools43.py","launcher42.py","launcher.html","vendor_bootstrap.py","manage.py"):
            shutil.copyfile(cls.app/"distribution"/name,cls.app/name)
        build_package(cls.app,{},SOURCE/"distribution/public43/icons/xce.png")
        for name in ("start.py","tools43.py","launcher42.py","vendor_bootstrap.py"):
            p=cls.app/name
            compile(p.read_bytes(),str(p),"exec")
        sys.path.insert(0,str(cls.app))
        cls.addClassCleanup(sys.path.remove,str(cls.app))
        cls.tools_module=importlib.import_module("tools43")

    def setUp(self):
        # Simulate Windows provider discovery only; actual provider plans and approvals.
        self.states=dict(godot="missing",blender="missing")
        self.tools=self.tools_module.Tools(self.app,self.app,[])
        self.tools.locate=lambda tool:None
        self.tools.probe=lambda tool,path: {"state":self.states[tool]}
        self.tools.graphics=lambda:{"state":"present"}
        for p in (patch.object(self.tools_module,"os",SimpleNamespace(name="nt")),
                  patch.object(self.tools_module.platform,"machine",return_value="AMD64"),
                  patch.object(self.tools_module,"prepare",side_effect=AssertionError("real tool I/O forbidden"))):
            p.start();self.addCleanup(p.stop)
        rows=json.loads((SOURCE/"distribution/public43/locks/Windows-x64.json").read_bytes())["wheels"]
        self.wheel_rows=[r for r in rows if r["profile"]=="3D FACTORY"]
        self.events=[]
        self.fails=set()
        self.tools.approve=Mock(wraps=self.tools.approve)
        def apply_tool(name):
            self.events.append(name)
            if name in self.fails:raise OSError("simulated provider failure")
            self.states[name]="present"
        self.tools.install_approved=Mock(side_effect=apply_tool)
        self.wheels=Mock()
        self.wheels.valid=False
        self.wheels.plan.return_value={"plan":"exact-wheels-ticket","wheels":self.wheel_rows}
        def apply_wheels():
            self.events.append("wheels")
            if "wheels" in self.fails:raise OSError("simulated Factory failure")
            self.wheels.valid=True
        self.wheels.install_approved.side_effect=apply_wheels
        self.setup=FactorySetup(self.wheels,self.tools,active=False)

    def approve(self,plan):
        return self.setup.install({"plan":plan["plan"],"consent":True})

    def test_patched_app_and_default_no_optional_install(self):
        html=(self.app/"launcher.html").read_text(encoding="utf-8")
        launch=(self.app/"launcher42.py").read_text(encoding="utf-8")
        self.assertEqual(html.count('id="addonConfirm"'),1)
        self.assertIn('<input type="checkbox" id="addonBlender">',html)
        self.assertEqual(html.count("call('factory-install',{plan,consent:true})"),1)
        self.assertIn("call('factory-cancel',{plan})",html)
        self.assertIn("call('factory-plan',{include_blender:$('addonBlender').checked})",html)
        self.assertIn('type(payload["include_blender"]) is not bool',launch)
        plan=self.setup.plan()
        self.assertFalse(plan["blender_requested"])
        self.assertEqual(len(plan["files"]),6)
        files=[row["file"] for row in plan["files"]]
        self.assertEqual(sum(name.startswith("opencv_") for name in files),1)
        self.assertTrue(all("blender" not in name.lower() for name in files))
        self.assertFalse(self.events)
        self.approve(plan)
        self.assertEqual(self.events,["wheels","godot"])

    def test_one_ticket_for_all_pins_and_existing_tools_reused(self):
        plan=self.setup.plan(include_blender=True)
        rows=plan["files"]
        ids=[r["file"] for r in rows]
        pins=self.tools_module.PINS
        self.assertEqual(ids[-2:],[pins["godot"]["file"],pins["blender"]["file"]])
        for r,p in zip(rows[-2:],[pins["godot"],pins["blender"]]):
            self.assertEqual(r,{k:p[k] for k in ("file","url","bytes","sha256")})
        self.assertEqual(len(set(ids)),7)
        self.assertEqual(sum(r["bytes"] for r in rows),plan["bytes"])
        self.assertIn("download.blender.org/release/",rows[-1]["url"])
        self.assertFalse(self.events)
        self.assertEqual(self.tools.approve.call_count,0)
        self.assertTrue(self.approve(plan)["blender_ready"])
        self.assertEqual(self.events,["wheels","godot","blender"])
        self.assertEqual([r.args[0]["tool"] for r in self.tools.approve.call_args_list],["godot","blender"])
        self.wheels.approve.assert_called_once_with({"plan":"exact-wheels-ticket","consent":True})
        with self.assertRaises(PermissionError):self.approve(plan)
        again=self.setup.plan(include_blender=True)
        self.assertTrue(again["blender_ready"])
        self.assertEqual((again["plan"],again["files"]),(None,[]))

    def test_decline_wrong_ticket_or_partial_continue(self):
        a=self.setup.plan(include_blender=True)
        self.setup.cancel({"plan":a["plan"]})
        with self.assertRaises(PermissionError):self.approve(a)
        b=self.setup.plan(include_blender=True)
        with self.assertRaises(PermissionError):self.setup.install({"plan":b["plan"],"consent":False})
        c=self.setup.plan(include_blender=True)
        with self.assertRaises(PermissionError):self.setup.install({"plan":"different","consent":True})
        self.tools.approve.assert_not_called()
        self.wheels.approve.assert_not_called()
        self.assertFalse(self.events)
        d=self.setup.plan(include_blender=True)
        self.fails={"godot"}
        r=self.approve(d)
        self.assertEqual(r["failed"],["godot"])
        self.assertTrue(r["blender_ready"])
        self.assertFalse(r["godot_ready"])
        self.assertEqual(self.events,["wheels","godot","blender"])
        retry=self.setup.plan(include_blender=True)
        self.assertEqual([row["file"] for row in retry["files"]],[self.tools_module.PINS["godot"]["file"]])

    def test_one_transient_retry_no_hash_retry(self):
        fetch=Mock(side_effect=[TimeoutError(),None]);target=Mock()
        retry_download(fetch,{},target)
        self.assertEqual(fetch.call_count,2)
        target.unlink.assert_called_once_with(missing_ok=True)
        fetch=Mock(side_effect=ValueError("invalid digest"))
        with self.assertRaises(ValueError):retry_download(fetch,{},target)
        self.assertEqual(fetch.call_count,1)

if __name__=="__main__":
    main()
