# MSFS Emergency

![MSFS Emergency](docs/images/01-Hero.jpg)

**Your flight was going so well.**

A free mod for MSFS 2020 and 2024 that adds emergencies and unexpected events to your flights. Your crew, dispatch and ATC report a situation, you decide, and your answers have consequences.

## Features

- 1138 stories: medical, technical, security, weather, cabin, cargo and more
- Events match your phase of flight, and passenger or cargo operation
- Random events at the rate you choose, or planned by you. Any event can be cancelled
- Diversion suggestions with bearing, distance and suitable runways
- Optional voices for your crew, the services and you as the captain
- Optional fire trucks, ambulances, police and crews on the airport
- Flames and smoke on your aircraft, evacuation slides, and rafts if you land on the water
- Optional SimBrief import
- In-sim toolbar panel with themes and event history

The mod doesn't cause failures in the aircraft: how you fly the situation is up to you.

![A short demo](docs/images/MSFS-Emergency-v2.webp)

## Pictures

![In the simulator](docs/images/MSFS-Emergency-In-Sim.jpg)

| | |
|---|---|
| ![Hear your crew](docs/images/02-Offline-Voices.jpg) | ![Plan an event](docs/images/03-Event-Planning.jpg) |
| ![Cargo flight](docs/images/04-Cargo-Flight.jpg) | ![Planning the arrival](docs/images/08-Arrival-Planning.jpg) |
| ![Dispatch and water](docs/images/09-Dispatch-and-Water.jpg) | ![Hot brakes](docs/images/10-Hot-Brakes.jpg) |
| ![Medical call](docs/images/12-Medical-Call.jpg) | ![Police response](docs/images/14-Police-Response.jpg) |

Some pictures are illustrations of a scenario; the panels are the real ones.

## Optional: vehicles and crews

Fire trucks, ambulances, police and airport vehicles drive on the airport's taxiways, meet you on arrival, put out fires, give water salutes and take passengers off by stairs or evacuation slides.

They come from three places:
- **MSFS itself:** airport fire truck, passenger stairs and airport operations vehicle
- **H145 Action Pack (Build 500) by Hype Performance Group:** city fire engine, ambulances, police cars, other service vehicles and crews
- **GSX by FSDreamTeam:** walking passengers

GSX and the H145 Action Pack are both required, even for the vehicles from MSFS. The set of vehicles and their look can differ with your Action Pack build and simulator (2020 or 2024). The steps to install the Action Pack and make the vehicles are in the `README.txt` inside the download.

No files from MSFS or these add-ons are included. Please don't share the vehicles made on your PC.

## Optional: voices

Hear your crew and the services speak, each with their own voice. Press **Download voices** in **Settings > Vehicles and sound** (102 MB). The voices are computer generated on your PC, and work offline once downloaded.

## Install

1. Download the zip from the [Releases](../../releases) page and extract it into your Community folder. Use the `21-9-wide` or `32-9-wide` zip for an ultrawide screen.
2. Run `msfs-emergency\MSFS Emergency companion\MSFS Emergency.exe`.
3. Start MSFS and open MSFS Emergency from the toolbar.

Windows may show a warning because the app isn't signed. No account needed. For simulation use only.

---

## More details

<details>
<summary><b>The events</b></summary>

- **Medical and cabin:** illness, injuries, unruly passengers, cabin problems
- **Technical:** fire and smoke, technical reports, aircraft systems
- **Outside:** hazards, weather, closed runways, problems at the destination
- **Operations:** security, crew, company, events on the ground
- **Cargo:** 51 stories for freighters, such as dangerous goods, live animals and cargo doors

Events match where you are: at the gate, taxiing, at the holding point, climbing, cruising, descending or parked. Snow, fog and closed-runway stories only come when the weather fits.

</details>

<details>
<summary><b>How an event works</b></summary>

1. Your crew, dispatch or ATC reports a situation.
2. You choose an answer. There is some luck involved: things can get better, worse or stay the same.
3. You can ask for news at any time, and others may call in.
4. For serious events, you get your planned alternate and other airports with a long enough runway.
5. Some events have consequences later, such as police, engineers or questions at the gate.
6. The finished event and its conversation are kept in the history.

You can cancel an event at any time, or report it as unrealistic and say what is wrong with it.

</details>

<details>
<summary><b>Logical timing</b></summary>

- One event at a time. A planned event waits until the current one is over
- After an urgent event: no new random event for at least 25 minutes
- After an emergency that ended well: none for at least an hour
- If you divert, it goes badly, or an emergency involves fire, the aircraft, a hazard or security: none until your next flight
- One random emergency per flight by default
- Related follow-ups can still come, such as engineers or police
- The panel tells you when and why it is quiet. Cancelling an event lifts its quiet time

</details>

<details>
<summary><b>Event options</b></summary>

- Chance of a random event: 1% to 100% per hour, or off
- Random emergencies per flight: none, one, two or no limit
- Plan an event yourself
- Switch off flight phases or kinds of events
- Passenger or cargo flights, detected or chosen by you
- Weather-based stories using real weather reports, which can be switched off
- SimBrief: enter your user name so the stories know your route, alternate, passengers and cargo

</details>

<details>
<summary><b>Vehicles and crews</b></summary>

