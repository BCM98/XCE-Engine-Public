"""Build one immutable development character outside Git, using local inputs only."""

import argparse
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from premium41.anatomy import bend_probe, refine, topology
from premium41.creature import fox
from premium41.fit import Study, read
from premium41.forms import human
from premium41.geometry_snapshot import MAX_BYTES, MAX_HEADER, read_character, write_character
from premium41.master import IDENTITY_PRESETS, RECIPE, ROOT, Edit, Master, Plan, inventory, verify
from premium41.mesh import glb
from premium41.motion import animate, contacts, stress
from premium41.realhuman import REAL_PROFILES, licensed, shape
from premium41.face_reference import (FACE_CHOICES, FACE_REF, FACE_TRIAL, RECIPE as FACE_RECIPE,
                                      TRIAL_RECIPE, effective_edit, spec as face_spec, trial_spec)
from premium41.proportion_config import load_proportion_recipe
from premium41.retarget import transfer
from premium41.rig_tiers import TIERS, expand_rig
from reference import RULES, dump
from sheets30 import external

from xce.animation_preset import load_preset
from xce.assets import digest, fingerprint
from xce.platform42 import executable, peak_kib


def godot(out):
    with tempfile.TemporaryDirectory() as home:
        env = dict(
            os.environ, HOME=home, XDG_DATA_HOME=home, XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home
        )
        subprocess.run(
            [
                executable("godot") or "godot",
                "--headless",
                "--path",
                ROOT / "adapters/godot",
                "--script",
                "res://read_master41.gd",
                "--",
                out / "master.glb",
                out / "engine.json",
            ],
            check=True,
            timeout=60,
            env=env,
        )


def apply_animation_preset(character, preset):
    """Replace the Walk lower-body tracks, keeping remaining tracks phase-aligned."""
    from scipy.spatial.transform import Rotation, Slerp

    from premium41.gait import humanoid_walk

    original = character.clips["Walk"]
    gait = humanoid_walk(character, **preset.walk.gait_options())
    times = gait["time"]
    source_times = original["time"]
    phase_times = (times.astype(float) / float(times[-1])) * float(source_times[-1])
    channels = dict(gait["channels"])
    for joint, quaternions in original["channels"].items():
        if joint not in channels:
            channels[joint] = Slerp(source_times, Rotation.from_quat(quaternions))(
                phase_times
            ).as_quat().astype("float32")
    # Exact semantic closure without a quaternion sign flip on the last segment.
    for track in channels.values():
        track[-1] = track[0] if track[-2] @ track[0] >= 0 else -track[0]
    character.clips["Walk"] = {**gait, "channels": channels}


GEOMETRY_MEMBERS = {
    "geometry.json": 16 * 1024 * 1024, "snapshot.json": MAX_HEADER, "arrays.bin": MAX_BYTES,
    "master.glb": 96 * 1024 * 1024, "engine.json": 2 * 1024 * 1024,
}


def producer_code():
    return {
        str(p.relative_to(ROOT)): digest(p)
        for p in [
            Path(__file__).resolve(),
            *sorted((ROOT / "scripts/premium41").glob("*.py")),
            ROOT / "adapters/godot/read_master41.gd",
            FACE_RECIPE, TRIAL_RECIPE,
        ]
    }


def geometry_code(code):
    # These code paths only consume the sealed character; they do not generate it.
    render_only = {"scripts/premium41/render.py", "scripts/premium41/outputs.py"}
    return {name: sha for name, sha in code.items() if name not in render_only}


def geometry_binding(edit, reference, pin, config, models, code):
    refs = (reference, pin, config, models)
    if edit.profile == "female":
        if not all(refs):
            raise ValueError("calibration and verified local reference required")
        inputs = (pin, inventory(reference), digest(config), digest(models / "mpface"))
    elif any(refs):
        raise ValueError("no model or board in procedural mode")
    else:
        inputs = None
    provenance = {
        profile: licensed(profile)[1]
        for profile in (edit.profile, edit.motion_from)
        if profile in REAL_PROFILES
    }
    return fingerprint([
        "xce-geometry.1", RECIPE, edit.receipt(), inputs, provenance, geometry_code(code),
    ])


