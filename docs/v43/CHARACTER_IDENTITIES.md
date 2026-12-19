# Adult character presets (source preview)

The anatomical adult profiles have separate versioned presets that set face shape,
body proportions and robe shape. These are locally authored, deterministic 3D
shapes on the bundled, pinned MPFB adult head/neck, not reconstructions of real
people. They do not take a portrait, generate facial animation, or need a new
dependency. They remain subject to art review.

| ID | Studio label |
|---|---|
| `jade-scholar-v1` | Jade Scholar |
| `ember-guard-v1` | Ember Guard |
| `mist-wanderer-v1` | Mist Wanderer |

In Studio, choose an anatomical adult profile, choose **Adult character preset**,
then **Build 3D**. These choices affect the new build, not the stock preview
images. The usual save/load settings controls preserve the selected ID.

```sh
xce produce real-female /fresh/work/female-jade --identity jade-scholar-v1 --rig-bones 56 --delivery 3d --count 4 --size 256
xce produce real-male /fresh/work/male-guard --identity ember-guard-v1 --rig-bones 256 --delivery 3d --count 4 --size 256
```

Equivalent edit JSON: `{"profile":"real-female","identity":"jade-scholar-v1","rig_bones":56}`.
If both CLI and JSON specify an identity, they must agree. Unknown IDs or
non-anatomical profiles are rejected. With no ID, original face and proportions
are kept. Existing edit controls remain available and apply on top of the
preset. All standard rig tiers, individual meshes and body clips remain available.

Each finished master records the exact ID in its parameters and source
receipt. Verify the master using the CLI's returned inventory hash; keep that
hash with the preset when exchanging results. The ID is part of the cache key
and describes factory parameters, not an exact hardware-independent raster
result. These are source changes, not a new installer release.
