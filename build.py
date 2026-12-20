"""Сборка для Windows x64 в текущем окружении Python."""

import hashlib
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path


def main():
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        args = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--noconfirm",
            "--windowed",
            "--hidden-import",
            "_cffi_backend",
            "--onefile",
            "--noupx",
            "--name",
            "Pulse",
            "--workpath",
            work,
            "--specpath",
            work,
            "--distpath",
            str(dist.resolve()),
        ]
        for package in ("miniaudio", "pillow", "cffi", "pycparser", "tkinterdnd2", "pyinstaller", "rosu-pp-py"):
            for path in metadata.files(package):
                if "licenses" in path.parts and path.locate().is_file():
                    args.extend(["--add-data", f"{path.locate()}:licenses/{package}"])
        args.extend(["--add-data", f"{Path(sys.base_prefix) / 'LICENSE.txt'}:licenses/python"])
        subprocess.run([*args, str(Path("pulse.py").resolve())], check=True)
    subprocess.run([dist.resolve() / "Pulse.exe", "--self-test"], check=True, timeout=30)
    digest = hashlib.sha256((dist / "Pulse.exe").read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{digest}  Pulse.exe\n", encoding="ascii")
    print(digest)


if __name__ == "__main__":
    main()
