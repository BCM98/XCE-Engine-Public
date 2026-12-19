"""Build and verify an XCE master, engine handoff, and optional sprite packages."""

import argparse
import json
import os
import platform
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from importlib.metadata import distributions
from pathlib import Path
from zipfile import BadZipFile

from premium41.master import IDENTITY_PRESETS, RIG_BONE_TIERS, ROOT, Edit, Plan, inventory, verify
from premium41.face_reference import FACE_CHOICES, FACE_REF, FACE_TRIAL, effective_edit
from premium41.proportion_config import load_proportion_recipe
from pydantic import ValidationError

from xce.animation_preset import load_preset
from xce.assets import digest, fingerprint
from xce.contracts import Hash
from xce.handoff42 import ARCHIVE
from xce.handoff42 import create as create_handoff
from xce.handoff42 import verify as verify_handoff
from xce.platform42 import executable, graphics_context, policy, spawn_options, stop_tree
from xce.universal import inspect
from xce.workflow40 import Empty, Tool, TransientError, linked, run


class RenderInput(Empty):
    render_key: Hash


# These modules do not change the source character, rig, or GLB/engine import.
RENDER_ONLY_SOURCES = frozenset({
    "scripts/premium41/outputs.py", "scripts/premium41/render.py", "scripts/export_views41.py",
})
RENDER_ONLY_DEPENDENCIES = frozenset({"glcontext", "moderngl"})
CPU_ENV = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")
RENDER_ENV = (
    "LIBGL_ALWAYS_SOFTWARE", "GALLIUM_DRIVER", "MESA_LOADER_DRIVER_OVERRIDE",
    "MESA_GL_VERSION_OVERRIDE", "EGL_PLATFORM", "DRI_PRIME", "NVIDIA_VISIBLE_DEVICES",
    "GLCONTEXT_WIN_LIBGL",
)


def worker(script, args, stop, timeout):
    start = time.monotonic()
    with subprocess.Popen(
        [sys.executable, ROOT / "scripts" / script, *args],
        **spawn_options(),
        stdout=sys.stderr,
    ) as proc:
        try:
            while proc.poll() is None:
                if stop.exists():
                    raise InterruptedError("cancelled")
                if time.monotonic() - start > timeout:
                    raise TimeoutError("production deadline")
                time.sleep(0.15)
        finally:
            if proc.poll() is None:
                stop_tree(proc)
        if proc.returncode == 75:
            raise TransientError("temporary worker failure")
        if proc.returncode:
            raise ValueError(f"{script} failed ({proc.returncode})")


def check(master, views, record=None, pin=None):
    pin = pin or digest(master / "SHA256SUMS")
    record = record or verify(master, pin)
    index = json.loads((views / "index.json").read_bytes())
    if index["master_inventory"] != pin or index["character_id"] != record.character_id:
        raise ValueError("unrelated views")
    count = 0
    for batch in index["packages"]:
        if batch["file"] != f"views-{count:03}.zip":
            raise ValueError("unexpected batch")
        obj = inspect(views / batch["file"], batch["sha256"])
        if obj.inputs["inventory"] != pin or obj.inputs["glb"] != record.glb:
            raise ValueError("wrong master")
        for v in obj.views:
            if v.slot != f"view-{count:03}" or v.image != digest(master / (v.slot + ".png")):
                raise ValueError("changed frame")
            count += 1
    if count != record.plan.count:
        raise ValueError("incomplete export")
    return {
        "profile": record.character_id,
        "inventory": pin,
        "views": count,
        "glb": record.glb,
        "art": record.art,
        "index": digest(views / "index.json"),
        "sprite_omissions": ["geometry", "rig", "motion", "depth"],
        "master": str(master),
        "packages": str(views),
    }


class EditInputError(ValueError):
    """Safe, generic edit-validation message for the CLI."""


