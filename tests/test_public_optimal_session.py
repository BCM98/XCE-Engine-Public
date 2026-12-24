"""Local public session: explicit consent, no implicit execution, immutable input."""
import hashlib
from pathlib import Path
import tempfile
import time
import unittest
from PIL import Image
from xce.public_optimal_session import Session

class PublicSessionTest(unittest.TestCase):
    def test_normalize(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);source=p/"input.png";out=p/"new-output"
            Image.new("RGB",(64,32),(15,25,35)).save(source)
            before=hashlib.sha256(source.read_bytes()).hexdigest()
            session=Session()
            goals=session.action("optimal-catalog",{})["goals"]
            self.assertEqual(len(goals),6)
            self.assertNotIn("humanoit-period-fit",{r["id"] for g in goals for r in g["routes"]})
            v=session.action("optimal-plan",{"goal":"2d","request":{
               "route":"2d-normalize","image":str(source),"output":str(out),"license":"CC0-1.0","origin":"synthetic test"}})
            self.assertEqual(v["plan"]["status"],"READY")
            self.assertFalse(out.exists())
            self.assertEqual(v,session.action("optimal-verify",{"plan_id":v["plan_id"]}))
            req={"plan_id":v["plan_id"],"approve":v["plan"]["plan_hash"],"confirm":True}
            for q in ({**req,"confirm":False},{**req,"approve":"wrong"},{**req,"argv":["command"]}):
                with self.assertRaises(ValueError):session.action("optimal-execute",q)
            with self.assertRaises(ValueError):session.action("optimal-execute",req,legacy_busy=True)
            j=session.action("optimal-execute",req)
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                r=session.action("optimal-status",j)
                if r["state"]!="running":break
                time.sleep(.05)
            self.assertEqual(r["state"],"complete",r)
            self.assertEqual(r["result"]["status"],"COMPLETE",r)
            self.assertTrue(out.is_dir())
            self.assertEqual(before,hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertFalse(session.busy())
if __name__=="__main__":unittest.main()
