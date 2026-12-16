# XCE public preview · macOS 14+

This offline recipe builds an Intel or Apple Silicon ZIP containing XCE.app, a short installation note in three languages, and a SHA-256 inventory. It does not sign with Developer ID, notarize, install on the host, open a browser, download packages or publish a release. The native app launches the browser UI over loopback using embedded CPython 3.12; no user Python installation is needed. Nothing is installed by copying files into the system interpreter.

## Trusted inputs

Use an audited, fresh public checkout and a separate build directory on Linux x86-64. Use Python 3.12, Git, a C compiler, GNU coreutils, zstd, and Zig 0.14.1 (Linux x86-64 Zig binary from the ziglang package; compile.sh checks its SHA-256 before use). No privileged installation is needed.

- Assemble the matching public application using the parent packaging recipe. Exclude the distribution/public43 build tree and all optional Factory wheels from the staged app. Keep its immutable manifest SHA-256 receipt. Input checks require all six core wheels unchanged, the reviewed target lock, the four generated sample folders with master.glb and native.png listed in each SHA256SUMS, and the pinned Three.js modules.
- Supply both matching [Astral CPython release archives](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) for the target in one directory: cpython-3.12.16+20261215-ARCH-apple-darwin-install_only_stripped.tar.gz and cpython-3.12.16+20261215-ARCH-apple-darwin-pgo+lto-full.tar.zst. ARCH is aarch64 for arm64, x86_64 for x64. Keep the literal plus signs in the filenames. The script verifies the SHA-256 of each archive, takes only runtime files from the former and license texts selected by the latter's Python metadata. It excludes pip, ensurepip and Tcl/Tk.
- Use only the reviewed icon, launcher source and interpreter. Do not repack a previous app or add untracked libraries. A different launcher hash or lock requires a separate review.

## Build

Run from the public checkout. Set BUILD to a fresh absolute directory outside the checkout; ZIG to the pinned Zig executable; ARCH to arm64 or x64; APP, DEPS, SAMPLES and RUNTIMES to the staged app, locked dependency cache, sample root and CPython archive directory respectively; and MANIFEST_SHA256 to the trusted receipt for this target. Compile once for both architectures.

```sh
MAC=distribution/public43/macos
bash "$MAC/compile.sh" "$ZIG" "$BUILD/launchers"
python3 -I -B "$MAC/build_macos.py" \
  --arch "$ARCH" --repo "$PWD" --commit "$(git rev-parse HEAD)" \
  --app "$APP" --manifest-sha256 "$MANIFEST_SHA256" \
  --launchers "$BUILD/launchers" --deps "$DEPS" --samples "$SAMPLES" \
  --python-archives "$RUNTIMES" --output "$BUILD/result-$ARCH"
```

Use an output directory that does not yet exist. For an offline synthetic checkout, only after independently matching the entire Git tree to the intended public commit, pass the verified full public SHA to --commit and the matching Git tree SHA to --tree instead of relying on the local synthetic commit ID.

## Validation and limitations

The Linux launcher contract checks path resolution, UTF-8, argument isolation and missing prerequisites. The packager checks architecture, Mach-O loader references, path safety, executable bits, icon and plist, public source inventory, wheel contents, generated masters and complete ZIP readback. The upstream Pillow libjpeg binary contains an unused build search path; the audit permits that exact metadata only in the pinned binary and rejects all @rpath loads in its presence. ARM64 linker seals are not publisher signatures.

Before publishing, test the exact ZIP on both native architectures with a clean workspace. Verify startup, local language changes, all four offline samples, refusal of unapproved downloads, explicit Factory setup, Godot and OpenGL prerequisites, and a clean quit. Check actual browser rendering separately. Do not infer Gatekeeper acceptance from a command-line test. Keep system protections enabled; if the OS blocks the unsigned preview, wait for a signed release.
