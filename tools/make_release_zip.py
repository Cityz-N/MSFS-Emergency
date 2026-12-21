"""Build the downloads for GitHub and flightsim.to: one folder for the MSFS Community folder, with the companion inside it.

    MSFS-Emergency-v<version>.zip
        msfs-emergency/                         extract into the Community folder of MSFS 2020 or 2024
            README.txt
            layout.json, manifest.json, html_ui/, InGamePanels/
            MSFS Emergency companion/
                MSFS Emergency.exe              run this on the PC
                _internal/                      support files, keep next to the exe
                LICENSE.txt

MSFS only loads the files listed in layout.json, so the companion folder does not affect the simulator.
The vehicles and people are not in it: the companion makes them on the user's PC, as a second package (msfs-emergency-vehicles).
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
H145 = "https://discord.com/channels/426503612819046401/847608405609938994/1452480146996072469"
VARIANTS = [("16x9", "", ""),
            ("21x9", "21-9-wide-", "THIS IS THE 21:9 ULTRAWIDE VERSION (2560x1080, 3440x1440). On a 16:9 screen use the standard\ndownload instead: there, this version puts part of the panel off the screen.\n\n"),
            ("32x9", "32-9-wide-", "THIS IS THE 32:9 SUPER ULTRAWIDE VERSION (5120x1440). On a 16:9 or 21:9 screen use the matching\ndownload instead: there, this version puts part of the panel off the screen.\n\n")]
README = f"""MSFS EMERGENCY  {VERSION}
Made-up emergencies and events for your flights in MSFS 2020 and 2024, with conversations and consequences.
Optionally, real fire trucks, ambulances, police cars and their crews on the airport. Free, no accounts.

QUICK START
1. The "msfs-emergency" folder goes into the MSFS Community folder. If you are reading this inside
   your Community folder, this is already done.

2. Start the companion: double-click "MSFS Emergency.exe" in the folder
   "MSFS Emergency companion", next to this file
   (keep the "_internal" folder next to it).
   - There is no window: look for the red icon with a white star next to the clock.
     Double-click it for the settings, right-click it to quit.
   - Windows SmartScreen may warn because the app isn't signed: "More info" > "Run anyway".
   - Tip: make a desktop shortcut, or let it start with MSFS (Settings > Program).

3. In MSFS, click the MSFS Emergency icon in the toolbar. A small round icon appears:
   click it to open the card, drag it anywhere, right-click it for a quick look.

4. Fly. Sooner or later, somebody will call you. Or plan an event yourself in the card.
   Tip: type your SimBrief user name in Settings > Events, so that the stories know your flight
   (passengers or cargo, alternate airport).

REAL VEHICLES AND PEOPLE (optional)
Fire trucks, ambulances, police, engineers and stairs that drive on the airport's taxiways, spray
water and take passengers off by the rear stairs. They are made on your PC from two add-ons that
you need to have yourself, both of them:
  - GSX by FSDreamTeam
  - the H145 Action Pack (Build 500) by Hype Performance Group
The set of vehicles can differ with the build of the Action Pack and with the simulator (2020 or 2024).

Installing the H145 Action Pack and making the vehicles:
  1. Get the Action Pack from this post on Hype Performance Group's Discord server
     (you need to be a member of the server to open it):
     {H145}
  2. Extract it. Put the folder "hpg-airbus-h145-ap" into your Community folder, or keep it anywhere else.
  3. Close the simulator and start the companion.
  4. Open Settings > Vehicles and sound. "H145 Action Pack" and "GSX" should both say "found".
     If the Action Pack is somewhere else, type its folder and press "Look there".
  5. Press "Make the vehicles" and wait until it is done. About 500 MB goes into the Community folder
     of each simulator, as "msfs-emergency-vehicles".
  6. Check that "Use the vehicles and people" is on. It only appears once the vehicles are made.
  7. Start the simulator, then press "Dispatch now" in the panel.
If you keep your add-ons in another folder and link them one by one into Community, link
"msfs-emergency-vehicles" too.
What is made from those add-ons is for your own PC only: please do not share it.

Nothing breaks in the simulator: events are stories, and you decide what to do.
On VATSIM or IVAO, a controller may ask you to drop an emergency, and you must then do so.

UPDATING: quit the companion, delete the old "msfs-emergency" folder, extract the new one.
Your history and settings are kept in %APPDATA%\\MSFSEmergency. The vehicles stay; the settings
page tells you if they have to be made again.
REMOVING: first turn off "Start with MSFS" in Settings > Program if you turned it on, and press
"Remove them" for the vehicles, then quit the companion and delete the folder.

Not affiliated with Microsoft, Asobo, FSDreamTeam, Hype Performance Group, SimBrief, VATSIM or IVAO.
For flight simulation only. MIT License. Sounds: see companion/sounds/CREDITS.txt (CC0).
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
    files = sorted(p for p in to.rglob("*") if p.is_file())
    (to / "layout.json").write_text(json.dumps({"content": [{"path": p.relative_to(to).as_posix(), "size": p.stat().st_size,
                                                             "date": int(p.stat().st_mtime * 10_000_000) + 116444736000000000} for p in files]}, indent=1))
    total = sum(p.stat().st_size for p in files) + (to / "layout.json").stat().st_size
    (to / "manifest.json").write_text(json.dumps({
        "dependencies": [{"name": "fs-base-propdefs", "package_version": "0.1.2"}, {"name": "fs-base-ui", "package_version": "0.1.10"}],
        "content_type": "", "title": "MSFS Emergency", "manufacturer": "", "creator": "Cityz-N", "package_version": VERSION,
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
        out = DIST / f"MSFS-Emergency-{part}v{VERSION}.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in sorted(stage.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(stage.parent).as_posix())
        print(f"{out}  ({out.stat().st_size / 1_048_576:.1f} MB)")
    shutil.rmtree(DIST / "release")


if __name__ == "__main__":
    main()
