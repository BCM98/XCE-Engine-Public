"""Six-workflow CLI; the legacy routes remain independent."""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from xce.optimal_flow import GOALS,catalog,plan,verify,execute
def load(path):
    p=Path(path)
    if not p.is_file() or p.is_symlink() or p.stat().st_size>2*1024**2:raise ValueError("Chọn JSON cục bộ ≤2 MiB")
    def unique(pairs):
        d=dict(pairs)
        if len(d)!=len(pairs):raise ValueError("Duplicate JSON key")
        return d
    return json.loads(p.read_text(encoding="utf8"),object_pairs_hook=unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError("Invalid JSON constant")))
def main(argv=None):
    p=argparse.ArgumentParser(prog="XCE optimal-flow");q=p.add_subparsers(dest="op",required=True)
    q.add_parser("catalog")
    a=q.add_parser("plan");a.add_argument("goal",choices=GOALS);a.add_argument("--request",required=True);a.add_argument("--save",type=Path)
    a=q.add_parser("verify");a.add_argument("--plan",required=True)
    a=q.add_parser("execute");a.add_argument("--plan",required=True);a.add_argument("--approve",required=True)
    a=p.parse_args(argv)
    try:
        if a.op=="catalog":r=catalog()
        elif a.op=="plan":
            r=plan(a.goal,request=load(a.request))
            if a.save:
                with a.save.open("x",encoding="utf8") as f:json.dump(r,f,ensure_ascii=False,indent=2)
        elif a.op=="verify":r=verify(load(a.plan))
        else:r=execute(load(a.plan),consent_token=a.approve)
        print(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False));return 0
    except (ValueError,TypeError,OSError,RuntimeError,KeyError) as e:
        print(json.dumps({"status":"ERROR","message":str(e)},ensure_ascii=False),file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())
