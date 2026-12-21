"""The entry in MSFS's exe.xml, in a pretend folder: the real one is never touched."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "companion"))
with tempfile.TemporaryDirectory() as d:
    os.environ["ME_SIM_DIR"] = d
    import simstart
    f = Path(d) / "exe.xml"
    other = (b'<?xml version="1.0" encoding="Windows-1252"?>\r\n<SimBase.Document Type="Launch" version="1,0">\r\n  <Descr>Launch</Descr>\r\n'
             b'  <Launch.Addon>\r\n    <Name>Clearway for VATSIM</Name>\r\n    <Path>C:\\a b\\x.exe</Path>\r\n  </Launch.Addon>\r\n</SimBase.Document>\r\n')
    f.write_bytes(other)
    assert simstart.status() == {"available": True, "on": False}
    simstart.set_enabled(True)
    simstart.set_enabled(True)
    t = f.read_text()
    assert simstart.status()["on"] and t.count("MSFS Emergency companion") == 1 and "Clearway for VATSIM" in t and "run.py" in t and "pythonw" in t
    sys.frozen, real, sys.executable = True, sys.executable, "C:\\a & b\\MSFS Emergency.exe"       # as the built program
    simstart.set_enabled(True)
    t = f.read_text()
    assert t.count("MSFS Emergency companion") == 1 and "<Path>C:\\a &amp; b\\MSFS Emergency.exe</Path>" in t and "run.py" not in t
    del sys.frozen
    sys.executable = real
    simstart.set_enabled(False)
    assert f.read_bytes() == other, "everything else is kept byte for byte"
    f.write_bytes(b"<broken")
    try:
        simstart.set_enabled(True)
        raise SystemExit("a broken file must be left alone")
    except ValueError:
        assert f.read_bytes() == b"<broken"
    f.unlink()
    simstart.set_enabled(True)
    assert simstart.status()["on"]
print("all passed")
