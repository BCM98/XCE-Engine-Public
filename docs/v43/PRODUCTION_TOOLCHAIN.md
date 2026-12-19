# XCE production toolchain (source candidate)

**Built into this source:** the XCE Factory pipeline, optional adult face
reference, metadata-backed Blender review, local pack audit, tool catalog, and
optional local Khronos GLB validation. This is not a new released installer.

## Workbench flow

1. Check inputs and ownership. A new, unconfigured `real-female` build uses
   **Mặt nữ châu Á – tham chiếu 01**, a fictional adult design. This is a design
   label, not an ancestry model, population norm, approved beauty standard or
   reconstruction of a person. Existing saved settings with no new selection
   replay the original. A chosen identity or nonempty custom proportion
   recipe overrides the automatic choice. `--face-reference legacy` opts out.
   `--face-reference female-face-ref-01` explicitly requests the reference
   face; a separately selected identity then supplies the body.
2. Run `xce toolchain --probe-blender` to review the local host. The 23 catalog
   rows are not 23 installed or automated packages. The preflight uses local
   metadata and an opt-in Blender version/extension-manifest probe. No plugin
   is enabled, no camera opened, no license purchased and no network request
   made. Use the Launcher **Check XCE toolchain** control for the same review.
3. Run `xce produce real-female /fresh/work/ref01 --rig-bones 256 --delivery 3d --count 8 --size 768`.
   Factory validates input, creates/seals geometry and deformation, validates
   GLB import/playback in Godot, renders, and only then builds the handoff. Its
   existing stage cache includes the source/recipe/asset/dependency/engine
   identities and separate render parameters. Cache contents and outputs are
   verified on reuse. Use `--fresh` for a new isolated check or the
   `workflow-standard` commands for the repeatability gates. The artist
   review is separate from all automated checks.
4. Run `xce master3d <master> --sha256 <inventory-from-receipt>`. The Studio
   face review table and master `qa.json` list the target, projected outline
   and unbound measurements separately. No clinical measurement equivalence
   is inferred. The preserved chart's eye label is 32 × 14 mm and gap 32 mm.
   The tested 1.70 m sample gave an approximately 23.3 × 11.0 mm **visible
   projected** opening and 32.71 mm projected gap, not equivalent to exact
   anatomical canthus landmarks. Ambiguous nose/ear/chin guides are not
   forced onto geometry. The model records the reference ID/version and the
   actual three bounded controls, not 870 edited vertices.
5. To continue in Blender, run
   `xce blender-face-review <master> --sha256 <inventory> --output Ref01.blend`.
   This starts only an already-installed compatible Blender, imports the
   verified local GLB, adds a text/metadata table (not guessed anatomical
   landmark geometry), packs its textures, and reopens the file to verify rig,
   clips and audit metadata. Use Blender's **Text Editor** to read the review.
   This code path was tested headlessly in Blender 4.3.2 on Linux. No Blender
   add-on is needed. Cycles, EEVEE, Geometry Nodes, Hair Curves, Multires,
   Sculpt, Shader Nodes, Cloth/Soft Body, Shape Keys, IK/FK, Baking and bpy are
   capabilities of a compatible Blender provider, not separate installs or a
   claim that XCE automates them all.

## Private reference inputs

The bundled curated reference is versioned as `female-face-ref-01`. It
contains the user-authorized target labels and only the fitted control
subset. The extra data pack is a separate proposal, not a fitted mesh or
measured person. Its `+X left, +Y anterior, +Z superior` axes/origin differ
from XCE's bind-space definition. Proposed inter-eye 30 mm, vermilion 17 mm,
57 mm nasion-to-subnasale and a 29 mm tragus-to-helix **depth** are not silently
substituted for the illustrated labels. No original artwork or raw proposed
coordinates are packaged.

`xce audit-face-reference <private.zip> <local-parameters.json> <local-landmarks.csv>`
reads the named tables locally with size/symlink bounds and exact ZIP-vs-
standalone bytes. It never extracts files, opens artwork, executes the ZIP,
downloads anything, or applies coordinates. It checks the 290 proposed
landmarks, 870 axis entries and 29 derived measurement definitions; an
editable flag is not an implemented control. If the original ZIP is not
available on the host, leave its consistency unverified.

## Installation and validation boundaries

The public Factory setup uses its existing official pinned wheels and scoped
approval. On supported Windows x64 it may add the existing portable Godot
pin; there is a **separate opt-in checkbox** for the existing pinned portable
Blender in the **same** review/approval. The checkbox is off by default.
Compatible linked copies are reused. Ineligible/missing manual components
never enter the download plan. The review lists each file, source URL, size
and SHA-256; the one expiring grant is consumed before transfers and each
artifact is rechecked. It uses per-user directories, not administrator
installs, OS drivers or PATH edits. macOS/manual providers remain manual
where the previous setup lacks an official pin. The 6 Core installer wheels
are not a second user-selected tool batch; OpenCV uses its one Factory
opencv-contrib-python package. MakeHuman and MPFB2 overlap, and Rigify,
the XCE rig, Godot and the Khronos validator are distinct roles.

`xce validate-glb <local.glb> --khronos-package <verified-local.tgz>` is an
opt-in, read-only offline check using the exact reviewed Khronos archive and
Node. It neither fetches external asset URIs nor rewrites the GLB. On the
fitted reference sample, the validator reported 0 errors and 21,636 warnings,
including 21,618 inactive joint slots with nonzero joint IDs and 18 tangent
warnings. No art or engine compatibility is inferred. The standard
uncompressed GLB remains the default; Draco, meshoptimizer and KTX2 are not
enabled automatically. Any optional future replacement needs exact decoder,
engine import and rendered-material verification.

## Local external material license checks

Run `xce verify-external-asset <manifest.json> --asset-root <local-directory>`
for one manually obtained asset. The [provider policy and local receipt
schema](../../src/xce/external_asset_policy.py) restrict the workflow to
approved raster/HDR file types, per-file signature/size/SHA checks, and a
named individual asset page/license and provenance. An explicit
`--redistribute` asks the checker about a proposed local bundle; it neither
publishes nor asserts the pixels came from that vendor. An exact current
asset license and any separate subject/brand rights remain the operator's
responsibility.

- [Poly Haven](https://polyhaven.com/license), [ambientCG](https://docs.ambientcg.com/license/),
  and [CGBookcase](https://www.cgbookcase.com/textures) can be checked per
  identified asset, not for their brand, website media or previews.
- [ShareTextures terms](https://www.sharetextures.com/terms-of-use) restrict
  programmatic use and plug-in redistribution. This integration accepts
  individually licensed, manually acquired local files only. It does not
  redistribute, use an API, scrape or mirror the service.