def prepare_geometry(out, edit, reference=None, pin=None, config=None, models=None):
    start = time.perf_counter()
    profile = edit.profile
    if profile not in RECIPE["profiles"]:
        raise ValueError("profile is not included in this source preview")
    spec = RECIPE["profiles"][profile]
    source = {
        "mode": spec["mode"],
        "license": spec["license"],
        "generated": "author-defined topology, bones, motions and occluded regions",
        "unknown": "identity, seam and aesthetic acceptance",
        "approved": False,
    }
    s = None
    real_asset = None
    if profile in REAL_PROFILES:
        real_asset, licensed_source = licensed(profile)
        source.update(licensed_source)
        source["generated"] = "XCE rig and motions; anatomical head/neck from pinned CC0 adult data; original iris, skin, hair, outfit"
    if profile == "female":
        if not all([reference, pin, config, models]):
            raise ValueError("calibration and verified local reference required")
        s = Study(reference, pin, config, models)
        if edit.color:
            s.silk[:] = list(bytes.fromhex(edit.color[1:]))
        source.update(
            model=RULES["models"]["mpface"],
            input_sha256=pin,
            calibration_sha256=digest(config),
            visible_sha256=digest(reference / "visible/visible.json"),
            observed="visible RGB only",
            reconstructed="landmark depth, torso profile and UV",
            interpolated="estimated view blends",
            registration=s.alignment,
        )
    elif any([reference, pin, config, models]):
        raise ValueError("no model or board in procedural mode")
    defaults = {**(s.config if s else {}), **spec["dna"]}
    if edit.identity is not None or edit.proportions is not None:
        from premium41.identity_body import identity_dna

        if edit.proportions is not None and edit.proportions.body:
            defaults = identity_dna(defaults, edit.identity, body_features=edit.proportions.body)
        elif edit.identity is not None:
            defaults = identity_dna(defaults, edit.identity)
    anatomy_identity = edit.identity
    ref = None
    study = None
    if edit.face_reference in (FACE_REF, FACE_TRIAL):
        ref, fitted = face_spec()
        if edit.face_reference == FACE_TRIAL:
            study = trial_spec()
            if effective_edit(edit) != edit:
                raise ValueError("anatomical study must be resolved before geometry production")
        if edit.proportions != fitted:
            raise ValueError("face reference must be resolved to its fitted controls")
        anatomy_identity = ref["face_base_identity"]
        descriptor = study or ref
        source["face_reference"] = {"id": descriptor["id"], "version": descriptor["version"],
                                    "label": descriptor["label_vi"], "photo_reconstruction": False}
    if edit.identity is not None:
        source["identity_preset"] = edit.identity
        source["identity_method"] = "authored procedural proportions on pinned adult anatomy"
    dna = edit.apply(defaults)
    code = producer_code()
    binding = geometry_binding(edit, reference, pin, config, models, code)
    look = "legacy" if s else "studio-soft"
    ch = fox(dna) if profile == "creature" else human(dna, s, look=look, real_profile=(profile if real_asset is not None else None))
    ch.look = look
    if real_asset is not None:
        shape(ch, profile, real_asset, identity=anatomy_identity,
              features=edit.proportions.face if edit.proportions else None)
    if edit.anatomy:
        refine(ch, edit.anatomy)
    adaptation = None
    if edit.motion_from:
        donor_profile = edit.motion_from
        donor_real = donor_profile if donor_profile in REAL_PROFILES else None
        donor = human(RECIPE["profiles"][donor_profile]["dna"], real_profile=donor_real)
        if donor_real is not None:
            donor_asset, _ = licensed(donor_real)
            shape(donor, donor_real, donor_asset)
        animate(donor, edit.wind)
        adaptation = transfer(donor, ch)
        source["motion_from"] = edit.motion_from
    else:
        animate(ch, edit.wind)
    if edit.animation is not None:
        apply_animation_preset(ch, edit.animation)
    physics = contacts(ch)
    if edit.rig_bones not in (None, 20):
        expand_rig(ch, edit.rig_bones)
    cloth_qa = None
    if edit.animation is not None:
        from premium41.cloth import fit_walk_garment

        hand = getattr(edit.animation.walk, "hand_curl", None)
        if hand is not None:
            from premium41.hands import apply_walk_hand_curl

            apply_walk_hand_curl(ch, hand)
        cloth_qa = fit_walk_garment(ch, "Walk")
        if "leg_beyond_robe_depth_m" in physics["Walk"]:
            physics["Walk"]["leg_beyond_robe_depth_scope"] = "pre_fit_axis_estimate"
    loops = stress(ch)
    animation_quality = {}
    if edit.animation is not None:
        from premium41.foot_contact import measure_foot_contact

        stance = measure_foot_contact(ch, "Walk", contact_m=0.001, loop=True)
        limit = 0.001
        passed = stance["stance_source"] == "authored" and (
            loops["Walk"]["matrix_loop_max"] <= 1e-5
        ) and all(
            foot["max_stance_drift_m"] is not None
            and foot["max_stance_drift_m"] <= limit
            and foot["missed_contact_samples"] == 0
            and foot["max_penetration_m"] <= limit
            and foot["loop_stance_repeats"]
            and foot["loop_seam_error_m"] <= limit
            for foot in stance["feet"].values()
        )
        if not passed:
            raise ValueError("Walk failed the authored foot-contact or loop quality gate")
        animation_quality["Walk"] = {
            "status": "PASS", "max_allowed_drift_m": limit,
            "max_allowed_penetration_m": limit, "foot_contact": stance,
            "cloth": cloth_qa,
        }
        if "travel_m" in ch.clips["Walk"]:
            animation_quality["Walk"].update({
                "loop_space": loops["Walk"]["loop_space"],
                "net_root_offset_m": loops["Walk"]["net_root_offset_m"],
                "absolute_matrix_loop_max": loops["Walk"]["absolute_matrix_loop_max"],
            })
    anatomical_qa = None
    if study is not None:
        from premium41.realism_face import sculpt

        anatomical_qa = sculpt(ch)
        if anatomical_qa["id"] != study["id"] or not anatomical_qa["vertices_moved_over_tenth_mm"]:
            raise ValueError("anatomical study did not apply")
    geometry = ch.qa()
    # Keep shape- and animation-only diagnostics with the reusable geometry, not the view pass.
    qa = {
        "status": "ART_REVIEW_REQUIRED",
        "code": code,
        "loops": loops,
        **({"animation_quality": animation_quality} if animation_quality else {}),
        "relative_targets_before_ground_correction": adaptation,
        "hinges": bend_probe(ch),
        "topology": {m["name"]: topology(m) for m in ch.meshes},
        "contacts": physics,
        **({"face_target_check": face_target_check(ch, profile, ref)} if ref is not None else {}),
        **({"anatomical_study": anatomical_qa} if anatomical_qa is not None else {}),
        "scope": "development examples only",
        "windows": "NOT_TESTED",
        "rtx": "NOT_TESTED",
    }
    glb(ch, out / "master.glb")
    built = time.perf_counter()
    godot(out)
    imported = time.perf_counter()
    qa["elapsed_s"] = {"build": built - start, "godot": imported - built}
    data = {
        "version": 1, "binding": binding, "profile": profile, "edit": edit.receipt(),
        "source": source, "dna": dna, "geometry": geometry, "qa": qa, "glb": digest(out / "master.glb"),
    }
    verify_engine(out, ch, data)
    return ch, data


