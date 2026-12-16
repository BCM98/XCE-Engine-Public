# XCE .3 non-production QA

This branch is not a release or an updater feed. It runs exactly the signed-off
public source snapshot and reviewed candidate hashes, not whatever happens to be
on the default branch. A successful build is not a successful native test.

The four independent fixture ZIPs contain the original outputs of the profiles in
distribution/public43/README.md. Their names, image order and SHA-256 receipts
are fixed to avoid changing a rendered example across different drivers or
filesystems. Each master.json records its provenance. They contain no external
references or personal imports. The two original procedural studies, XCE textures,
rigs, outfits and motions use the project's Apache-2.0 terms. The adult foundation
data uses CC0-1.0 as documented in recipes/real-human. No application add-on,
third-party tool, credential, or installer is stored in these archives.

One standard Linux job reconstructs all candidates using pinned dependencies
and release input hashes. It exposes only the three exact, unsigned QA files
as a single one-day artifact after all three output pins match. This artifact
is visible to signed-in readers, not a stable software download. No release
or default-branch writes are made by the workflow.

On hosted Windows Server 2022, the controller creates two temporary, distinct
non-administrative profiles. Only those profiles launch the installer. They
check silent update refusal, setup, CLI, installed inventory, shortcuts and
removal. On each Mac architecture two fresh local homes check ZIP inventory,
CLI, launcher and loopback APIs, four offline samples and the lack of unapproved
downloads. The tests do not sign, notarize, bypass OS controls, run an AI,
or validate end-user graphical appearance, physical GPU, network installation
of optional tools or an automatic product upgrade.
