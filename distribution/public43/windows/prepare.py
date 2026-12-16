"""Manual setup: verify the complete payload from NSIS-private storage before activation."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
MEDIA = Path(__file__).resolve().parent / "media"
sys.path.insert(0, str(MEDIA))
from manage import safe, verify
from core_local43 import install as install_core
from distribution.win_verify import standard_token

SLOT = 'XCE-Public-4.3-p5'


def install(media, pin, location, commit):
    if not standard_token():
        raise RuntimeError("Standard user required")
    local = Path(os.environ['LOCALAPPDATA'])
    if not local.is_absolute() or not local.is_relative_to(Path.home()) or location != local / SLOT:
        raise ValueError("Unexpected destination")
    if len(str(location)) > 99:
        raise ValueError("Profile path too long")
    info = verify(media, pin, 'preview')
    if info['commit'] != commit or info['target'] != 'Windows-x64':
        raise ValueError("Unexpected release")
    safe(location)
    target = safe(location / 'app')
    if target.exists():
        verify(target, pin, 'preview')
    elif location.exists() and any(location.iterdir()):
        raise ValueError("Destination is not empty")
    if shutil.disk_usage(local).free < 64 * 1024**2 + sum((media / k).stat().st_size for k in info['files']):
        raise OSError("Insufficient space")
    install_core(media)
    for action in ("audit", "dependencies", "doctor"):
        subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(media / "start.py"), action],
                       check=True, timeout=120, cwd=Path(sys.executable).parent, stdout=sys.stderr)
    verify(media, pin, 'preview')
    if target.exists():
        return
    location.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=location) as temp:
        safe(Path(temp))
        stage = Path(temp)/'app'
        shutil.copytree(media, stage)
        verify(stage, pin, 'preview')
        safe(target)
        stage.rename(target)


if __name__ == '__main__':
    if len(sys.argv) != 5 or sys.argv[4] != "--interactive-core-consent":
        raise SystemExit("Interactive prerequisite consent required")
    install(MEDIA, sys.argv[1], Path(sys.argv[2]), sys.argv[3])