def face_target_check(ch, profile, ref):
    from premium41.face_target_audit import measure_face_targets

    return measure_face_targets(ch, profile, ref["targets"], tolerance_mm=ref["tolerance_mm"])


def verify_engine(out, ch, data):
    # The original master verification gates still run on the finished product.
    engine = json.loads((out / "engine.json").read_bytes())
    requested_bones = data["edit"].get("rig_bones")
    if (
        data["glb"] != digest(out / "master.glb") or engine["file"] != data["glb"]
        or len(engine["bones"]) != len(ch.joints) or set(engine["bones"]) != set(ch.joints)
        or set(engine["playback"]) != set(ch.clips)
        or (requested_bones is not None and requested_bones != len(ch.joints))
        or engine["meshes"] != len(data["geometry"])
        or set(data["geometry"]) != {part["name"] for part in ch.meshes}
    ):
        raise ValueError("geometry Godot/GLB receipt mismatch")


def geometry_files(folder, pin, *, verify_data=True):
    if (
        not re.fullmatch("[a-f0-9]{64}", pin or "") or folder != Path(os.path.abspath(folder))
        or any(p.is_symlink() or p.is_junction() for p in (folder, *folder.parents))
        or not folder.is_dir()
    ):
        raise ValueError("invalid geometry artifact or pin")
    paths = {p.name: p for p in folder.iterdir()}
    limits = {**GEOMETRY_MEMBERS, "SHA256SUMS": 2048}
    if set(paths) != set(limits):
        raise ValueError("geometry artifact inventory members differ")
    for name, path in paths.items():
        meta = path.lstat()
        if (
            not stat.S_ISREG(meta.st_mode) or path.is_junction() or meta.st_nlink != 1
            or not 0 < meta.st_size <= limits[name]
        ):
            raise ValueError("invalid geometry file")
    sums = paths["SHA256SUMS"]
    if digest(sums) != pin or (verify_data and inventory(folder) != sums.read_text(encoding="utf-8")):
        raise ValueError("geometry artifact inventory pin mismatch")
    return paths


