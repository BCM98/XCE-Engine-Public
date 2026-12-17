"""Single-worker, replayable job queue with immutable successful exports."""

import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from PIL import __version__ as pillow_version

from . import __version__, image
from .assets import Library, atomic, canonical, digest, fingerprint
from .contracts import ExportManifest, FormulaSpec, JobSpec

NORMALIZE = FormulaSpec(
    version="1.0",
    formula_id="normalize",
    revision="1.0.0",
    input_schema="JobSpec",
    output_schema="ExportManifest",
    dependencies=["Pillow"],
    conditions="single sRGB-compatible image",
    limits="8192 px per axis, no ICC or animation",
    tests=["tests/integration/test_jobs.py"],
    status="REVIEW_REQUIRED",
)
REGISTRY = {(NORMALIZE.formula_id, NORMALIZE.revision): (NORMALIZE, image.output)}


MATTE = NORMALIZE.model_copy(
    update={
        "formula_id": "matte",
        "conditions": "alpha, gray mask or explicit key",
        "limits": "foreground only, no inferred anatomy or occluded parts",
        "tests": ["tests/regression/test_matte.py"],
    }
)
REGISTRY[MATTE.formula_id, MATTE.revision] = (MATTE, image.matte)
MATTE_DESPILL = MATTE.model_copy(
    update={
        "revision": "1.1.0",
        "conditions": "same matte as 1.0.0; local edge correction on strong green keys",
        "tests": ["tests/regression/test_despill.py"],
    }
)
REGISTRY[MATTE_DESPILL.formula_id, MATTE_DESPILL.revision] = (MATTE_DESPILL, image.matte)


def identity(spec: JobSpec):
    formula, _ = REGISTRY[spec.formula_id, spec.revision]
    return fingerprint([spec.model_dump(), formula.model_dump(), pillow_version, __version__])


def verify(folder: Path) -> ExportManifest:
    if folder.is_symlink() or (folder / "manifest.json").is_symlink():
        raise ValueError("linked export")
    manifest = ExportManifest.model_validate_json((folder / "manifest.json").read_bytes())
    required = {"normalize": {"rgba.png"}, "matte": {"rgba.png", "mask.png", "analysis.json"}}
    if manifest.recipe != REGISTRY.get(
        (manifest.recipe.formula_id, manifest.recipe.revision), (None, None)
    )[0] or set(manifest.files) != required.get(manifest.recipe.formula_id):
        raise ValueError("recipe or deliverable mismatch")
    if manifest.qa.technical != "TECH_PASS" or manifest.qa.art != "ART_REVIEW_REQUIRED":
        raise ValueError("invalid automated gate")
    if {p.name for p in folder.iterdir()} != set(manifest.files) | {"manifest.json"}:
        raise ValueError("unexpected file set")
    for name, key in manifest.files.items():
        if (folder / name).is_symlink() or digest(folder / name) != key:
            raise ValueError("artifact digest mismatch")
    if image.inspect(folder, (manifest.width, manifest.height)) != manifest.qa:
        raise ValueError("pixel QA failed")
    return manifest


class JobError(ValueError):
    """A failure confined to one job; other queued jobs can still run."""


