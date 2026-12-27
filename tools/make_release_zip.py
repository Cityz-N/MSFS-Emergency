"""Build the downloads for GitHub and flightsim.to: one folder for the MSFS Community folder, with the companion inside it.

    MSFS-Emergency-v<version>.zip
        msfs-emergency/                         extract into the Community folder of MSFS 2020 or 2024
            README.txt
            layout.json, manifest.json, html_ui/, InGamePanels/, SimObjects/
            MSFS Emergency companion/
                MSFS Emergency.exe              run this on the PC
                _internal/                      support files, keep next to the exe
                LICENSE.txt, LICENSE-Microsoft-Rocketbox.txt, LICENSE-Vehicles-CC-BY-4.0.txt

MSFS only loads the files listed in layout.json, so the companion folder does not affect the simulator.
Our own vehicles and people are in it (SimObjects). Stairs, the airport fire truck and dressed passengers are not: the companion makes them on
the user's PC from what is there, as a second package (msfs-emergency-vehicles).
One standard download, and one for each ultrawide screen shape: the same files, only the panel's frame differs.

    python tools/build_exe.py
    python tools/make_release_zip.py
"""
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST, PANEL = ROOT / "dist", ROOT / "panel"
VERSION = re.search(r'^VERSION = "([^"]+)"', (ROOT / "companion" / "run.py").read_text(encoding="utf-8"), re.M).group(1)
VARIANTS = [("16x9", "", ""),
            ("21x9", "21-9-wide-", "THIS IS THE 21:9 ULTRAWIDE VERSION (2560x1080, 3440x1440). On a 16:9 screen use the standard\ndownload instead: there, this version puts part of the panel off the screen.\n\n"),
            ("32x9", "32-9-wide-", "THIS IS THE 32:9 SUPER ULTRAWIDE VERSION (5120x1440). On a 16:9 or 21:9 screen use the matching\ndownload instead: there, this version puts part of the panel off the screen.\n\n")]
README = f"""MSFS EMERGENCY  {VERSION}
Made-up emergencies and events for your flights in MSFS 2020 and 2024, with conversations and consequences.
With fire trucks, ambulances, police cars and their crews on the airport. Free, no accounts, no other add-ons needed.

QUICK START
1. The "msfs-emergency" folder goes into the MSFS Community folder. If you are reading this inside
   your Community folder, this is already done.

2. Start the companion: double-click "MSFS Emergency.exe" in the folder
   "MSFS Emergency companion", next to this file
   (keep the "_internal" folder next to it).
   - There is no window: look for the red icon with a white star next to the clock.
     Double-click it for the settings, right-click it to quit.
   - Windows SmartScreen may warn because the app isn't signed: "More info" > "Run anyway".
   - Tip: make a desktop shortcut, or let it start with MSFS (Settings > Setup).

3. In MSFS, click the MSFS Emergency icon in the toolbar. A small round icon appears:
   click it to open the card, drag it anywhere, right-click it for a quick look.
   The panel doesn't open, or you have a second screen? Right-click the icon next to the clock and
   choose "Open the panel in the browser": the same panel, as a page on this PC.
   If it doesn't open in the simulator, click its icon there, then press "Check my setup" and "Copy report"
   in Settings > Setup, and send the report to the author: it says how far the panel got.

4. Fly. Sooner or later, somebody will call you. Or plan an event yourself in the card.
   Tip: type your SimBrief user name in Settings > Events, so that the stories know your flight
   (passengers or cargo, alternate airport).

VEHICLES AND PEOPLE
Fire trucks, ambulances, police, a hazmat truck, engineers and buses drive on the airport's taxiways,
put out fires with water and foam, and take care of your passengers. They are in this download (only
the airport operations car is the simulator's own): press "Dispatch now" in the panel. If you ditch, up to three rescue boats and a helicopter with a
searchlight come. If you land away from an airport, the vehicles come there, with two helicopters.

Extras, made on your PC with one button (Settings > Setup > "Make the extras", with MSFS closed):
  - from MSFS itself: passenger stairs that reach your door, and an airport fire truck with a turning cannon
  - from GSX by FSDreamTeam, only if you have it: passenger animations and handcuffed variants
They go into the Community folder of each simulator, as "msfs-emergency-vehicles". If you keep your
add-ons in another folder and link them one by one into Community, link that folder too.
What is made there is for your own PC only: please do not share it.
Passengers and crew are included. GSX is optional and adds more passenger appearances.
The companion reads installed walk clips locally. The included figures have dedicated
stair, slide, running and police escort animations. For these on compatible GSX figures,
close MSFS and use Settings > Setup > Make the extras (or Make them again). Repeat
after updating GSX passengers. Your installed GSX files are only read.

Nothing breaks in the simulator: events are stories, and you decide what to do.
On VATSIM or IVAO, a controller may ask you to drop an emergency, and you must then do so.

UPDATING: quit the companion, delete the old "msfs-emergency" folder, extract the new one.
Your history and settings are kept in %APPDATA%\\MSFSEmergency. The extras stay; the settings
page tells you if they have to be made again. Coming from version 2 or older, make them again once.
REMOVING: first turn off "Start with the simulator" in Settings > Behaviours if you turned it on, and press
"Remove them" for the extras, then quit the companion and delete the folder.

Not affiliated with Microsoft, Asobo, FSDreamTeam, SimBrief, VATSIM or IVAO.
For flight simulation only.

FREE, NOT FOR SALE: you may share this mod for free, but neither it nor any part
of it may be sold or be part of anything paid. See "LICENSE.txt" in the
companion's folder. The parts by others keep their own licenses.

Sounds: see companion/sounds/CREDITS.txt (CC0).
The people are made from the Microsoft Rocketbox avatars, Copyright (c) 2020 Microsoft (MIT License, see
"LICENSE-Microsoft-Rocketbox.txt" in the companion's folder).
The police car, command car, ambulance, fire engine, hazmat truck, service truck and television van are based on
"Generic civil service vehicles pack" (https://sketchfab.com/3d-models/generic-civil-service-vehicles-pack-8ff2a13f30914932a70c7950cfa58465)
by Comrade1280 (https://sketchfab.com/comrade1280), licensed under CC BY 4.0
(http://creativecommons.org/licenses/by/4.0/), and were changed: see "LICENSE-Vehicles-CC-BY-4.0.txt" there.
"""


