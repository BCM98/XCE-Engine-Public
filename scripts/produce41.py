"""Build one immutable development character outside Git, using local inputs only."""

import argparse
import os
import subprocess
import tempfile
import time
from pathlib import Path

from premium41.anatomy import bend_probe, refine, topology
from premium41.creature import fox
from premium41.fit import Study, read
from premium41.forms import human
from premium41.master import RECIPE, ROOT, Edit, Master, Plan, inventory, verify
from premium41.mesh import glb
from premium41.motion import animate, contacts, stress
from premium41.realhuman import REAL_PROFILES, licensed, shape
from premium41.outputs import render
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


def build(target, edit, plan, reference=None, pin=None, config=None, models=None):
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
    dna = edit.apply({**(s.config if s else {}), **spec["dna"]})
    code = {
        str(p.relative_to(ROOT)): digest(p)
        for p in [
            Path(__file__).resolve(),
            *sorted((ROOT / "scripts/premium41").glob("*.py")),
            ROOT / "adapters/godot/read_master41.gd",
        ]
    }
    key = fingerprint([RECIPE, source, edit.receipt(), plan.model_dump(), code])
    target = external(target)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        out = Path(tmp) / "result"
        out.mkdir(mode=0o700)
        look = "legacy" if s else "studio-soft"
        ch = fox(dna) if profile == "creature" else human(dna, s, look=look, real_profile=(profile if real_asset is not None else None))
        ch.look = look
        if real_asset is not None:
            shape(ch, profile, real_asset)
        if edit.anatomy:
            refine(ch, edit.anatomy)
        adaptation = None
        if edit.motion_from:
            donor = human(RECIPE["profiles"][edit.motion_from]["dna"])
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
            }
        geometry = ch.qa()
        glb(ch, out / "master.glb")
        built = time.perf_counter()
        godot(out)
        imported = time.perf_counter()
        views = render(ch, out, plan)
        master = Master(
            version="4.1-study.1",
            character_id=profile,
            formula=RECIPE["id"],
            key=key,
            source=source,
            parameters=edit,
            dna=dna,
            plan=plan,
            geometry=geometry,
            skeleton={k: [parent, p.tolist()] for k, (parent, p) in ch.joints.items()},
            sockets=ch.sockets,
            physics={
                "contacts": physics,
                "colliders": ch.colliders,
                "scope": "sole vertices, hair spheres and leg depth envelope only",
            },
            motion=list(ch.clips),
            render=views,
            glb=digest(out / "master.glb"),
            art="ART_REVIEW_REQUIRED",
        )
        dump(out / "master.json", master.model_dump(mode="json"))
        dump(
            out / "qa.json",
            {
                "status": "ART_REVIEW_REQUIRED",
                "code": code,
                "loops": loops,
                **({"animation_quality": animation_quality} if animation_quality else {}),
                "relative_targets_before_ground_correction": adaptation,
                "hinges": bend_probe(ch),
                "topology": {m["name"]: topology(m) for m in ch.meshes},
                "contacts": physics,
                "scope": "development examples only",
                "elapsed_s": {
                    "build": built - start,
                    "godot": imported - built,
                    "render": time.perf_counter() - imported,
                },
                "python_peak_rss_kib": peak_kib(),
                "windows": "NOT_TESTED",
                "rtx": "NOT_TESTED",
            },
        )
        (out / "SHA256SUMS").write_text(inventory(out))
        receipt = digest(out / "SHA256SUMS")
        verify(out, receipt)
        out.rename(target)
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=RECIPE["profiles"])
    parser.add_argument("target", type=Path)
    for arg in ("config", "models", "reference", "edit"):
        parser.add_argument("--" + arg, type=Path)
    parser.add_argument("--pin")
    parser.add_argument("--hero", type=int, default=0)
    parser.add_argument("--count", type=int, default=32)
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--rig-bones", type=int, choices=TIERS)
    parser.add_argument("--animation-preset", type=Path, help="local XCE animation preset JSON")
    a = parser.parse_args()
    edit = Edit.model_validate(read(a.edit)) if a.edit else Edit(profile=a.profile)
    if edit.profile != a.profile:
        parser.error("wrong profile")
    try:
        edit = edit.with_rig_bones(a.rig_bones)
        if a.animation_preset is not None:
            edit = edit.with_animation(load_preset(a.animation_preset))
    except (ValueError, OSError):
        parser.error("invalid or conflicting rig or animation preset")
    print(
        build(
            a.target,
            edit,
            Plan(hero=a.hero, count=a.count, size=a.size),
            a.reference,
            a.pin,
            a.config,
            a.models,
        )
    )
