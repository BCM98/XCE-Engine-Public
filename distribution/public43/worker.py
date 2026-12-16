"""Controlled interpreter entry for child jobs on embedded CPython."""
import json, runpy, sys
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path[:0]=[str(root/x) for x in (".","src","scripts","core")]
from public_factory import Factory
fac=Factory(root,json.loads((root/"manifest.json").read_bytes())["target"])
if not fac.valid:
    raise SystemExit("Install the verified Factory runtime first")
sys.path.append(str(fac.folder))
sys.dont_write_bytecode=True
script=Path(sys.argv[1]).resolve()
if script.parent!=root/"scripts" or script.name not in {"produce41.py","flow_g02.py","export_views41.py"}:
    raise SystemExit("Unknown public worker")
sys.argv=sys.argv[1:]
runpy.run_path(str(script),run_name="__main__")
