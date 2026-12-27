"""Set up a fresh Docker volume and drop privileges before polling Telegram."""

import os
from pathlib import Path

os.umask(0o077)
if os.geteuid() == 0:
    if os.environ.get("DATA_DIR") != "/data":
        raise SystemExit("The container expects a dedicated volume at /data.")
    dest = Path("/data")
    if dest.is_symlink():
        raise SystemExit("Refusing a symlink as a data volume.")
    dest.mkdir(mode=0o700, exist_ok=True)
    os.chown(dest, 10001, 10001)
    os.chmod(dest, 0o700)
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)
os.execvp("python", ["python", "-u", "bot.py"])