def build_geometry(target, edit, reference=None, pin=None, config=None, models=None):
    target = external(target)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        out = Path(tmp) / "geometry"
        out.mkdir(mode=0o700)
        ch, data = prepare_geometry(out, edit, reference, pin, config, models)
        write_character(out, ch)
        dump(out / "geometry.json", data)
        sums = out / "SHA256SUMS"
        sums.write_text(inventory(out), encoding="utf-8")
        receipt = digest(sums)
        geometry_files(out, receipt)
        out.rename(target)
        return receipt


def write_product(out, ch, data, edit, plan, geometry_pin=None):
    from premium41.outputs import render

    started = time.perf_counter()
    views = render(ch, out, plan)
    qa = data["qa"]
    master = Master(
        version="4.1-study.1",
        character_id=edit.profile,
        formula=RECIPE["id"],
        key=fingerprint([RECIPE, data["source"], edit.receipt(), plan.model_dump(), qa["code"]]),
        source=data["source"],
        parameters=edit,
        dna=data["dna"],
        plan=plan,
        geometry=data["geometry"],
        skeleton={k: [parent, p.tolist()] for k, (parent, p) in ch.joints.items()},
        sockets=ch.sockets,
        physics={
            "contacts": qa["contacts"], "colliders": ch.colliders,
            "scope": "sole vertices, hair spheres and leg depth envelope only",
        },
        motion=list(ch.clips),
        render=views,
        glb=data["glb"],
        art="ART_REVIEW_REQUIRED",
    )
    dump(out / "master.json", master.model_dump(mode="json"))
    dump(out / "qa.json", {
        **qa,
        "elapsed_s": {**qa["elapsed_s"], "render": time.perf_counter() - started},
        "elapsed_s_scope": "build/godot from the geometry producer; render is this view pass",
        "python_peak_rss_kib": peak_kib(),
        **({"geometry_inventory_sha256": geometry_pin} if geometry_pin else {}),
    })
    sums = out / "SHA256SUMS"
    sums.write_text(inventory(out), encoding="utf-8")
    result = digest(sums)
    verify(out, result)
    return result


