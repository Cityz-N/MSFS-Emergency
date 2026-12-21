"""Makes the optional voice download: dist/voices/MSFS-Emergency-Voices-<n>.zip, and writes its size and fingerprint to companion/data/voices.json.

    pip install onnxruntime numpy pyinstaller==6.11.1
    python -X utf8 build_voices.py <folder with model.onnx and voices.bin> [number]

model.onnx: kokoro-v1.0.int8.onnx, voices.bin: voices-v1.0.bin, both from https://github.com/thewh1teagle/kokoro-onnx/releases (model-files-v1.0).
Upload the zip as it is: a companion only accepts the file that it was built with."""
import hashlib
import importlib.metadata as md
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "companion" / "events.py").is_file())
sys.path.insert(0, str(ROOT / "companion"))
import voices  # noqa: E402

ADDRESS = "https://github.com/Cityz-N/MSFS-Emergency/releases/download/voices-{0}/MSFS-Emergency-Voices-{0}.zip"
NOTE = """Optional voices for MSFS Emergency. The companion starts this program by itself; there is nothing to run here.

Kokoro-82M, the voice model, by hexgrad: Apache License 2.0 (licenses/Kokoro-Apache-2.0.txt). Changed: 8-bit version by the kokoro-onnx
project (MIT), and only some of its voices are included. https://huggingface.co/hexgrad/Kokoro-82M
ONNX Runtime by Microsoft: MIT. NumPy: BSD. Python: PSF. Their licences are in the folder "licenses".
The voices are made by a computer. They are not recordings of real people.
"""


def main():
    import numpy as np
    src, n = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1
    work, out = ROOT / "build" / "voices", ROOT / "dist" / "voices"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    out.mkdir(parents=True, exist_ok=True)
    name = Path(voices.EXE).stem
    cmd = [sys.executable, "-B", "-m", "PyInstaller", "--onedir", "--noupx", "--noconsole", "--noconfirm", "--log-level", "WARN", "--name", name, "--icon", str(ROOT / "companion" / "web" / "app.ico"),
           "--distpath", str(work / "out"), "--workpath", str(work / "work"), "--specpath", str(work)]
    cmd += ["--collect-submodules", "numpy._core", "--disable-windowed-traceback"]            # NumPy loads some of these from C, where PyInstaller cannot see it
    for m in ("phonemizer", "espeakng_loader", "kokoro_onnx", "sympy", "PIL", "tkinter", "matplotlib", "scipy", "pandas", "onnx", "psutil", "joblib", "setuptools"):
        cmd += ["--exclude-module", m]
    subprocess.run(cmd + [str(HERE / "speak.py")], check=True, env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(work / "cache")})
    to = work / "out" / name
    shutil.copy2(src / "model.onnx", to / "model.onnx")
    used = sorted({v for r in [*voices.ROLES.values(), *voices.CAPTAIN.values()] for v in r[0]} | {d for d, _ in voices.TONE.values()})
    with np.load(src / "voices.bin") as v:
        mean = np.mean([v[k].astype(np.float32) for k in v.files if k[:2] in ("af", "am", "bf", "bm")], axis=0)     # the average English voice: what "stronger" is measured from
        np.savez_compressed(to / "voices.npz", _mean=mean.astype(np.float16), **{k: v[k].astype(np.float16) for k in used})
    from kokoro_onnx.tokenizer import Tokenizer         # only for its list of sounds
    (to / "vocab.json").write_text(json.dumps(Tokenizer().vocab, ensure_ascii=False), encoding="utf-8")
    lic = to / "licenses"
    lic.mkdir()
    for pkg, start in (("onnxruntime", "ONNX Runtime"), ("numpy", "NumPy"), ("kokoro-onnx", "kokoro-onnx")):
        for f in md.files(pkg):
            if any(w in f.name.upper() for w in ("LICENSE", "THIRDPARTY")) and f.locate().is_file() and f.suffix != ".py":
                shutil.copy2(f.locate(), lic / f"{start} {'-'.join(p for p in f.parts[1:] if p != 'licenses')}".replace(".txt", "").replace(".md", "").__add__(".txt"))
    apache = next(f.locate() for f in md.files("packaging") if f.name == "LICENSE.APACHE")
    shutil.copy2(apache, lic / "Kokoro-Apache-2.0.txt")
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", lic / "Python.txt")
    (to / "README.txt").write_text(NOTE, encoding="utf-8", newline="\r\n")
    bad = [p for p in to.rglob("*") if "espeak" in p.name.lower() or "phonemizer" in p.name.lower()]
    assert not bad, bad                 # those are GPL and must not be in here
    z = out / f"MSFS-Emergency-Voices-{n}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as f:
        for p in sorted(to.rglob("*")):
            if p.is_file():
                f.write(p, p.relative_to(to).as_posix())
    d = {"version": n, "url": ADDRESS.format(n), "size": z.stat().st_size, "sha256": hashlib.sha256(z.read_bytes()).hexdigest()}
    (ROOT / "companion" / "data" / "voices.json").write_text(json.dumps(d, indent=1), encoding="utf-8")
    print(f"{z}: {z.stat().st_size / 1e6:.0f} MB, {sum(p.stat().st_size for p in to.rglob('*') if p.is_file()) / 1e6:.0f} MB unpacked, {len(used)} voices")


if __name__ == "__main__":
    main()