def resolve_edit(profile, raw, rig_bones=None, animation=None, identity=None, proportions=None,
                 face_reference=None):
    try:
        edit = Edit.model_validate_json(raw) if raw is not None else Edit(profile=profile)
    except ValidationError as exc:
        raise EditInputError(
            "Invalid edit JSON. Rig, identity and motion must use supported values for the profile."
        ) from exc
    if edit.profile != profile:
        raise EditInputError("Edit JSON profile does not match the selected profile.")
    resolved = edit
    if rig_bones is not None:
        try:
            resolved = resolved.with_rig_bones(rig_bones)
        except ValidationError as exc:
            raise EditInputError(
                "Choose an allowed humanoid rig tier; creatures use their default rig."
            ) from exc
        except ValueError as exc:
            raise EditInputError("--rig-bones must match rig_bones in the edit JSON.") from exc
    if identity is not None:
        try:
            resolved = resolved.with_identity(identity)
        except ValidationError as exc:
            raise EditInputError("Choose a supported identity for real-female or real-male.") from exc
        except ValueError as exc:
            raise EditInputError("--identity must match identity in the edit JSON.") from exc
    if animation is not None:
        try:
            resolved = resolved.with_animation(animation)
        except ValidationError as exc:
            raise EditInputError(
                "Use animation presets only for non-retargeted humanoid production."
            ) from exc
        except ValueError as exc:
            raise EditInputError("--animation-preset must match animation in the edit JSON.") from exc
    try:
        resolved = effective_edit(resolved.with_proportions(proportions).with_face_reference(face_reference),
                                  fresh=raw is None)
    except (ValueError, OSError) as exc:
        raise EditInputError("Check adult proportions, face reference and legacy/explicit choices.") from exc
    # Forward unchanged validated bytes or the canonical merged configuration, never a live input.
    return resolved, raw if edit == resolved else resolved.model_dump_json().encode("utf-8")


def broken(stage, exc):
    # Keep temporary paths, command tokens, and private input contents out of the status.
    notes = {
        "geometry": "Factory could not build or verify the rig and GLB; check Godot.",
        "master": "Factory could not render or verify the GLB; check Godot and OpenGL.",
        "handoff": "The GLB or its manifest failed verification; no handoff was delivered.",
        "sprites": "The 2D package did not match the verified GLB.",
        "inputs": "Check the edit JSON, local workflow folder, Godot and OpenGL 3.3.",
        "cache": "Check the private cache status. If busy, retry after the active build.",
    }
    print(
        json.dumps({
            "error": type(exc).__name__,
            "stage": stage,
            "message": str(exc) if isinstance(exc, EditInputError) else notes[stage],
        }),
        file=sys.stderr,
    )


def renderer_signature():
    import moderngl

    ctx = graphics_context(moderngl)
    try:
        return {
            **{k: ctx.info[k] for k in ("GL_VENDOR", "GL_RENDERER", "GL_VERSION")},
            "max_samples": ctx.max_samples,
        }
    finally:
        ctx.release()


def store_root(path):
    root = Path(os.path.abspath(path))
    if root.resolve() != root or any(
        linked(p) or (p / ".git").is_file() or (p / ".git/HEAD").is_file()
        for p in (root, *root.parents)
    ):
        raise ValueError("choose private store outside Git without links")
    return root


def production_keys(geometry, rendering):
    """Stage contract versions and semantic inputs, never an interchange file token."""
    geometry_key = fingerprint({"contract": "xce-geometry.1", "inputs": geometry})
    render_key = fingerprint({"contract": "xce-master-render.1", "geometry": geometry_key, "inputs": rendering})
    return geometry_key, render_key


