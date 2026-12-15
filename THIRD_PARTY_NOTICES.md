# XCE source distribution: notices

- XCE code is Apache-2.0 (see LICENSE and NOTICE).
- The adult head and neck data and their morph sources are geometry from MPFB2 under CC0-1.0, pinned to https://github.com/makehumancommunity/mpfb2/tree/232321450cb8f1090efb30dd70465c6749dc94d6. The two NPZ packages contain derived geometry and original XCE pigment maps; provenance, output hashes and the complete CC0 legal text are in recipes/real-human/. No MPFB application or extension code is bundled.
- The local browser builder takes a user-supplied Three.js r187 runtime (MIT). It checks every copied file and preserves the original LICENSE, including loader and utilities. The source archive does not include Three.js itself.
- Python, NumPy, SciPy, Pillow, Pydantic, ModernGL, glcontext and OpenCV are installed separately by the operator and are not distributed in this source archive. Original upstream licenses apply. Godot and optional Blender are separately distributed; this archive does not include their programs. Links in the Windows tool manifest point to exact official releases, but native Windows installation is not validated in this preview.
- No private reference photos, research outputs, external AI model weights, wheels, installers or project files are included.
