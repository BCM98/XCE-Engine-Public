"""Manual setup: verify the complete payload from NSIS-private storage before activation."""
import os
import shutil
import sys
import tempfile
from pathlib import Path
from manage import check, safe, verify
from distribution.win_verify import standard_token

SLOT = 'XCE-Public-4.3-p3'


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
        return
    if location.exists() and any(location.iterdir()):
        raise ValueError("Destination is not empty")
    if shutil.disk_usage(local).free < 64 * 1024**2 + sum((media / k).stat().st_size for k in info['files']):
        raise OSError("Insufficient space")
    check(media)
    verify(media, pin, 'preview')
    location.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=location) as temp:
        safe(Path(temp))
        stage = Path(temp)/'app'
        shutil.copytree(media, stage)
        verify(stage, pin, 'preview')
        safe(target)
        stage.rename(target)


if __name__ == '__main__':
    install(Path(__file__).resolve().parent / 'media', sys.argv[1], Path(sys.argv[2]), sys.argv[3])
