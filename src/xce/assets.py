"""Write-once content, immutable provenance and resumable job records."""

import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .contracts import AssetManifest

LIMIT = 96 * 1024 * 1024


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def atomic(path: Path, data: str):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False, encoding="utf8") as f:
        f.write(data + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


class Library:
    def __init__(self, root: Path):
        self.root = root
        self.objects = root / "objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "catalog.sqlite", timeout=5)
        if self.db.execute("pragma user_version").fetchone()[0] not in (0, 1):
            raise ValueError("unsupported catalog version")
        self.db.executescript("""
  CREATE TABLE IF NOT EXISTS assets(hash TEXT PRIMARY KEY,meta TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,spec TEXT NOT NULL,state TEXT NOT NULL,attempt INTEGER NOT NULL);
  CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,job TEXT NOT NULL,stamp TEXT NOT NULL,state TEXT NOT NULL,detail TEXT NOT NULL);
  PRAGMA user_version=1;
  """)

    def close(self):
        self.db.close()

    def asset(self, key: str) -> AssetManifest:
        row = self.db.execute("select meta from assets where hash=?", (key,)).fetchone()
        if not row:
            raise ValueError("asset not registered")
        m = AssetManifest.model_validate_json(row[0])
        if m.sha256 != key or digest(self.objects / m.sha256) != key:
            raise ValueError("source integrity failed")
        return m

    def ingest(
        self, path: Path, license: str, origin: str, category: str = "image", provenance="unknown"
    ) -> AssetManifest:
        if not path.is_file() or path.stat().st_size > LIMIT:
            raise ValueError("invalid source size or path")
        with tempfile.TemporaryDirectory(dir=self.objects) as tmp:
            copy = Path(tmp) / "data"
            with path.open("rb") as src, copy.open("wb") as dst:
                while chunk := src.read(1024 * 1024):
                    if dst.tell() + len(chunk) > LIMIT:
                        raise ValueError("oversize source")
                    dst.write(chunk)
            key = digest(copy)
            m = AssetManifest.model_validate(
                {
                    "version": "1.0",
                    "sha256": key,
                    "kind": "source",
                    "license": license,
                    "origin": origin,
                    "revision": 1,
                    "category": category,
                    "provenance": provenance,
                    "parents": [],
                }
            )
            try:
                os.link(copy, self.objects / key)
            except FileExistsError:
                pass
            with self.db:
                self.db.execute(
                    "insert or ignore into assets values(?,?)", (key, m.model_dump_json())
                )
            if self.asset(key) != m:
                raise ValueError("same content, conflicting provenance")
            return m

    def find(self, term: str):
        return [
            json.loads(r[0])
            for r in self.db.execute(
                "select meta from assets where instr(lower(meta),lower(?)) order by hash", (term,)
            )
        ]

    def event(self, job, state, detail=""):
        with self.db:
            self.db.execute("update jobs set state=? where id=?", (state, job))
            self.db.execute(
                "insert into events(job,stamp,state,detail) values(?,?,?,?)",
                (job, datetime.now(UTC).isoformat(), state, detail),
            )

    def history(self, job):
        return self.db.execute(
            "select stamp,state,detail from events where job=? order by seq", (job,)
        ).fetchall()
