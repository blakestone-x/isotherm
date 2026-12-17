"""Maintenance for stopped, single-host instances. Treat every backup as secret."""
import contextlib, json, os, shutil
from pathlib import Path
from .core import Catalog, Integrity, encode, sha

@contextlib.contextmanager
def exclusive(path):
    import fcntl
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (path/"service.lock").open("a") as f:
        try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise Integrity("Stop the existing service before maintenance.") from None
        yield

def snapshot(src,dest):
    src,dest=src.resolve(),dest.resolve()
    if src in dest.parents or dest.exists() or not (src/"catalog.db").is_file():
        raise Integrity("Choose a valid stopped instance and a new sibling destination")
    with exclusive(src):
        db=Catalog(src)
        try:
            count=db.check()
            db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            dest.mkdir(mode=0o700)
            shutil.copyfile(src/"catalog.db",dest/"catalog.db")
            for name in ("objects","trials","export.key"):
                p=src/name
                if p.is_symlink(): raise Integrity("Unexpected data link")
                if p.is_file(): shutil.copyfile(p,dest/name)
                if p.is_dir(): shutil.copytree(p,dest/name,symlinks=True)
            snap=Catalog(dest)
            snap.db.execute("DELETE FROM sessions")
            snap.db.close()
            manifest={}
            for f in dest.rglob("*"):
                if f.is_symlink(): raise Integrity("Unexpected data link")
                if f.is_file(): manifest[f.relative_to(dest).as_posix()]=sha(f.read_bytes())
            (dest/"backup.json").write_bytes(encode(manifest))
            return count
        finally: db.db.close()

def restore(src,dest):
    src,dest=src.resolve(),dest.resolve()
    if dest.exists() or src in dest.parents: raise Integrity("Restore only to a new directory")
    if any(f.is_symlink() for f in src.rglob("*")): raise Integrity("Link in backup")
    manifest=json.loads((src/"backup.json").read_bytes())
    actual={f.relative_to(src).as_posix():sha(f.read_bytes()) for f in src.rglob("*")
            if f.is_file() and f!=src/"backup.json"}
    if actual!=manifest or "catalog.db" not in manifest: raise Integrity("Backup mismatch")
    shutil.copytree(src,dest,ignore=shutil.ignore_patterns("backup.json"))
    db=Catalog(dest)
    try:
        count=db.check()
        db.db.execute("DELETE FROM sessions")
        return count
    finally: db.db.close()