def build(target, edit, plan, reference=None, pin=None, config=None, models=None, *,
          geometry=None, geometry_pin=None):
    target = external(target)
    if (geometry is None) != (geometry_pin is None):
        raise ValueError("geometry source and trusted inventory pin are both required")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        out = Path(tmp) / "result"
        out.mkdir(mode=0o700)
        if geometry is None:
            ch, data = prepare_geometry(out, edit, reference, pin, config, models)
        else:
            geometry = geometry.absolute()
            sources = geometry_files(geometry, geometry_pin, verify_data=False)
            staged = Path(tmp) / "verified-geometry"
            staged.mkdir(mode=0o700)
            for name, source in sources.items():
                # Read only the sealed local stage after checking every copied hash,
                # never parse a live shared artifact that could change after verification.
                with source.open("rb") as f, (staged / name).open("xb") as dest:
                    remaining = GEOMETRY_MEMBERS.get(name, 2048)
                    while chunk := f.read(1024 * 1024):
                        remaining -= len(chunk)
                        if remaining < 0:
                            raise ValueError("geometry file grew during capture")
                        dest.write(chunk)
            captured = geometry_files(staged, geometry_pin)
            data = json.loads(captured["geometry.json"].read_bytes())
            code = producer_code()
            binding = geometry_binding(edit, reference, pin, config, models, code)
            if (
                data["version"] != 1 or data["binding"] != binding or data["profile"] != edit.profile
                or data["edit"] != edit.receipt()
                or geometry_code(data["qa"]["code"]) != geometry_code(code)
            ):
                raise ValueError("geometry source inputs changed")
            # The master now combines the verified geometry with this render revision.
            data["qa"]["code"] = code
            ch = read_character(staged)
            for name in ("master.glb", "engine.json"):
                captured[name].rename(out / name)
            verify_engine(out, ch, data)
        receipt = write_product(out, ch, data, edit, plan, geometry_pin)
        out.rename(target)
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=RECIPE["profiles"])
    parser.add_argument("target", type=Path)
    for arg in ("config", "models", "reference", "edit"):
        parser.add_argument("--" + arg, type=Path)
    parser.add_argument("--pin")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--geometry-only", action="store_true")
    group.add_argument("--geometry", type=Path)
    parser.add_argument("--geometry-pin")
    parser.add_argument("--hero", type=int, default=0)
    parser.add_argument("--count", type=int, default=32)
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--rig-bones", type=int, choices=TIERS)
    parser.add_argument("--identity", choices=IDENTITY_PRESETS, help="versioned adult character preset")
    parser.add_argument("--proportions", type=Path, help="local versioned proportion recipe JSON")
    parser.add_argument("--face-reference", choices=FACE_CHOICES, help="adult female reference or legacy bypass")
    parser.add_argument("--animation-preset", type=Path, help="local XCE animation preset JSON")
    a = parser.parse_args()
    edit = Edit.model_validate(read(a.edit)) if a.edit else Edit(profile=a.profile)
    if edit.profile != a.profile:
        parser.error("wrong profile")
    try:
        edit = edit.with_rig_bones(a.rig_bones).with_identity(a.identity)
        if a.animation_preset is not None:
            edit = edit.with_animation(load_preset(a.animation_preset))
        if a.proportions is not None:
            edit = edit.with_proportions(load_proportion_recipe(a.proportions))
        edit = effective_edit(edit.with_face_reference(a.face_reference), fresh=a.edit is None)
    except (ValueError, OSError):
        parser.error("invalid or conflicting rig, identity or animation preset")
    if (a.geometry is None) != (a.geometry_pin is None):
        parser.error("--geometry and --geometry-pin must be supplied together")
    inputs = (a.reference, a.pin, a.config, a.models)
    if a.geometry_only:
        print(build_geometry(a.target, edit, *inputs))
    else:
        print(build(a.target, edit, Plan(hero=a.hero, count=a.count, size=a.size), *inputs,
                    geometry=a.geometry, geometry_pin=a.geometry_pin))
