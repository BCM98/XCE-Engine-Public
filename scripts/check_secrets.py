"""Basic tracked content guard. Never echo matched secrets."""

import re
import subprocess
import sys
from pathlib import Path

pattern = re.compile(
    rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[a-zA-Z0-9]{30,}|github_pat_\w{40,}|AKIA[A-Z0-9]{16}|sk-[A-Za-z0-9_-]{32,}"
)
paths = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")
hits = [
    p
    for p in paths
    if p
    and (
        Path(p).is_symlink()
        or Path(p).stat().st_size > 8_000_000
        or pattern.search(Path(p).read_bytes())
    )
]
if hits:
    sys.exit("Review files: " + repr(hits))
print("Basic secret and size scan:", len(paths) - 1, "tracked files")
