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
