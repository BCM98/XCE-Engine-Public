# XCE source distribution: notices

- XCE code is Apache-2.0 (see LICENSE and NOTICE).
- The adult head and neck data and their morph sources are geometry from MPFB2 under CC0-1.0, pinned to https://github.com/makehumancommunity/mpfb2/tree/232321450cb8f1090efb30dd70465c6749dc94d6. The two NPZ packages contain derived geometry and original XCE pigment maps; provenance, output hashes and the complete CC0 legal text are in recipes/real-human/. No MPFB application or extension code is bundled.
- The local browser builder takes a user-supplied Three.js r187 runtime (MIT). It checks every copied file and preserves the original LICENSE, including loader and utilities. The source archive does not include Three.js itself.
- Python, NumPy, SciPy, Pillow, Pydantic, ModernGL, glcontext and OpenCV are installed separately by the operator and are not distributed in this source archive. Original upstream licenses apply. Godot and optional Blender are separately distributed; this source archive does not include their programs. The Windows tool manifest pins archives from their official release pages. Godot is available under the [MIT license and third-party notices](https://godotengine.org/license/); portable setup does not alter the upstream archive contents or their terms. Blender is optional authoring software and is not needed to build the included character presets. Native Windows installation is not validated in this preview.
- No private reference photos, research outputs, external AI model weights, wheels, installers or project files are included.


### Optional workflow adapters (Preview 7)
The new source contains XCE integration code and pin/metadata records only;
no third-party checkpoint, runtime, MetaHuman asset, private reference image or
private fit is distributed. Exact provider terms and license restrictions are
listed in the relevant provider spec. A source checkout or model must be
obtained separately, and applicable third-party license terms accepted
independently before use. The optional Humanoit MIT notice is retained at
`extensions/humanoit-xce/HUMANOIT-LICENSE.txt`; that notice does not license
MetaHuman character assets.
