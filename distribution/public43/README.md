# XCE 4.3.0-preview.6 · build from the public source

These are unsigned preview packaging tools. They do not publish, sign, enable upgrades or grant access to external accounts. Do not disable OS protections.

## Prepare the application

Use a clean checkout of the reviewed packaging commit, Linux, CPython 3.12, the locked core and Factory dependencies, Godot 4.7.2 and OpenGL 3.3. Keep caches and generated outputs outside the source directory. For each of the four profiles (male, creature, real-female, real-male), generate with:

    xce produce PROFILE /absolute/fresh/work/PROFILE --delivery 3d --count 4 --size 256 --hero 2048

Copy only each generated master directory (its SHA256SUMS, original master.json, GLB and images) to SAMPLES/PROFILE. Use independently generated public examples, never imported personal references. The native release-packaging checks require the 2048 px hero. The local source-built Studio can omit it. Pass a Three.js r187 root containing the exact six files in adapters/web40/modules.sha256 including LICENSE.

Gather the six CORE wheels per target listed in locks/ into WHEELS from their recorded PyPI URLs. No wheel is stored in Git. Supply SAMPLES, THREE, WHEELS and a new OUT as absolute paths:

    python3.12 -B distribution/public43/stage.py SAMPLES THREE WHEELS OUT

The stage script checks the public application tree separately from this recipe directory. Use a real Git checkout. When assembling a verified Git tree without remote history, --commit and --tree-pin must come from the same authenticated GitHub response for BCM98/XCE-Engine-Public and match the local Git tree. Never claim an unverified source commit.

The three generated app directories are inputs for the native wrappers, not standalone installers. Retain every license, the Three.js notice, core wheel legal files, all CPython notices and operator-facing notices. Test each final installer, not only the source CLI or unwrapped directory.

## Runtime boundaries

The Launcher and four 3D demonstrations work without Factory downloads. The new Launcher source presents one scoped review for the missing Factory downloads. On Windows x64 this may include the five pinned PyPI wheels and the pinned portable Godot 4.7.2 archive from the official Godot GitHub release; on macOS it includes only the wheels. The Mac operator installs the reviewed Godot Universal app in Applications separately. Do not include Blender, a system Python, or graphics drivers in Factory consent. The installer verifies size and hashes, retains upstream notices, and stages only under the current user's data directory without global package installation or PATH changes. Restart XCE to activate newly cached Python libraries. The OpenGL 3.3 check uses the existing driver and does not install or update one. The downloadable Windows preview.5 and macOS preview.4 assets predate this combined approval.

Keep the automatic updater locked. A local functional check does not establish code signing, notarization, operating system approval, visual quality or long-term compatibility.

## Verify and package

To test refusal, nonce expiry, replay prevention, activation and inventory checks with no network request, first cache the five optional Factory wheels for each target from the same locks. The test copies them into temporary working directories only:

    python3.12 -I -B distribution/public43/verify_factory.py WHEELS

For the Windows x64 preview.7 private QA candidate, see [Setup with private Python](windows/PRIVATE-RUNTIME.md). The previous [Preview 6 external-runtime packaging](windows/EXTERNAL-RUNTIME.md) is historical. Use a Linux x86-64 builder, the exact pinned Debian NSIS inputs (nsis amd64 and nsis-common all, 3.11-1), and the exact reviewed Astral Windows x64 runtime archive. The input-lock/manifest hashes are rechecked; the Windows wrapper retains six extracted, pinned Core distributions and leaves optional packages out. It does not update public Preview 6 or Mac packages.

    python3.12 -B distribution/public43/windows/build.py --app OUT/Windows-x64 --source . --commit COMMIT --app-pin SHA256_OF_APP_MANIFEST --deps WHEELS --inputs WIN_INPUTS --runtime REVIEWED_ASTRAL_ARCHIVE --icons distribution/public43/icons --output FRESH_DIR --acknowledge-runtime-review

This output is for private QA only. Keep its receipt labeled native NOT_RUN until exact Windows evidence exists. Do not distribute the bundle until the runtime redistribution review is complete.

For Intel and Apple Silicon see [macOS packaging](macos/README.md). Keep each platform's SHA-256 inventory and test record alongside the candidate. A dry run on the builder does not replace native testing.

## Default browser startup

Use the installed XCE shortcut on Windows or XCE.app on macOS. The launcher
waits for its private loopback site, then asks the OS to open the default
browser once. If the page cannot confirm startup, it offers to copy the
private address locally. Never share or log a launch address. No browser
preference, registry association or system protection is changed.

For an unattended CLI session set XCE_NO_BROWSER=1 explicitly. Only in this
mode does the launcher return its local address over stdout. Pipe it to a
trusted local process, not a build log. Scripted HTTP tests do not establish
that clicking an OS shortcut works. XCE_BROWSER_QA is an optional isolated
test nonce (32 lowercase hex characters). Only this opt-in creates a
per-process event receipt named .xce-browser-NONCE.json in the user's home,
with sanitized JSON Lines; it never contains the address or token.

The Windows and macOS packages use native URL associations. Linux source
runs use xdg-open and may expose the loopback URL to the local process list.
Run the offline launcher regression suite with:

    python3.12 -I -B distribution/public43/test_browser43.py
