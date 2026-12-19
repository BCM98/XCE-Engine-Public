# Geometry and export toolchain audit

These are reviewed upstream source versions, not a list of installed or
auto-installable dependencies. Use one job consent only for an exact locally
displayed list with a platform/architecture, source, expected bytes and digest,
then re-probe the actual capability. No software should be installed because it
appears in this table. Preserve the clean uncompressed source GLB; test staged
derivatives separately before substituting them for a destination.

| Tool | Reviewed upstream version and license | XCE use and readiness |
| --- | --- | --- |
| Pixar OpenSubdiv | [3.8.0](https://github.com/PixarAnimationStudios/OpenSubdiv/releases/tag/v3_8_0), [Pixar modified Apache license / TOST wording](https://github.com/PixarAnimationStudios/OpenSubdiv/blob/v3_8_0/LICENSE.txt) | C++ subdivision library, not a generic model authoring program. Prefer existing DCC subdivision evaluation when available. A separate build is not required; no XCE linkage, installer, or runtime test. |
| Open3D | [0.20.0](https://github.com/isl-org/Open3D/releases/tag/v0.20.0), [MIT](https://www.open3d.org/) | Optional offline 3D analysis/repair library. Check the exact Python/OS wheel; overlap with trimesh, do not mandate both. Not imported in XCE; not measured here. |
| trimesh | [5.2.5](https://github.com/mikedh/trimesh/releases/tag/5.2.5), [MIT](https://github.com/mikedh/trimesh/blob/main/LICENSE.md) | Optional lightweight mesh analysis, e.g. duplicate faces and watertightness for static audit. Not a substitute for skin/animation validation; optional extras need their own plan. Not imported in XCE. |
| glTF Transform | [4.5.1](https://github.com/donmccurdy/glTF-Transform/releases/tag/v4.5.1), [MIT](https://github.com/donmccurdy/glTF-Transform/blob/main/packages/cli/package.json) | Optional external Node CLI/SDK to inspect and transform derivative assets, not an acceptance validator. Check skin/material/animation preservation and destination compatibility; not wired. |
| meshoptimizer / gltfpack | [1.3](https://github.com/zeux/meshoptimizer/releases/tag/v1.3), [MIT](https://github.com/zeux/meshoptimizer/blob/v1.3/LICENSE.md) | Optional library or external gltfpack for delivery optimization. Require matching decoder/extension support and compare importer playback against uncompressed master; do not require both codec paths. Not wired. |
| Google Draco | [1.5.8](https://github.com/google/draco/releases/tag/1.5.8), [Apache-2.0](https://github.com/google/draco/blob/1.5.8/LICENSE) | Optional mesh compression alternative; standalone encoder is not an animation-aware export pipeline. Confirm KHR_draco_mesh_compression support and preserve the source. Not wired. |
| Khronos KTX Software | [4.4.2](https://github.com/KhronosGroup/KTX-Software/releases/tag/v4.4.2), [Apache-2.0 original code, other component notices](https://github.com/KhronosGroup/KTX-Software/blob/v4.4.2/LICENSE.md) | External CLI: encode and validate KTX2 when destination supports KHR_texture_basisu. This is a texture codec, not the mesh codec or a material design app. No installer or XCE integration here. |
| Khronos glTF Validator | [2.0.0-dev.3.10](https://github.com/KhronosGroup/glTF-Validator/releases/tag/2.0.0-dev.3.10), [Apache-2.0](https://github.com/KhronosGroup/glTF-Validator/blob/2.0.0-dev.3.10/LICENSE) | **Optional actual integration:** read and validate one self-contained GLB with the exact local already-approved npm archive and trusted Node.js >=22. Does not install anything, edit the GLB, load external resources, or certify Godot/Unity playback. |

## Offline Khronos validation

The standalone command uses a manually supplied **same-byte** official package,
named `gltf-validator-2.0.0-dev.3.10.tgz`. Package source is the publisher's
[npm distribution](https://registry.npmjs.org/gltf-validator/2.0.0-dev.3.10).
Expected archive size is **110,015 bytes**; SHA-256 is
`4e03dbdc3bc0d1342afd5d2d7ae341a7e3474502ccb872b02dbbaddaee0fdec6`.
Validate the pin before use. A different version is not silently accepted.

```sh
PYTHONPATH=scripts python -m premium41.gltf_validator /path/to/master.glb \
  --khronos-package /path/to/gltf-validator-2.0.0-dev.3.10.tgz
```

On success the command writes JSON to standard output, never to the source file.
Exit codes: **0** verified format with zero validator errors (warnings may exist);
**1** validator errors or incomplete validation; **2** did not validate (for
example wrong platform runtime, wrong package digest, or external URI).
Severity totals and counts by issue code include all emitted issues;
`report.issues.messages` contains a bounded sample, not every repeated warning.
Godot import/playback is a separate check; Unity, Windows/macOS native installers,
material appearance, and promoted compressed derivatives need their own tests.
