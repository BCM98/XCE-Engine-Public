# Reuse or review an XCE walk preset

This source feature is a repeatable procedural `Walk` preset, not an interactive
timeline, motion capture, or runtime cloth/physics. A preset is local, versioned
JSON data. It can be committed or shared without a character, paths, private
inputs, permissions, or machine settings.

## Create, validate and use a preset

From an installed editable XCE checkout with its Factory dependencies:

```sh
xce animation-preset > walk.json
xce animation-preset walk.json
xce produce male /path/to/private/cache --delivery 3d --rig-bones 56 \
  --animation-preset walk.json --count 1 --size 128
xce review-animation /path/to/verified/master.glb --require-loop Walk
```

The production receipt supplies the local master directory and GLB digest.
Pass a fresh private store, or use `--fresh` on an existing store, to test another
independent run. `xce review-animation` reads an existing GLB without loading it
into a renderer. It reports track facts and loop closure; it does not certify
deformation, foot contact, target engine rendering or visual quality.

Version 1.0 has one supported style, `stance`. Example (the CLI prints the same
canonical starter object):

```json
{
  "version": "1.0",
  "walk": {
    "style": "stance",
    "fps": 24,
    "period": 1.0,
    "stance_ratio": 0.6,
    "stride": 1.0,
    "lift": 1.0,
    "pelvis_sway": 1.0
  }
}
```

`period` is in seconds; `stance_ratio` is a fraction of the cycle. Stride, lift and
pelvis sway are multipliers for the procedural movement. The starter settings are
explicit in the verified master receipt. Reusing the file does not require
sharing the output cache or other users’ local settings. The same object can
also appear under `"animation"` in an existing edit JSON. Supplying both is
allowed only when they agree. Omitting the field and flag keeps the legacy
procedural clips. This initial preset is for non-retargeted humanoids, not
creatures. No clip is silently replaced on unsupported configurations.

Compare fresh outputs using reviewed checks on animation, foot contact, skin
and the verified artifact. Record rendering/import results separately for each
target engine and platform. Matching settings do not promise byte-identical
pixels across different drivers.

## Forward travel, fingers, and compatible motion transfer

The original preset stays in-place when `motion` is omitted. Set the following
fields in a portable preset to advance along +Z by an explicit number of metres
during one cycle. `travel_m` is required for travel and limited to 0.02–0.20 m.
`hand_curl` (0.05–1) is optional and requires a weighted 56–256 bone humanoid.

```json
{"version":"1.0","walk":{"motion":"travel","travel_m":0.12,"hand_curl":0.72}}
```

In Studio choose **Travel walk · planted feet**, inspect the distance in metres,
and save the preset to reproduce it through the CLI. The rotation cycle closes
in root-relative space; the absolute root position deliberately does not.
XCE's viewer plays travel once by default. An engine that needs steady forward
playback must consume the path displacement as root motion; just toggling
absolute repeat can jump back to the first position. `review-animation
--require-loop Walk` checks **absolute** closure and will correctly reject a
travel clip for that narrower use case. Runtime retarget/root-motion settings
vary by target engine and are not certified by successful XCE export.

Finger curl adds independent baked curves to all 20 finger joints in Walk; it
does not model object grasp, contact, or full hand capture. Omitting it leaves
the legacy animation tracks unchanged.

To transfer the built-in motion library rather than author a custom Walk,
write an edit JSON with a distinct `motion_from` profile, e.g.
`{"profile":"real-female","motion_from":"real-male"}`, and pass it via
`--edit FILE`. Targets and donors are `male`, `variant`, `real-male` or
`real-female`. The two-link solve is for compatible XCE base humanoids only;
the result can be exported at an advanced rig tier. Motion transfer is
separate from the authored Walk preset and is not arbitrary GLB, FBX, BVH or
motion capture import. An engineering caller using XCE Character objects may
pass a complete validated donor→target joint-name map to the offline transfer
API; a map cannot change the hierarchy or coordinate convention.

## Baked lower-robe clearance check

The authored Walk fits the lower XCE robe over sampled skinned leg positions
during export, leaving texture coordinates, skin weights and leg geometry
unchanged. The fit can change the resting robe silhouette, even in other
clips. It does not simulate cloth at runtime or certify all garments, hair,
sleeves or self-collisions. The verified `qa.json` has before/after clearance
under `animation_quality.Walk.cloth`. Use the independent rendered check on
the actual master to look for exposed leg pixels under the robe's visible
silhouette at sampled views and phases. The report keeps the raw exposed pixels
and exempts only rays proven to pass through the actual posed hem opening;
the zero threshold applies to unexplained exposures:

```sh
PYTHONPATH=src:scripts python scripts/audit_robe_walk.py /path/to/master.json --substeps 2 --max-pixels 0
```

Record resolution, angles, detected regions and art-review limits. A numeric
clearance check alone does not establish rendered quality.
