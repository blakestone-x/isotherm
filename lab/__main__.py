"""Isotherm local command line."""
import argparse, json, os, sys, tempfile, time, zipfile, io
from pathlib import Path
os.umask(0o077)
for k in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[k]="1"
sys.dont_write_bytecode=True
from . import __version__
from .core import ROOT, Catalog, Integrity, FIXTURES, CASES, sha, uid
from .service import Jobs, fixture, import_scan, require_result, trial
from .ops import exclusive, snapshot, restore

def run_example(out,name):
    from .evidence import bundle,verify
    with tempfile.TemporaryDirectory() as tmp:
        db=Catalog(Path(tmp)/"data")
        with db.tx():
            l=db.lookup(db.bootstrap())["lab"]
            p=db.projects(l)[0]["id"]
        jobs=Jobs(db)
        try:
            if name in FIXTURES:
                a=import_scan(db,l,p,*fixture(name))
                model="reference" if a["report"]["outcome"]=="ready" else "intake"
                r=jobs.submit(l,p,model,a["id"])
            else: r=jobs.submit(l,p,name,None)
            while jobs.active: time.sleep(.05)
            row=require_result(db,l,p,r["id"])
            d=row["result"]
            data=bundle(db,l,p,r["id"])
            folder=out if out else Path(tmp)/"evidence"
            folder.mkdir(mode=0o700,parents=True,exist_ok=False)
            # Only extract archives just created in this process.
            with zipfile.ZipFile(io.BytesIO(data)) as z: z.extractall(folder)
            check=verify(folder)
            return {**check,"name":name,"power":d.get("power"),"power_aw":d.get("power_aw"),
                    "decision":d["reason"],"next_test":d["next_test"],
                    "retained":str(folder) if out else False}
        finally:
            jobs.shutdown()
            db.db.close()

def main():
    parser=argparse.ArgumentParser(prog="python -m lab",description=__doc__)
    parser.add_argument("--version",action="version",version=__version__)
    parser.add_argument("--data",type=Path,default=ROOT/".local")
    cmds=parser.add_subparsers(dest="cmd",required=True)
    web=cmds.add_parser("serve")
    web.add_argument("--mode",default="local")
    web.add_argument("--port",type=int,default=8765)
    web.add_argument("--host",default="127.0.0.1",choices=["127.0.0.1"])
    example=cmds.add_parser("replay")
    example.add_argument("--case",default="clean",choices=FIXTURES+CASES)
    example.add_argument("--out",type=Path)
    check=cmds.add_parser("verify")
    check.add_argument("folder",type=Path)
    check.add_argument("--fingerprint")
    for name in ("backup","restore"): cmds.add_parser(name).add_argument("folder",type=Path)
    cmds.add_parser("inventory")
    invite=cmds.add_parser("ticket")
    invite.add_argument("project")
    invite.add_argument("--role",choices=["owner","analyst","operator","reviewer"],default="reviewer")
    invite.add_argument("--port",type=int,default=8765)
    cmds.add_parser("test")
    args=parser.parse_args()
    if args.cmd=="serve":
        import uvicorn
        from .api import create_app,limit
        limit(args.mode)
        with exclusive(args.data):
            app=create_app(args.data,args.mode,args.port)
            print(f"Isotherm {__version__}   |   Open http://127.0.0.1:{args.port}   |   Synthetic local only",flush=True)
            uvicorn.run(app,host=args.host,port=args.port,access_log=False,log_level="warning",
                        proxy_headers=False,limit_concurrency=16)
    elif args.cmd=="test":
        import unittest
        suite=unittest.defaultTestLoader.discover(str(ROOT/"tests"),top_level_dir=str(ROOT))
        if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful(): sys.exit(1)
    elif args.cmd=="replay": print(json.dumps(run_example(args.out,args.case),indent=2))
    elif args.cmd=="verify":
        from .evidence import verify
        print(json.dumps(verify(args.folder,args.fingerprint),indent=2))
    elif args.cmd=="backup": print("Verified events copied",snapshot(args.data,args.folder))
    elif args.cmd=="restore": print("Verified events restored",restore(args.folder,args.data))
    else:
        if not (args.data/"catalog.db").is_file(): raise ValueError("No local catalog at this path")
        db=Catalog(args.data)
        with db.tx():
            if args.cmd=="inventory":
                for row in db.db.execute("SELECT * FROM events WHERE kind='Project'"):
                    project=db.decode(row)
                    print(project["id"],project["name"])
            else:
                row=db.db.execute("SELECT lab FROM events WHERE kind='Project' AND id=?",(args.project,)).fetchone()
                if not row: raise ValueError("Unknown project")
                token=db.session(row["lab"],args.project,args.role,ticket=True,ttl=300)
                print(f"Single use, private, 5 min   http://127.0.0.1:{args.port}/?ticket={token}")
        db.db.close()

if __name__=="__main__":
    try: main()
    except (ValueError,RuntimeError,KeyError,OSError,LookupError,TypeError) as e:
        sys.exit(f"Stopped. {e or 'No completed result. Verify runtime, input and worker status.'}")
