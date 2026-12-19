# Windows x64 external-runtime preview source

> Historical Preview 6 packaging. For the new private-runtime candidate and migration steps, see [Windows Setup with private Python](PRIVATE-RUNTIME.md).

This Windows-only source does not change the published macOS preview. The public
Windows preview is unsigned, does not auto-update, and does not bundle CPython,
the VC runtime, Core wheels, Factory libraries, Godot, Blender or an AI service.
Check the exact release notes for packaging and native test status.

## Prerequisites and setup

Install official [Python 3.12.10 for Windows x64](https://www.python.org/downloads/release/python-31210/)
separately, using the default Python.org install path. XCE also accepts a newer
final 3.12 x64 version in the same verified layout. The installer does not use
PATH, py.exe, Microsoft Store app aliases, Conda, virtual environments, arbitrary
custom roots, removable/UNC installs or the embedded ZIP. The XCE installer
does not install Python or ask for elevation. If Python is missing or cannot be
verified, the user can choose to open the official release page and rerun XCE
Setup after separately installing Python.

Setup checks the 64-bit PythonCore registration against the normal Python.org
installation directories and verifies the signatures of python.exe and
python312.dll using Windows trust. Before a signed candidate is selected, its
isolated Python process checks final Python 3.12.10+ and the Windows x64 ABI.
Standard user and system candidates are checked independently. Embedded
path overrides and virtual environments are refused. The signed
candidate paths are not assumed to cover every file in the separate Python
installation. The shortcut targets the absolute interpreter selected and
rechecked at setup time; it does not continuously authenticate later changes
to the user's Python installation. Rerun XCE Setup after moving or reinstalling
Python.

Review the localized list and explicitly allow the six locked Core Python
downloads. A verified cache is reused. Otherwise downloads are pinned to their
official PyPI URLs, validated by size and SHA-256, and atomically activated only
after extracted-file verification. The cache is per user. When an existing Core
cache is damaged, close XCE and rerun Setup. After consent, Setup stages and
verifies a replacement before moving the old cache aside; a failed download
does not move the previous cache. Setup refuses linked paths and does not
silently delete the preserved cache. Setup retries a temporary download failure
once per approved wheel within the same run, using a fresh temporary file. A
size or hash mismatch is not retried. Cancel or silent
setup does not download or install. No pip, global package installation,
PATH edits, required-admin workflow, automatic update or optional Factory
downloads occur in setup. Uninstall keeps the separate Python installation,
user projects, and verified shared user cache.

Open XCE from the installed shortcut to open the default browser. Additional
Factory libraries still use the existing explicit in-app consent flow.
The packaged manage.py supports read-only verification only. To open XCE use
the installed shortcut; rerun XCE Setup to recheck installation or use Windows
Installed Apps to uninstall. This installer does not support legacy side-by-side
management commands or automatic updates.

## Build inputs and verification

Stage the reviewed public app as described in the parent packaging README.
The existing staging command consumes/writes the pinned wheels on the build
host to verify the staged Core inventory; the Windows wrapper discards all
wheel payload bytes and records only hashes, legal notices and download pins.
Supply the two pinned Debian NSIS 3.11-1 inputs, not an embedded Python ZIP.
The Windows wrapper emits a new Windows-only artifact version; do not replace
any previous preview asset. Do not publicly release until the exact installer
has fresh native Windows evidence. No new native result is asserted here.