- **Vehicles:** fire trucks, ambulances, police cars, a command car, airport operations, engineers' vans, buses and passenger stairs. Up to 32 at once, in any mix
- **When:** send them now, or have them wait at your arrival runway or gate
- **Fire:** flames and smoke on an engine, a wing, the brakes, the APU or the ground. Events start them, or you do; fire trucks put them out
- **Evacuation:** slides at the safe doors, with passengers who slide down and take a safe way to a meeting point. A bus picks them up if you call one
- **On the water:** rafts at the doors, and passengers with life vests in the rafts, on the wings and in the water
- **Water:** cool the brakes or engines, or give a water salute
- **Your way stays free:** nothing stands in front of the aircraft unless the parking brake is set and the engines are off
- **Passengers:** taken off by the rear stairs, or by police at the front doors or through the jetway, in handcuffs if they were violent
- **Crews:** walk around, use the stairs and enter the cabin
- **Leaving:** they leave after the event. You can also dismiss them one by one
- **Instant mode:** vehicles appear and disappear at once instead of driving

</details>

<details>
<summary><b>Making the vehicles</b></summary>

1. Install GSX and the H145 Action Pack. The steps are in `README.txt`.
2. Close MSFS and start `MSFS Emergency.exe`.
3. Open **Settings > Setup** and check that both add-ons are found.
4. Press **Make the vehicles** and wait. This uses about 500 MB per simulator.
5. Check that **Use the vehicles and people** is on.
6. Start MSFS and press **Dispatch now** in the panel.

Something missing? Press **Check my setup** on the same page: it shows what to fix. **Copy report** helps when asking for support, and leaves out your Windows, computer and SimBrief names.

</details>

<details>
<summary><b>Voices</b></summary>

- **Who speaks:** first officer, purser, cabin crew, fire chief, paramedics, police, engineers and more
- **How they sound:** by intercom, headset, phone or satellite call. The more serious the event, the faster and more pressing they speak; in an emergency, short and to the point, like a real crew report
- **Volume:** its own slider, separate from the other sounds
- **When:** only after you open the panel or the pop-up, never by themselves
- **Say again:** repeats the last message
- **Captain:** speaks the answers you choose. Male, female or off
- **Dispatch:** text in the air, like ACARS, with a satellite call in an emergency. Can be changed
- **ATC:** off by default, so it can't be mistaken for a real controller on VATSIM or IVAO
- **Space:** 102 MB to download, about 190 MB on disk, and up to about 500 MB of memory while in use

English only. The voices can be removed again with one button.

</details>

<details>
<summary><b>Customization</b></summary>

- Dark, black, light or custom colours
- Glass look, panel size and sound volume
- An icon you can drag anywhere: click it to open the panel, right-click it for a quick look
- Can follow the colours of Clearway, if you use it
- Start and close together with MSFS
- Standard, 21:9 and 32:9 versions

</details>

<details>
<summary><b>Updating and removing</b></summary>

**Update:** close MSFS, quit MSFS Emergency from its icon next to the clock, delete the `msfs-emergency` folder and extract the new version. Your settings, history, vehicles and voices are kept. If an update changes the vehicles, the panel and the settings ask you to press **Make them again**.

**Remove:** close MSFS, turn off **Start with the simulator** if you use it, and press **Remove them** for the vehicles and **Remove voices** for the voices. Then quit the program and delete the folder.

</details>

<details>
<summary><b>Privacy and online flying</b></summary>

- The program runs on your own PC. It only goes online for weather reports, your latest SimBrief plan if you enter your user name, and the voice download if you ask for it.
- On VATSIM or IVAO, a controller may ask you to drop an emergency, and you must then do so. You can turn random events off.

</details>

<details>
<summary><b>Credits</b></summary>

- Voices: Kokoro-82M by hexgrad (Apache License 2.0), with ONNX Runtime and NumPy
- Not affiliated with Microsoft, Asobo, FSDreamTeam, Hype Performance Group, SimBrief, VATSIM or IVAO

</details>

---

## For developers

### Writing stories

- `companion/data/scenarios.txt`: one story per line.
- `companion/data/dialogues.txt`: the conversations.

Both explain their format at the top. Run `python tests/test_events.py` after a change: it plays every story many times.

### Building

Windows, Python 3.12 or newer. The companion itself needs nothing but Python.

```
python companion/run.py --sim --airport TEST         try the panel in a browser, without the simulator: http://127.0.0.1:8802
python companion/run.py --sim --airport TEST --full  the same, with vehicles and people
python companion/run.py                              with the simulator
python tools/build_exe.py            dist/MSFS Emergency/MSFS Emergency.exe   (pip install pyinstaller==6.11.1)
python tools/make_release_zip.py     the three downloads, in dist/
```

`SimConnect.dll` is not in this repository. It comes with the free MSFS SDK; `tools/build_exe.py` finds it there. `panel/compiled` has the compiled toolbar definitions, one per screen shape. `companion/data/water` holds the water, fire and slides, made by the author's own generator.

Tests: `test_app.py`, `test_voices.py`, `test_events.py`, `test_simbrief.py`, `test_look.py` and `test_simstart.py` in `tests/`.

### Voices

`tools/voices` holds the voice program, the tool that works out the pronunciations (run `make_speech.py` again after changing stories), and the build of the voice download.

## License

[MIT](LICENSE). The font is [Selawik](https://github.com/microsoft/Selawik) by Microsoft, SIL Open Font License (its licence is next to the font). Siren, engine, water and radio recordings by Joseph Sardin, [BigSoundBank](https://bigsoundbank.com), CC0 (see `companion/sounds/CREDITS.txt`).

Not affiliated with Microsoft, Asobo, FSDreamTeam, Hype Performance Group, SimBrief, VATSIM or IVAO. For flight simulation only.
