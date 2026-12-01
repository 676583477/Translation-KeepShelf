"""Build the Windows x64 portable folder from this source tree."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parent
env = os.environ.copy()
windows = Path(os.environ['SystemRoot'])
env['PATH'] = os.pathsep.join(map(str, (Path(sys.base_prefix), windows / 'System32', windows)))
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                "--onedir", "--windowed", "--name", "TKS", "--icon", "app.ico",
                "--hidden-import", "pystray._win32", "app.py"], cwd=root, env=env, check=True)
output = root / "dist/TKS"
for name in ("app.ico", "README.md", "EXTRA-DICTIONARY.md", "THIRD-PARTY.md", "LICENSE"):
    if (root / name).exists():
        shutil.copy2(root / name, output / name)
shutil.copytree(root / "notices", output / "notices", dirs_exist_ok=True)
