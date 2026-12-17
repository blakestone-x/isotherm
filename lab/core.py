"""Tenant-scoped immutable event records and byte store."""
import contextlib, hashlib, json, os, platform, secrets, sqlite3, tempfile, threading, time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from . import __version__

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("Lab","Project","Device","Instrument","Calibration","Acquisition","Transform",
         "Model","Run","Finding","Review","BlindTest","Export")
CASES = ("voltage-002","voltage-003","equal-scan","harmonic","flat","conflict","cycles","controls")
FIXTURES = ("clean","ambiguous","deceptive","asymmetric-a","asymmetric-b")
MODEL = {"id":"reference/1","calibration_mK":8,"cold_mK":16,"hot_mK":32,
         "bias_kBTcold":1.28,"leak":"2.752e-8 W/K^5.709 per island to cold bath",
         "benchmark":0.316346711370206,"external_modes_per_lead":1,
         "energy":"ueV relative to crossing","conductance":"e^2/h",
         "policy":"fixed-grid convergence, multi-start, full-state refits, no certified power interval"}
QUOTA = 512 * 1024**2

def encode(obj) -> bytes:
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sha(data:bytes) -> str:
    return hashlib.sha256(data).hexdigest()
def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")
def uid() -> str:
    return secrets.token_hex(16)
def source_files():
    for d in ("lab","reference"):
        for p in sorted((ROOT/d).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py",".json",".csv",".txt"):
                yield p.relative_to(ROOT).as_posix(),p
def provenance():
    src={n:sha(p.read_bytes()) for n,p in source_files()}
    env={n:metadata.version(n) for n in ("numpy","scipy","cryptography","fastapi","pydantic","uvicorn","reportlab")}
    env.update(python=platform.python_version(),system=platform.system(),arch=platform.machine(),
               openblas_threads=1,omp_threads=1)
    return {"version":__version__,"source_sha256":sha(encode(src)),"environment":env}

class Integrity(ValueError):
    """Record or byte stream cannot be verified."""

class Catalog:
    """One process per directory. Append-only event rows and separate expiring sessions."""
    def __init__(self,path:Path):
        path.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.base=path.resolve()
        self.lock=threading.RLock()
        self.db=sqlite3.connect(self.base/"catalog.db",check_same_thread=False,timeout=5,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        if self.db.execute("PRAGMA user_version").fetchone()[0] not in (0,1):
            raise Integrity("Unsupported catalog schema. Restore with the matching release.")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS events(
         seq INTEGER PRIMARY KEY, lab TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL,
         id TEXT NOT NULL, version INTEGER NOT NULL, body BLOB NOT NULL, checksum TEXT NOT NULL,
         UNIQUE(lab,project,kind,id,version));
        CREATE INDEX IF NOT EXISTS by_kind ON events(lab,project,kind,seq);
        CREATE TRIGGER IF NOT EXISTS immutable BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        CREATE TRIGGER IF NOT EXISTS retain BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        CREATE TABLE IF NOT EXISTS sessions(
         token TEXT PRIMARY KEY,lab TEXT,project TEXT,role TEXT,subject TEXT,expires REAL,ticket INTEGER);
        PRAGMA user_version=1;
        """)
    @contextlib.contextmanager
    def tx(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def put(self,lab,project,kind,id,obj):
        assert kind in KINDS
        v=self.db.execute("SELECT COALESCE(MAX(version),0) FROM events WHERE lab=? AND project=? AND kind=? AND id=?",
                          (lab,project,kind,id)).fetchone()[0]+1
        body=encode({**obj,"schema":kind+"/1","version":v,"id":id,"lab_id":lab,"project_id":project})
        self.db.execute("INSERT INTO events(lab,project,kind,id,version,body,checksum) VALUES(?,?,?,?,?,?,?)",
                        (lab,project,kind,id,v,body,sha(body)))
        return json.loads(body)

    @staticmethod
    def decode(row):
        if row is None: return None
        if sha(row["body"])!=row["checksum"]: raise Integrity("Record checksum mismatch")
        item=json.loads(row["body"])
        if (row["lab"],row["project"],row["kind"]+"/1",row["id"],row["version"]) != (
                item["lab_id"],item["project_id"],item["schema"],item["id"],item["version"]):
            raise Integrity("Record scope mismatch")
        return item

    def get(self,l,p,k,i):
        return self.decode(self.db.execute(
            "SELECT * FROM events WHERE lab=? AND project=? AND kind=? AND id=? ORDER BY version DESC LIMIT 1",
            (l,p,k,i)).fetchone())
    def items(self,l,p,k):
        rows=self.db.execute("""SELECT * FROM events WHERE lab=? AND project=? AND kind=? AND seq IN
         (SELECT MAX(seq) FROM events WHERE lab=? AND project=? AND kind=? GROUP BY id) ORDER BY seq DESC""",
         (l,p,k,l,p,k))
        return [self.decode(row) for row in rows]
    def projects(self,l,scope=""):
        return [self.decode(x) for x in self.db.execute(
            "SELECT * FROM events WHERE kind='Project' AND lab=? AND (?='' OR project=?) ORDER BY seq",
            (l,scope,scope))]
    def project(self,l,name):
        p=uid()
        return self.put(l,p,"Project",p,{"name":name,"created":now()})
    def session(self,l,p="",role="owner",subject=None,ticket=False,ttl=28800):
        key=secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?)",
                        (sha(key.encode()),l,p,role,subject or uid(),time.time()+ttl,int(ticket)))
        return key
    def lookup(self,key,ticket=False):
        rec=self.db.execute("SELECT * FROM sessions WHERE token=? AND ticket=? AND expires>?",
                            (sha(key.encode()),int(ticket),time.time())).fetchone()
        if rec and ticket: self.db.execute("DELETE FROM sessions WHERE token=?",(rec["token"],))
        return dict(rec) if rec else None
    def bootstrap(self):
        l=uid()
        self.put(l,"","Lab",l,{"name":"Local synthetic lab","created":now()})
        self.project(l,"Transport controls")
        return self.session(l)
    def objects(self,l,p):
        return self.base/"objects"/l/p
    def store(self,l,p,data:bytes):
        folder=self.objects(l,p)
        folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        key=sha(data)
        path=folder/key
        if path.exists():
            self.read(l,p,key)
            return key
        if sum(x.stat().st_size for x in folder.iterdir())+len(data)>QUOTA:
            raise Integrity("Project exceeds 512 MiB. Archive this project before continuing.")
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp.name,0o400)
        os.replace(tmp.name,path)
        return key
    def read(self,l,p,key):
        if len(key)!=64 or any(c not in "0123456789abcdef" for c in key):
            raise Integrity("Malformed object id")
        path=self.objects(l,p)/key
        if path.is_symlink() or not path.is_file(): raise Integrity("Missing evidence object")
        data=path.read_bytes()
        if sha(data)!=key: raise Integrity("Changed evidence object")
        return data
    def check(self):
        with self.lock:
            if self.db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                raise Integrity("Corrupt catalog")
            count=0
            for row in self.db.execute("SELECT * FROM events"):
                rec=self.decode(row)
                for key in rec.get("objects",{}).values():
                    self.read(rec["lab_id"],rec["project_id"],key)
                count+=1
            return count