def package(shape, to):
    """The Community package for one screen shape."""
    shutil.copytree(PANEL / "html_ui", to / "html_ui")
    icon = to / "html_ui" / "icons" / "toolbar" / "ICON_TOOLBAR_MSFS_EMERGENCY.svg"
    second = to / "html_ui" / "Textures" / "Menu" / "toolbar"       # older and newer simulators look in different places
    second.mkdir(parents=True)
    shutil.copy2(icon, second / icon.name)
    (to / "InGamePanels").mkdir()
    shutil.copy2(PANEL / "compiled" / f"msfs-emergency-{shape}.spb", to / "InGamePanels" / "msfs-emergency.spb")
    shutil.copytree(PANEL / "SimObjects", to / "SimObjects")
    files = sorted(p for p in to.rglob("*") if p.is_file())
    (to / "layout.json").write_text(json.dumps({"content": [{"path": p.relative_to(to).as_posix(), "size": p.stat().st_size,
                                                             "date": int(p.stat().st_mtime * 10_000_000) + 116444736000000000} for p in files]}, indent=1))
    total = sum(p.stat().st_size for p in files) + (to / "layout.json").stat().st_size
    (to / "manifest.json").write_text(json.dumps({
        "dependencies": [{"name": "fs-base-propdefs", "package_version": "0.1.2"}, {"name": "fs-base-ui", "package_version": "0.1.10"}],
        "content_type": "MISC", "title": "MSFS Emergency", "manufacturer": "", "creator": "Cityz-N", "package_version": VERSION,
        "minimum_game_version": "1.35.21", "release_notes": {"neutral": {"LastUpdate": "", "OlderHistory": ""}}, "total_package_size": f"{total:020d}"}, indent=2))


def main():
    app = DIST / "MSFS Emergency"
    if not (app / "MSFS Emergency.exe").exists():
        sys.exit("Build the companion first: python tools/build_exe.py")
    for shape, part, note in VARIANTS:
        stage = DIST / "release" / "msfs-emergency"
        if stage.parent.exists():
            shutil.rmtree(stage.parent)
        stage.mkdir(parents=True)
        package(shape, stage)
        own = stage / "MSFS Emergency companion"
        shutil.copytree(app, own)
        (stage / "README.txt").write_text(note + README, encoding="utf-8", newline="\r\n")
        shutil.copy2(ROOT / "LICENSE", own / "LICENSE.txt")
        for text in ("LICENSE-Microsoft-Rocketbox.txt", "LICENSE-Vehicles-CC-BY-4.0.txt"):
            shutil.copy2(PANEL / text, own / text)
        out = DIST / f"MSFS-Emergency-{part}v{VERSION}.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in sorted(stage.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(stage.parent).as_posix())
        print(f"{out}  ({out.stat().st_size / 1_048_576:.1f} MB)")
    shutil.rmtree(DIST / "release")


if __name__ == "__main__":
    main()
