"""Offline setup test. Read cached wheels only; never install real user tools.

    python3.12 -I -B distribution/public43/verify_factory.py /cache/with/factory/wheels
"""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factory

def require(ok):
    if not ok:
        raise RuntimeError("Factory setup policy failed")

def test(cache,platform):
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp).resolve()
        lock=HERE/"locks"/(platform+".json")
        config=base/"distribution/locks"
        config.mkdir(parents=True)
        shutil.copyfile(lock,config/lock.name)
        calls=[]
        def mirror(row,target):
            calls.append(row["file"])
            shutil.copyfile(cache/row["file"],target)
        with patch.object(Path,"home",return_value=base), patch.dict(os.environ,{"LOCALAPPDATA":str(base/"Local")}), patch.object(factory,"fetch",mirror):
            app=factory.Factory(base,platform)
            def refusal(action):
                try:
                    app.install(action)
                except PermissionError:
                    return
                raise RuntimeError("Unapproved changes")
            for consent in (False,1,"yes",None):
                plan=app.plan()
                refusal({"plan":plan["plan"],"consent":consent})
                refusal({"plan":plan["plan"],"consent":True})
            p=app.plan()
            app.expires=0
            refusal({"plan":p["plan"],"consent":True})
            require(not calls and not app.folder.exists())
            p=app.plan()
            payload={"plan":p["plan"],"consent":True}
            require(app.install(payload)["installed"] and len(calls)==5)
            refusal(payload)
            require(factory.Factory(base,platform).valid)
            (app.folder/"extra-file").write_bytes(b"unreviewed")
            require(not factory.Factory(base,platform).valid)
            require(len(calls)==5)
        print(platform, "PASS: no network, deny, replay, expiry, approved inventory, tamper rejection")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache",type=Path)
    for target in ("Windows-x64","macOS-arm64","macOS-x64"):
        test(parser.parse_args().cache,target)
