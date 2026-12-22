"""Start with MSFS 2020 or 2024: this program's entry in the sim's exe.xml.

MSFS starts the programs listed in exe.xml when it loads. Other add-ons use the same file, so it's edited as text:
only MSFS Emergency's own entry is added or removed, everything else stays byte for byte, a copy is kept next to it
(exe.xml.msfs-emergency-backup), and a file that can't be read is left alone.
With both simulators installed, both get the entry.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

log = logging.getLogger("app")

NAME = "MSFS Emergency companion"
ENTRY = re.compile(rb"[ \t]*<Launch\.Addon>(?:(?!</Launch\.Addon>).)*?<Name>\s*" + NAME.encode() +
                   rb"\s*</Name>(?:(?!</Launch\.Addon>).)*?</Launch\.Addon>[ \t]*\r?\n?", re.S | re.I)
END = re.compile(rb"</SimBase\.Document>", re.I)
EMPTY = (b'<?xml version="1.0" encoding="utf-8"?>\r\n<SimBase.Document Type="Launch" version="1,0">\r\n'
         b'  <Descr>Launch</Descr>\r\n  <Filename>EXE.xml</Filename>\r\n</SimBase.Document>\r\n')


def sim_dirs() -> list[Path]:
    """The folders of every MSFS installed here (2020 and 2024, MS Store / Xbox app and Steam): where exe.xml goes."""
    over = os.environ.get("ME_SIM_DIR")               # tests never touch the real one
    if over is not None:
        return [Path(over)] if over and Path(over).is_dir() else []
    local, roaming = os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", "")
    found = [Path(local) / "Packages" / "Microsoft.FlightSimulator_8wekyb3d8bbwe" / "LocalCache",
             Path(roaming) / "Microsoft Flight Simulator",
             Path(local) / "Packages" / "Microsoft.Limitless_8wekyb3d8bbwe" / "LocalCache",
             Path(roaming) / "Microsoft Flight Simulator 2024"]
    return [d for d in found if (d / "UserCfg.opt").is_file()]


FROM_SIM = "--from-sim"         # started by MSFS: if it is running already, the second copy just ends, without opening a page


def our_program():
    """(program, command line): the exe, or from the source files Python without a console window, running run.py."""
    py = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return str(py), FROM_SIM
    w = py.with_name("pythonw.exe")
    return str(w if w.is_file() else py), f'"{Path(__file__).resolve().parent / "run.py"}" {FROM_SIM}'


def _programs(raw: bytes) -> list[tuple[str, str]]:
    """(name, path) of every program listed. Raises when the file isn't valid."""
    root = ET.fromstring(raw)
    return [((a.findtext("Name") or "").strip(), (a.findtext("Path") or "").strip()) for a in root.iter("Launch.Addon")]


def _encoding(raw: bytes) -> str:
    m = re.match(rb"\s*(?:\xef\xbb\xbf)?<\?xml[^>]*encoding=[\"']([\w\-]+)", raw)
    return m.group(1).decode() if m else "utf-8"


def _entry(exe, raw: bytes) -> bytes:
    nl = "\r\n" if b"\r\n" in raw else "\n"
    lines = ["  <Launch.Addon>", "    <Disabled>False</Disabled>", "    <ManualLoad>False</ManualLoad>",
             f"    <Name>{NAME}</Name>", f"    <Path>{escape(exe[0])}</Path>", f"    <CommandLine>{escape(exe[1])}</CommandLine>",
             "    <NewConsole>False</NewConsole>", "  </Launch.Addon>", ""]
    return nl.join(lines).encode(_encoding(raw), "xmlcharrefreplace")


def _write(path: Path, old: bytes | None, new: bytes) -> None:
    if old is not None:
        path.with_name(path.name + ".msfs-emergency-backup").write_bytes(old)
    tmp = path.with_name(path.name + ".msfs-emergency-tmp")
    tmp.write_bytes(new)
    tmp.replace(path)


def _change(folder: Path, exe) -> None:
    """Add (or update) MSFS Emergency's entry with this exe, or remove it (None)."""
    path = folder / "exe.xml"
    old = path.read_bytes() if path.is_file() else None
    if old is None and exe is None:
        return
    base = old if old is not None else EMPTY
    try:
        others = [p for p in _programs(base) if p[0].lower() != NAME.lower()]
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise ValueError("MSFS's exe.xml can't be read, so MSFS Emergency left it alone.") from exc
    new = ENTRY.sub(b"", base)
    if exe is not None:
        ends = list(END.finditer(new))
        if not ends:
            raise ValueError("MSFS's exe.xml has an unexpected layout, so MSFS Emergency left it alone.")
        at = ends[-1].start()
        new = new[:at] + _entry(exe, base) + new[at:]
    try:                                                    # the result has to be valid, with every other program kept
        after = _programs(new)
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise ValueError("MSFS's exe.xml couldn't be changed safely, so MSFS Emergency left it alone.") from exc
    mine = [p for p in after if p[0].lower() == NAME.lower()]
    if [p for p in after if p[0].lower() != NAME.lower()] != others or len(mine) != (0 if exe is None else 1):
        raise ValueError("MSFS's exe.xml couldn't be changed safely, so MSFS Emergency left it alone.")
    if new != base or old is None:
        _write(path, old, new)
        log.info("exe.xml: MSFS Emergency %s (%s)", "removed" if exe is None else "added", path)


def status() -> dict:
    """{"available": MSFS found here, "on": MSFS Emergency is in its exe.xml}"""
    dirs, on = sim_dirs(), False
    for d in dirs:
        try:
            on = on or any(n.lower() == NAME.lower() for n, _ in _programs((d / "exe.xml").read_bytes()))
        except (OSError, ET.ParseError, LookupError, ValueError):
            pass
    return {"available": bool(dirs), "on": on}


def update() -> bool:
    """Our entry from an older version (same program, other command line) gets the current one. True when it was changed."""
    exe, done = our_program(), False
    for d in sim_dirs():
        try:
            root = ET.fromstring((d / "exe.xml").read_bytes())
        except (OSError, ET.ParseError, LookupError, ValueError):
            continue
        for a in root.iter("Launch.Addon"):
            if (a.findtext("Name") or "").strip().lower() == NAME.lower() and (a.findtext("Path") or "").strip().lower() == exe[0].lower() \
                    and (a.findtext("CommandLine") or "").strip() != exe[1]:
                try:
                    _change(d, exe)
                    done = True
                except (OSError, ValueError):
                    pass
                break
    return done


def set_enabled(on: bool) -> None:
    dirs = sim_dirs()
    if not dirs:
        raise ValueError("MSFS wasn't found on this PC.")
    exe = our_program() if on else None
    try:
        for d in dirs:
            _change(d, exe)
    except OSError as exc:
        raise ValueError(f"MSFS's exe.xml couldn't be changed ({exc.strerror or exc}).") from exc