def execute(a):
    started = time.monotonic()
    root = store_root(a.store)
    animation_path = getattr(a, "animation_preset", None)
    proportion_path = getattr(a, "proportions", None)
    for path in (a.reference, a.models, a.config, a.edit, animation_path, proportion_path):
        if path and (root.is_relative_to(path.resolve()) or path.resolve().is_relative_to(root)):
            raise ValueError("store overlaps source")
    edit_raw = a.edit.read_bytes() if a.edit else None
    try:
        animation = load_preset(animation_path) if animation_path is not None else None
    except (ValueError, OSError) as exc:
        raise EditInputError("Check the local animation preset JSON.") from exc
    try:
        proportions = load_proportion_recipe(proportion_path) if proportion_path is not None else None
    except (OSError, ValueError) as exc:
        raise EditInputError("Check the local versioned proportion recipe JSON.") from exc
    edit, resolved_raw = resolve_edit(
        a.profile, edit_raw, getattr(a, "rig_bones", None), animation, getattr(a, "identity", None),
        proportions, getattr(a, "face_reference", None),
    )
    female = a.profile == "female"
    licensed_profile = a.profile in ("real-female", "real-male")
    if licensed_profile and a.delivery != "3d":
        raise ValueError("the anatomical preview requires --delivery 3d")
    options = [a.reference, a.pin, a.config, a.models]
    if (female and not all(options)) or (not female and any(options)):
        raise ValueError("reference, pin, config and models required exclusively for female")
    plan = Plan(count=a.count, size=a.size, hero=a.hero)
    godot = executable("godot")
    if not godot:
        raise ValueError("Godot required")
    try:
        renderer = renderer_signature()
    except Exception as exc:
        raise RuntimeError("OpenGL 3.3 unavailable") from exc

    profile = policy(os.getenv("XCE_PROFILE", "AUTO"))

    def signature():
        if a.edit and a.edit.read_bytes() != edit_raw:
            raise ValueError("edit input changed")
        if animation_path is not None and load_preset(animation_path) != animation:
            raise ValueError("animation preset changed")
        if proportion_path is not None and load_proportion_recipe(proportion_path) != proportions:
            raise ValueError("proportion recipe changed")
        sources = {
            str(p.relative_to(ROOT)): digest(p)
            for pattern in (
                "recipes/*.json", "adapters/godot/*.gd", "adapters/godot/project.godot",
                "scripts/**/*.py", "src/xce/**/*.py",
            )
            for p in sorted(ROOT.glob(pattern))
        }
        real_assets = {}
        selected_profiles = {a.profile, edit.motion_from}.intersection(("real-female", "real-male"))
        if selected_profiles:
            from premium41.realhuman import licensed

            # Check actual licensed inputs (target and donor), including on a cache hit.
            real_assets = {name: licensed(name)[1] for name in sorted(selected_profiles)}
        deps = sorted((d.name, d.version) for d in distributions())
        geometry = {
            "edits": edit.receipt(),
            "source_modules": {k: v for k, v in sources.items() if k not in RENDER_ONLY_SOURCES},
            "look": "legacy" if female else "studio-soft",
            "os": platform.system(),
            "machine": platform.machine(),
            "python": sys.version,
            "dependencies": [d for d in deps if d[0].lower() not in RENDER_ONLY_DEPENDENCIES],
            "godot": digest(Path(godot)),
            "environment": {k: os.getenv(k) for k in CPU_ENV},
            "licensed_adult_assets": real_assets,
            "reference_pin": a.pin,
            "reference_data": (
                [inventory(a.reference), digest(a.models / "mpface"), digest(a.config)]
                if female
                else None
            ),
        }
        rendering = {
            "plan": plan.model_dump(),
            "source_modules": {k: v for k, v in sources.items() if k in RENDER_ONLY_SOURCES},
            "profile": profile,
            "renderer": renderer,
            "dependencies": deps,
            "environment": {k: os.getenv(k) for k in RENDER_ENV},
        }
        return production_keys(geometry, rendering)

    geometry_source, source = signature()
    if a.fresh:
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        if os.name != "nt" and (root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022):
            raise PermissionError("cache store must be private and owner-managed")
        root = store_root(root / ("fresh-" + uuid.uuid4().hex))
    stop = root / "STOP"
    stage = "cache"
    # Bare produce retains the original 2D export/JSON contract for existing scripts.
    # The explicit Studio/Factory workbench contract includes a handoff and recovery.
    delivery = a.delivery or "all"
    workbench = a.delivery is not None

    def production_worker(out, args):
        if female:
            args.extend(
                [
                    "--reference",
                    a.reference,
                    "--pin",
                    a.pin,
                    "--config",
                    a.config,
                    "--models",
                    a.models,
                ]
            )
        if resolved_raw is None:
            worker("produce41.py", args, stop, 1800)
        else:
            # Pass the resolved and validated edit, never a live user input file.
            with tempfile.TemporaryDirectory(dir=out.parent) as work:
                edit_copy = Path(work) / "edit.json"
                edit_copy.write_bytes(resolved_raw)
                worker("produce41.py", [*args, "--edit", edit_copy], stop, 1800)

    def build_geometry(_, parents, out):
        nonlocal stage
        stage = "geometry"
        geometry = out / "geometry"
        production_worker(out, [a.profile, geometry, "--geometry-only"])
        if signature()[0] != geometry_source:
            raise ValueError("changed geometry inputs")
        if not (geometry / "SHA256SUMS").is_file() or not (geometry / "master.glb").is_file():
            raise ValueError("missing geometry stage artifacts")

    def produce(args, parents, out):
        nonlocal stage
        stage = "master"
        command = [a.profile, out / "product", "--count", str(plan.count), "--size",
                   str(plan.size), "--hero", str(plan.hero)]
        if workbench:
            geometry = parents["geometry"] / "geometry"
            pin = digest(geometry / "SHA256SUMS")
            if args.render_key != source:
                raise ValueError("render input digest changed")
            command.extend(("--geometry", geometry, "--geometry-pin", pin))
        production_worker(out, command)
        if (geometry_source, source) != signature():
            raise ValueError("changed production inputs")

    def handoff(_, parents, out):
        nonlocal stage
        stage = "handoff"
        product = parents["master"] / "product"
        create_handoff(product, digest(product / "SHA256SUMS"), out / ARCHIVE, source)

    def package(_, parents, out):
        nonlocal stage
        stage = "sprites"
        product = parents["master"] / "product"
        pin = digest(product / "SHA256SUMS")
        worker("export_views41.py", [product, pin, out / "views"], stop, 900)
        check(product, out / "views", verify(product, pin), pin)

    backend = "local" if female else "builtin"
    tools = [
        # Keep the geometry tool description independent of the render plan.
        Tool("build_geometry", "1.0", build_geometry, backend=backend, ram_mib=Plan().ram_mb),
        Tool(
            "produce", "4.1-study.2", produce, params=RenderInput if workbench else Empty,
            backend=backend, ram_mib=plan.ram_mb,
        ),
        Tool("handoff", "1.0", handoff),
        Tool("export", "4.0", package, ram_mib=512),
    ]
    # Unqualified legacy CLI keeps its exact master/sprites event and cache contract.
    # The maintained explicit workbench/Studio route opts into reusable geometry.
    master_node = {"id": "master", "tool": "produce", "retries": 1, "timeout_s": 1860}
    nodes = [master_node]
    if workbench:
        master_node.update(needs=["geometry"], params={"render_key": source})
        nodes.insert(0, {"id": "geometry", "tool": "build_geometry", "retries": 1, "timeout_s": 1860})
        nodes.append({"id": "handoff", "tool": "handoff", "needs": ["master"], "timeout_s": 60})
    if delivery == "all":
        nodes.append(
            {"id": "sprites", "tool": "export", "needs": ["master"], "retries": 1, "timeout_s": 960}
        )
    graph = {"version": "4.0", "nodes": nodes}
    states = {}
    try:
        paths = run(
            root,
            graph,
            tools,
            geometry_source if workbench else source,
            mode="local_only" if female else "no_ai",
            paused=stop.exists,
            recover_cache=workbench,
            results=states,
        )
        stage = "master"
        master = paths["master"] / "product"
        pin = digest(master / "SHA256SUMS")
        record = verify(master, pin)
        if workbench:
            geometry = paths["geometry"] / "geometry"
            geometry_inventory = digest(geometry / "SHA256SUMS")
            qa = json.loads((master / "qa.json").read_bytes())
            if (
                record.glb != digest(geometry / "master.glb")
                or qa.get("geometry_inventory_sha256") != geometry_inventory
            ):
                raise ValueError("render does not match the verified geometry artifact")
        if (geometry_source, source) != signature():
            raise ValueError("production inputs changed after cache check")
        if record.parameters.receipt() != edit.receipt() or record.plan != plan:
            raise ValueError("master parameters differ from requested inputs")
        if record.parameters.rig_bones != edit.rig_bones:
            raise ValueError("master rig tier does not match the requested tier")
        if record.parameters.animation != edit.animation:
            raise ValueError("master animation differs from the requested preset")
        if record.render["renderer"] != renderer["GL_RENDERER"]:
            raise ValueError("render backend changed")
        tier = {"rig_bones": len(record.skeleton)} if edit.rig_bones is not None else {}
        if edit.identity is not None:
            tier["identity"] = record.parameters.identity
        if edit.face_reference in (FACE_REF, FACE_TRIAL):
            tier["face_reference"] = record.source["face_reference"]
            if tier["face_reference"]["id"] != edit.face_reference:
                raise ValueError("face reference does not match requested id")
        if edit.face_reference == FACE_TRIAL:
            diagnostic = json.loads((master / "qa.json").read_bytes())["anatomical_study"]
            if diagnostic["id"] != FACE_TRIAL:
                raise ValueError("anatomical study receipt did not match requested preset")
            tier["anatomical_study"] = diagnostic
            tier["face_measurements"] = json.loads((master / "qa.json").read_bytes())["face_target_check"]
        if edit.proportions is not None:
            tier["proportions"] = record.parameters.proportions.model_dump(mode="json")
        if edit.animation is not None:
            tier["animation"] = record.parameters.animation.model_dump(mode="json")
        if not workbench:
            stage = "sprites"
            return {**check(master, paths["sprites"] / "views", record, pin), **tier}
        stage = "handoff"
        artifact = paths["handoff"] / ARCHIVE
        handoff_sha = verify_handoff(artifact, source, pin, record.glb)
        result = {
            "profile": record.character_id,
            "inventory": pin,
            "views": record.plan.count,
            "glb": record.glb,
            "art": record.art,
            "master": str(master),
            "handoff": str(artifact),
            "handoff_sha256": handoff_sha,
            "source_key": source,
            "steps": {k: v for k, v in states.items() if k != "geometry"},
            "geometry_cache": states["geometry"],
            "geometry_inventory": geometry_inventory,
            "delivery": delivery,
            **tier,
        }
        if "sprites" in paths:
            stage = "sprites"
            result.update(check(master, paths["sprites"] / "views", record, pin))
        return {**result, "elapsed_seconds": round(time.monotonic() - started, 3)}
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        MemoryError,
        BadZipFile,
        sqlite3.Error,
    ) as exc:
        broken(stage, exc)
        return None


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=["male", "variant", "creature", "real-female", "real-male"])
    parser.add_argument("store", type=Path)
    for key in ("reference", "config", "models", "edit"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--pin")
    parser.add_argument("--count", type=int, default=32)
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--hero", type=int, default=0)
    parser.add_argument(
        "--rig-bones", type=int, choices=RIG_BONE_TIERS,
        help="override the humanoid rig tier; default rigs remain unchanged",
    )
    parser.add_argument("--identity", choices=IDENTITY_PRESETS, help="versioned adult character preset")
    parser.add_argument("--proportions", type=Path, help="local versioned proportion recipe JSON")
    parser.add_argument("--face-reference", choices=FACE_CHOICES, help="adult female reference or legacy bypass")
    parser.add_argument("--animation-preset", type=Path, help="local XCE animation preset JSON")
    parser.add_argument(
        "--delivery",
        choices=("all", "3d"),
        help="3d exports an engine handoff; all also exports sprites (omit for legacy output)",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="use an independent run directory instead of reusing cache",
    )
    return parser


if __name__ == "__main__":
    try:
        result = execute(make_parser().parse_args())
        if result is None:
            sys.exit(2)
        print(json.dumps(result))
    except (OSError, ValueError, KeyError, RuntimeError, MemoryError, sqlite3.Error) as exc:
        broken("inputs", exc)
        sys.exit(2)
