# XCE Launcher · Windows x64 updates

## User controls

* Existing 4.3 builds do not contain this connector. **Once**, obtain the new trusted XCE
  bootstrap from the publisher through an authenticated channel. Verify its signature before use.
  This source preview is not such an installer. Its empty publisher pin disables update traffic.
* **Check now** inspects the latest stable release. Check the filename, size and SHA-256 and
  click **Download installer** to stage that specific release. **Check GitHub and download updates
  automatically** is off by default. Enable it to check on Launcher startup and at most daily
  while its panel is open. Manual checks are independent. Turning it off cancels an active
  transfer. Rendering defers automatic transfer; no task or service runs outside Launcher.
* The only network destination is the public XCE release on GitHub and its release CDN.
  No API credentials, project data, AI keys or model files are sent. A normal network request
  discloses network metadata including your IP to GitHub. AST and third-party tools are separate.
* On success **Show update folder** rechecks the signed manifest and bytes. Save work, quit
  XCE, then (for a manual update) run **only** the named verified installer and choose your existing XCE folder.
  Check Windows publisher details. Never bypass OS warnings. A manifest signature authenticates
  the signed hash; it is **not** an Authenticode certificate. Downloads alone never authorize installation.
* Settings, release records and installers live under `%LOCALAPPDATA%\XCE\Updates`, outside the
  installed app and your workspace. A later successful stage discards only the matching previous
  verified installer. If authentication fails, do not run the file. Keep the working installation;
  retry after checking system time, available disk, connectivity or publisher status.
  Launcher's updater does not edit project files, model assets, dependency links or language.

## Optional automatic installation

* With auto-download enabled, opt into **Install automatically when I choose Quit**.
  This second switch is off by default. Requires a new trusted bootstrap installed in
  the default per-user Windows folder, launched through its shortcut as a standard user.
  Save work and close Studio before choosing **Quit**. Closing a tab alone never installs.
  The Launcher refuses to quit during its active build. Only a completed stage is eligible.
* The wrapper waits for normal Launcher exit and takes an exclusive lock. It revalidates
  the signed release, SHA-256 and Windows Authenticode signature under a read-only lock.
  Setup must match the pinned publisher and XCE unattended protocol. No shell commands,
  destinations, elevation requests or flags can be supplied by a feed. Another running
  session defers installation. A failed handoff does not silently rerun the same package;
  check status on next launch. Take the manual path or use Rollback after saving your work.
* The unattended installer uses side-by-side activation with the existing modules and
  previous version retained. The bootstrap wrapper itself is never overwritten by this
  path; upgrading that runtime or rotating trust requires separate manual installation.

## Release requirements for maintainers

1. The release authority controls an **XCE-only** RSA-3072 signing key, public exponent 65537.
   Keep private keys outside source, app, client machine and logs. Review and embed the
   authenticated 768-character hexadecimal public modulus in `PUBLISHER_MODULUS` in
   `distribution/updates43.py` at build time. Never fetch this pin from the feed. Set
   `CURRENT_VERSION` to the actual build (e.g. `4.3.0-preview.2`); bump it before every build.
   Pin rotation requires a separately authenticated bootstrap. Distribute only audited and
   publisher-signed Windows setups. Do not release internal evaluation packages.
2. Use the repository `BCM98/XCE-Engine-Public`, latest **stable** release tag `vX.Y.Z`,
   not a draft, prerelease or alternate mirror. The filename is exactly
   `XCE-X.Y.Z-Windows-x64-Setup.exe`. Apply Windows code signing **before** measuring it.
   The maximum installer size is 512 MiB. Prepare UTF-8 `update.json` with exactly these
   fields (illustrative, not a usable signature or release):
   ```json
   {"schema":1,"product":"XCE","version":"4.4.0","platform":"windows-x64","filename":"XCE-4.4.0-Windows-x64-Setup.exe","sha256":"<64 lowercase hex characters>","size":123456,"expires":"2027-01-01T00:00:00Z"}
   ```
3. Sign the **exact file bytes** with RSA PKCS#1 v1.5 / SHA-256 (not PSS); save the raw
   384-byte signature as `update.json.sig`. Upload all three assets to a draft and confirm
   GitHub asset sizes and SHA-256 digests, then publish atomically. No signature in this repo
   should ever be used as a production key. Never replace existing stable versions. The
   updater checks the tag, product, platform, freshness, verified-highest version, signed hash,
   size and AMD64 PE marker before exposing a newly staged setup. Do not change repository
   ownership or release CDN assumptions without auditing `release_feed.py`.
4. For unattended releases add an optional signed field
   `"install":"per-user-nsis-s-v1"`. Without it, staging only. Pin the SHA-256 of the
   Authenticode signing certificate (leaf, DER) in `distribution/install43.py`. Require
   signed PE resources ProductName = XCE, ProductVersion = X.Y.Z, FileDescription =
   XCE-AUTO-1. The installer must accept **only** the documented unattended flow
   `/S /XCE-UPDATE-1`, support the versioned metadata in the inventory and perform
   a no-elevation per-user side-by-side update without touching the active wrapper.
   These setup build components are not included in this public source preview.
5. Validate a real N → N+1 installation on a clean Windows x64 machine. Confirm upgrade,
   language, tools, workspace, rollback and activation. A simulated feed, Linux test or
   successful source build does not certify the Windows installer.

Test the signed fixtures with `pytest` and `cryptography` in a test environment:
`python -m pytest -q tests/unit/test_updates43.py`. The ephemeral fixture signing key is never
saved. The tests neither contact GitHub nor execute a downloaded program.