class Engine:
    def __init__(self, db: Library):
        self.lib = db
        self.out = db.root / "exports"
        self.out.mkdir(exist_ok=True)

    def enqueue(self, spec: JobSpec) -> str:
        if (spec.formula_id, spec.revision) not in REGISTRY:
            raise ValueError("unregistered formula")
        key = identity(spec)
        with self.lib.db:
            cur = self.lib.db.execute(
                "insert or ignore into jobs values(?,?,'QUEUED',0)", (key, spec.model_dump_json())
            )
        if cur.rowcount:
            self.lib.event(key, "QUEUED")
        return key

    def work(self, key: str) -> Path:
        # Separate lock database permits durable event checkpoints during the job.
        with closing(sqlite3.connect(self.lib.root / "worker.sqlite", timeout=0)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            try:
                return self._work(key)
            finally:
                lock.rollback()

    def _blocked(self, key: str, reason: str) -> JobError:
        self.lib.event(key, "BLOCKED", reason[:256])
        return JobError(reason)

    def _work(self, key: str) -> Path:
        conn = self.lib.db
        row = conn.execute("select spec,state,attempt from jobs where id=?", (key,)).fetchone()
        if not row:
            raise ValueError("unknown job")
        try:
            spec = JobSpec.model_validate_json(row[0])
        except ValueError as exc:
            raise self._blocked(key, "invalid stored job specification") from exc
        if (spec.formula_id, spec.revision) not in REGISTRY or identity(spec) != key:
            raise self._blocked(key, "version changed, enqueue a new job")
        final = self.out / key
        try:
            inputs = [self.lib.asset(k) for k in [spec.source, spec.mask] if k]
        except (ValueError, FileNotFoundError) as exc:
            raise self._blocked(key, str(exc)) from exc
        if final.exists():
            try:
                check = verify(final)
            except (
                ValueError, FileNotFoundError, UnidentifiedImageError, Image.DecompressionBombError
            ) as exc:
                raise self._blocked(key, "invalid cached output") from exc
            if (
                check.job != key
                or check.inputs != inputs
                or check.recipe != REGISTRY[spec.formula_id, spec.revision][0]
            ):
                raise self._blocked(key, "provenance mismatch")
            receipts = conn.execute(
                "select detail from events where job=? and state='DONE' order by seq desc limit 1",
                (key,),
            ).fetchone()
            receipt = digest(final / "manifest.json")
            if receipts and receipts[0] != receipt:
                raise self._blocked(key, "manifest mismatch")
            self.lib.event(key, "DONE", receipt)
            return final
        if row[2] >= 3:
            raise self._blocked(key, "retry limit reached")
        with conn:
            conn.execute("update jobs set attempt=attempt+1 where id=?", (key,))
        self.lib.event(key, "RUNNING")
        try:
            formula, execute = REGISTRY[spec.formula_id, spec.revision]
            with tempfile.TemporaryDirectory(dir=self.out, prefix=".stage-") as tmp:
                stage = Path(tmp)
                src = image.read(self.lib.objects / spec.source)
                size = execute(
                    src, spec, stage, self.lib.objects / spec.mask if spec.mask else None
                )
                qa = image.inspect(stage, size)
                if qa.technical != "TECH_PASS":
                    raise ValueError("TECH_FAIL: empty or invalid output")
                manifest = ExportManifest(
                    version="1.0",
                    job=key,
                    recipe=formula,
                    inputs=inputs,
                    files={p.name: digest(p) for p in stage.iterdir()},
                    width=size[0],
                    height=size[1],
                    provenance="upscaled" if spec.scale > 1 else inputs[0].provenance,
                    qa=qa,
                )
                atomic(stage / "manifest.json", canonical(manifest.model_dump()))
                verify(stage)
                os.rename(stage, final)
            self.lib.event(key, "DONE", digest(final / "manifest.json"))
            return final
        except Exception as exc:
            state = "BLOCKED" if str(exc).startswith("BLOCKED:") else "FAILED"
            self.lib.event(key, state, type(exc).__name__ + ": " + str(exc)[:256])
            if isinstance(exc, (ValueError, UnidentifiedImageError, Image.DecompressionBombError)):
                raise JobError(str(exc)) from exc
            raise

    def drain(self):
        rows = self.lib.db.execute(
            "select id from jobs where state in ('QUEUED','RUNNING') order by rowid"
        ).fetchall()
        completed: list[Path] = []
        failures: list[tuple[str, str]] = []
        for (key,) in rows:
            try:
                completed.append(self.work(key))
            except JobError as exc:
                failures.append((key, str(exc)))
        if failures:
            job, reason = failures[0]
            raise JobError(
                f"drain completed {len(completed)} job(s), {len(failures)} failed; "
                f"first failure {job}: {reason}"
            )
        return completed
