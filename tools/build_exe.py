"""Build the companion as a Windows program: dist/MSFS Emergency/MSFS Emergency.exe

    pip install pyinstaller==6.11.1
    python tools/build_exe.py

Needs SimConnect.dll, which is not in this repository: it comes with the free MSFS SDK (2020 or 2024). It is looked for in the
SDK's usual folder, next to companion/run.py, and at the path in the environment variable SIMCONNECT_DLL.
If the SDK of MSFS 2024 is there, its library comes along as SimConnect2024.dll: only that one can ask where the camera is, so that people are heard from there.
A folder and not a single self-extracting file, with proper file details: antivirus programs distrust the other kind.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPANION, WORK, OUT = ROOT / "companion", ROOT / "build", ROOT / "dist" / "MSFS Emergency"
NAME, TITLE = "MSFS Emergency", "MSFS Emergency"
VERSION = re.search(r'^VERSION = "([^"]+)"', (COMPANION / "run.py").read_text(encoding="utf-8"), re.M).group(1)
CAMERA = Path(r"C:\MSFS 2024 SDK\SimConnect SDK\lib\SimConnect.dll")
DLLS = [Path(os.environ.get("SIMCONNECT_DLL") or "-"), COMPANION / "SimConnect.dll", Path(r"C:\MSFS SDK\SimConnect SDK\lib\SimConnect.dll"), CAMERA]


def details(path):
    n = tuple(([int(x) for x in VERSION.split(".")] + [0] * 4)[:4])
    words = {"CompanyName": "Cityz-N", "FileDescription": TITLE + " companion for MSFS", "FileVersion": VERSION, "InternalName": NAME, "LegalCopyright": "(c) 2026 Cityz-N. Free, not for sale",
             "OriginalFilename": NAME + ".exe", "ProductName": TITLE, "ProductVersion": VERSION}
    path.write_text(f"VSVersionInfo(ffi=FixedFileInfo(filevers={n}, prodvers={n}, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)), kids=["
                    f"StringFileInfo([StringTable('040904B0', [{', '.join(f'StringStruct({k!r}, {v!r})' for k, v in words.items())}])]), "
                    "VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n", encoding="utf-8")


def main():
    if not importlib.util.find_spec("PyInstaller"):
        sys.exit("PyInstaller is needed: pip install pyinstaller==6.11.1")
    dll = next((p for p in DLLS if p.is_file()), None)
    if not dll:
        sys.exit(__doc__)
    WORK.mkdir(exist_ok=True)
    details(WORK / "version.txt")
    cmd = [sys.executable, "-B", "-m", "PyInstaller", "--onedir", "--noupx", "--noconsole", "--noconfirm", "--clean", "--log-level", "WARN", "--name", NAME,
           "--icon", str(COMPANION / "web" / "app.ico"), "--version-file", str(WORK / "version.txt"), "--paths", str(COMPANION), "--add-binary", f"{dll};."]
    if CAMERA.is_file():
        shutil.copy2(CAMERA, WORK / "SimConnect2024.dll")
        cmd += ["--add-binary", f"{WORK / 'SimConnect2024.dll'};."]
    else:
        print("no SDK of MSFS 2024: people are heard from the aircraft instead of from the camera")
    for f in ("web", "data", "sounds"):
        cmd += ["--add-data", f"{COMPANION / f};{f}"]
    cmd += ["--add-data", f"{ROOT / 'panel' / 'html_ui' / 'InGamePanels'};panel/html_ui/InGamePanels",
            "--distpath", str(WORK / "out"), "--workpath", str(WORK / "work"), "--specpath", str(WORK), str(COMPANION / "run.py")]
    subprocess.run(cmd, check=True, cwd=WORK, env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(WORK / "cache")})
    # Windows 10 and 11 supply these. Some Python environments collect extra copies.
    bundled = WORK / "out" / NAME / "_internal"
    for pattern in ("api-ms-win-*.dll", "ucrtbase.dll"):
        for library in bundled.glob(pattern):
            if library.is_file() and not library.is_symlink():
                library.unlink()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.parent.mkdir(exist_ok=True)
    shutil.move(WORK / "out" / NAME, OUT)
    print(f"{OUT / (NAME + '.exe')}: version {VERSION}, {sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.0f} MB, SimConnect from {dll.parent.parent.parent.name}")


if __name__ == "__main__":
    main()
