# MSFS Emergency

![MSFS Emergency](docs/images/01-Hero.jpg)

**Your flight was going so well.**

A free mod for MSFS 2020 and 2024 that adds emergencies and unexpected events to your flights. Your crew, dispatch and ATC report a situation, you decide, and your answers have consequences.

## Features

- 1187 stories: medical, technical, security, weather, cabin, cargo and more
- Events match your phase of flight, and passenger or cargo operation
- Random events at the rate you choose, or planned by you for one or more parts of the flight. Any event can be cancelled
- Choose how serious they may be: minor, urgent, emergency, or any mix
- Diversion suggestions with bearing, distance and suitable runways
- Optional voices for your crew, the services and you as the captain
- Fire trucks, ambulances, police, a hazmat truck and their crews on the airport. No other add-on needed
- Flames, smoke and fuel leaks on your aircraft, and evacuation slides
- Something wrong with the aircraft? Engineers and airport ops walk round it, look underneath and come up to the cockpit
- Other aircraft around you: pick one on the map by its callsign, and send vehicles and crews to it
- Runway inspections: airport ops drive along the runway and pick up what lies there
- Stuck after an evacuation? Request a tug and steer it with four arrows
- Water salutes: two jets meet over your way, mist drifts down and the taxiway gets wet
- Crews, passengers and rescuers talk to each other, and you hear each of them from where they stand
- Floating slides, rescue boats and helicopters if you come down on the water or away from an airport
- Optional SimBrief import
- In-sim toolbar panel with themes and event history. It also opens in your browser, for a second screen

The mod doesn't cause failures in the aircraft: how you fly the situation is up to you.

![A short tour](docs/images/MSFS-Emergency-Walkthrough.webp)

## Pictures

![An evacuation in the simulator](docs/images/MSFS-Emergency-In-Sim-Evacuation.jpg)

| | |
|---|---|
| ![In the simulator](docs/images/MSFS-Emergency-In-Sim.jpg) | ![Evacuation at night](docs/images/18-Night-Evacuation.jpg) |
| ![Hear your crew](docs/images/02-Offline-Voices.jpg) | ![Plan an event](docs/images/03-Event-Planning.jpg) |
| ![Smoke in the cabin](docs/images/05-Cabin-Smoke.jpg) | ![Cargo flight](docs/images/04-Cargo-Flight.jpg) |
| ![Vehicles and crews](docs/images/06-Vehicle-Setup.jpg) | ![Waiting at the runway or the gate](docs/images/07-Runway-and-Gate.jpg) |
| ![Planning the arrival](docs/images/08-Arrival-Planning.jpg) | ![Hot brakes](docs/images/10-Hot-Brakes.jpg) |
| ![Taking passengers off](docs/images/11-PAX.jpg) | ![Medical call](docs/images/12-Medical-Call.jpg) |
| ![Police response](docs/images/14-Police-Response.jpg) | ![Requesting a tug](docs/images/13-Request-Tug.jpg) |
| ![On the water](docs/images/19-Ditching.jpg) | ![Map and settings](docs/images/15-Map-and-Settings.jpg) |

![All tabs of the panel](docs/images/20-All-Tabs.jpg)

Some pictures are illustrations of a scenario; the panels are the real ones.

## Vehicles and crews

Fire trucks, ambulances, police, a hazmat truck, engineers and buses drive on the airport's taxiways, meet you on arrival, put out fires with water and foam, give water salutes and take passengers off by stairs or evacuation slides. If you ditch, rescue boats and helicopters come. If you land away from an airport, the vehicles come to you, with up to four helicopters.

They are part of the download: no other add-on is needed. Only the airport operations car is the simulator's own.

**Extras, if you want them.** One button makes them on your PC, from what you already have:
- **From MSFS:** passenger stairs that reach your door, and an airport fire truck with a turning cannon
- **From GSX by FSDreamTeam:** passengers in handcuffs

If you have GSX, its passengers are used where people walk to or from the aircraft. Without GSX, the mod uses its own.

No files from MSFS or GSX are included. Please don't share the extras made on your PC.

## Optional: voices

Hear your crew and the services speak, each with their own voice. Press **Download voices** in **Settings > Vehicles and sound** (102 MB). The voices are computer generated on your PC, and work offline once downloaded.

## Install

1. Download the zip from the [Releases](../../releases) page and extract it into your Community folder. Use the `21-9-wide` or `32-9-wide` zip for an ultrawide screen.
2. Run `msfs-emergency\MSFS Emergency companion\MSFS Emergency.exe`.
3. Start MSFS and click MSFS Emergency in the toolbar. A small round icon appears on the left of the screen: click it to open the panel, or drag it anywhere. It fades while nothing is going on, and lights up under the mouse.

Panel not opening in the simulator, or a second screen to use? Right-click the icon next to the clock and choose **Open the panel in the browser**: the same panel, as a page on your PC. If it doesn't open in the simulator, click its icon there, then press **Check my setup** and **Copy report** in **Settings > Setup**, and send me the report: it says how far the panel got.

Windows may show a warning because the app isn't signed. No account needed. For simulation use only.

---

## More details

<details>
<summary><b>The events</b></summary>

- **Medical and cabin:** illness, injuries, unruly passengers, cabin problems
- **Technical:** fire and smoke, technical reports, aircraft systems
- **Outside:** hazards, weather, closed runways, problems at the destination
- **Operations:** security, crew, company, events on the ground, and other aircraft in trouble that make you wait, hold or divert
- **Cargo:** 51 stories for freighters, such as dangerous goods, live animals and cargo doors

Events match where you are: at the gate, taxiing, at the holding point, climbing, cruising, descending or parked. Snow, fog and closed-runway stories only come when the weather fits.

</details>

<details>
<summary><b>How an event works</b></summary>

1. Your crew, dispatch or ATC reports a situation.
2. You choose an answer. There is some luck involved: things can get better, worse or stay the same.
3. You can ask for news at any time, and others may call in.
4. For serious events, you get your planned alternate and other airports with a long enough runway.
5. In a medical event, you can call the company's doctor (MedLink), who advises you to continue, to wait or to divert.
6. Some events have consequences later, such as police, engineers or questions at the gate.
7. The finished event and its conversation are kept in the history.

You can cancel an event at any time, or report it as unrealistic and say what is wrong with it.

</details>

<details>
<summary><b>Logical timing</b></summary>

- One event at a time. Planned events wait until the current one is over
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
- Switch off levels of severity, flight phases or kinds of events
- Passenger or cargo flights, detected or chosen by you
- Weather-based stories using real weather reports, which can be switched off
- SimBrief: enter your user name so the stories know your route, alternate, passengers and cargo

</details>

<details>
<summary><b>Vehicles and crews</b></summary>

- **Vehicles:** fire trucks, ambulances, police cars, a command car, a hazmat truck, airport operations, engineers' trucks, buses and passenger stairs. Up to 32 at once, in any mix
- **When:** send them now, or have them wait at your arrival runway or gate
- **Other aircraft:** the Map tab shows the aircraft within 5 nm with their callsigns. Pick up to three, then send vehicles, take passengers off, start a fire or evacuate them, as for your own. For one that moves you only get what can wait at a fixed place or follow it; if it leaves, its vehicles disappear. Doors open if its model has any, otherwise their place is worked out from its size. Yours and theirs share the same 32 vehicles, and the crews and passengers too: what one no longer needs goes to the others. Only you see it
- **Fire:** flames and smoke on an engine, a wing, the brakes, the APU or the ground. Events start them, or you do; fire trucks put them out, and firefighters on foot help with hoses and extinguishers. With more fires than trucks, up to four from each truck take care of the others. An engine, a wing or the APU takes longer than hot brakes. If a fire is not where it should be on your aircraft, move it in the panel; it is remembered
- **Fuel leaks:** fuel runs out of a wing and spreads on the ground. Fire trucks cover it with foam, and the hazmat crew in protective suits closes the leak
- **Smoke on board:** it comes out of the doors when they open. Firefighters with breathing masks and extinguishers go in, by the door you choose. You can ask for passengers, for up to three items, or for both. Often they come back with what caused it, such as a smoking laptop, a power bank, a suitcase or a phone in a bucket of water, put it down beside the aircraft and cool it. In the cabin there is a little smoke in the aisle
- **Technical faults:** a hydraulic leak, stuck flaps, dead lights, a pressurisation fault, a jammed brake and more. Engineers and airport ops kneel beside the wheels, go under the belly, look at the flaps, lights, doors, engines and fan blades, and if you like come up to the cockpit. Then they tell you what they found. You can also send for them yourself, in the Dispatch tab. Up to five engineers and five from airport ops come, depending on the size of the aircraft. Choose engineers, airport ops or both, and what they look at, wings and their edges included
- **Runway inspections:** before you line up, airport ops can close the runway until a given time. They drive along it, get out and pick up a suitcase, a strip of rubber, a metal part or a broken lamp. If you line up, they make way. In flight you are only told until when the runway at your destination is being inspected
- **Tug:** the simulator's own pushback tug takes the nose wheel and moves the aircraft where you steer it, forward or backward, with four arrows in the panel, or in the pop-up when you right-click the icon. It turns the nose wheel by 1° at a time up to 15°, then by 5°. Small aircraft get the small pusher that one person handles. It needs an airport
- **Evacuation:** slides at the safe doors, with passengers who slide down and take a safe way to a meeting point. Crew members at the doors send them down, and at the bottom crew and passengers help the others up. The cabin crew and pilots leave last. At an airport, more vehicles come by themselves, and buses fetch everybody once the danger is over. If an engine cannot be shut down, they leave by the doors away from the engines. A door whose slide would not reach the ground stays closed, and small aircraft have no slides. Also works after a landing on the belly or with one gear missing
- **On the water:** slides open at the doors above the water. Once everybody is out, they come off and float as rafts, with passengers in life vests on them, on the wings and in the water. Up to three rescue boats wait nearby, take everybody aboard and stay until nobody is left, while one or two helicopters circle with their searchlights on you
- **Away from an airport:** six fire engines, six ambulances, police, a command car and a hazmat truck come across the fields. Airport vehicles stay at their airport. One or two helicopters circle with a searchlight, and one or two others lower a paramedic with a stretcher and winch injured people up
- **Water:** cool the brakes or engines, or give a water salute. Its two jets run into each other over your way and break up into mist, and the ground stays wet for some minutes
- **Your way stays free:** nothing stands in front of the aircraft unless the parking brake is set and the engines are off
- **Passengers:** taken off by the door you choose, or by the usual one: the rear stairs, or for police the front doors or the jetway. In handcuffs if they were violent. At least two paramedics go in, with a doctor if it is serious. Whoever has fainted, or worse, is carried on a stretcher. Several crews can work at once, each at its own door. In the cabin they wait in the aisle near that door, and the same people sit in the vehicle that takes them away
- **Crews:** firefighters, police, paramedics, doctors, engineers and hazmat specialists, in different outfits. They open the doors, get out, walk around, use the stairs and enter the cabin. At night they carry torches and wear helmet lamps; engineers use their torches by day too
- **People talk:** crews give orders and ask how people feel, passengers and rescuers answer, and a crowd murmurs. In MSFS 2024 you hear everybody from where your camera is, in MSFS 2020 from the aircraft. Computer voices in English, included in the download, with their own volume slider
- **Television:** one or two vans, each with a presenter and a camera operator, arrive a minute or two after you order an evacuation. At an airport they film from far away; elsewhere they come closer and interview passengers. Can be switched off
- **Leaving:** they leave after the event. You can also send each vehicle, boat or helicopter home on its own
- **Instant mode:** vehicles appear and disappear at once instead of driving

</details>

<details>
<summary><b>Making the extras</b></summary>

Everything works without them. They bring stairs that reach your door, an airport fire truck with a turning cannon and, if you have GSX, passengers in handcuffs.

1. Close MSFS and start `MSFS Emergency.exe`.
2. Open **Settings > Setup** and press **Make the extras**.
3. Start MSFS.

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

- Light, dark, black or custom colours, with sliders for the transparency of the panel, its boxes and the icon
- Glass look, panel size and sound volume
- An icon you can drag anywhere: click it to open the panel, right-click it for a quick look
- A lock that keeps the panel on the same side of the icon
- Slides or stairs not quite at your doors? Move them in the panel's settings; it is remembered for each aircraft
- Start and close together with MSFS
- Standard, 21:9 and 32:9 versions

</details>

<details>
<summary><b>Updating and removing</b></summary>

**Update:** close MSFS, quit MSFS Emergency from its icon next to the clock, delete the `msfs-emergency` folder and extract the new version. Your settings, history, extras and voices are kept. If the extras have to be made again, the panel and the settings ask you to press **Make them again**.

When MSFS Emergency starts, its Windows notification tells you if there is a newer version: click it to open the download page. It only reads the list of versions on GitHub, and you can switch it off in **Settings > Setup**.

**Remove:** close MSFS, turn off **Start with the simulator** if you use it, and press **Remove them** for the extras and **Remove voices** for the voices. Then quit the program and delete the folder.

</details>

<details>
<summary><b>Privacy and online flying</b></summary>

- The program runs on your own PC. It only goes online for weather reports, your latest SimBrief plan if you enter your user name, the check for a new version when it starts (can be switched off), and the voice download if you ask for it.
- On VATSIM or IVAO, a controller may ask you to drop an emergency, and you must then do so. You can turn random events off.

</details>

<details>
<summary><b>Credits</b></summary>

- Voices, also of the people outside: Kokoro-82M by hexgrad (Apache License 2.0), with ONNX Runtime and NumPy
- Police car, command car, ambulance, fire engine, hazmat truck, service truck and television van: based on [Generic civil service vehicles pack](https://sketchfab.com/3d-models/generic-civil-service-vehicles-pack-8ff2a13f30914932a70c7950cfa58465) by [Comrade1280](https://sketchfab.com/comrade1280), licensed under [CC BY 4.0](http://creativecommons.org/licenses/by/4.0/). Changed: size, doors that open, interiors, crews, lights, water cannon, colours and lettering
- Crews, reporters and passengers: made from the [Microsoft Rocketbox](https://github.com/microsoft/Microsoft-Rocketbox) avatars, Copyright (c) 2020 Microsoft (MIT License)
- Not affiliated with Microsoft, Asobo, FSDreamTeam, SimBrief, VATSIM or IVAO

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
python companion/run.py                              with the simulator
python tools/build_exe.py            dist/MSFS Emergency/MSFS Emergency.exe   (pip install pyinstaller==6.11.1)
python tools/make_release_zip.py     the three downloads, in dist/
```

`SimConnect.dll` is not in this repository. It comes with the free MSFS SDK; `tools/build_exe.py` finds it there, and also takes the one of the MSFS 2024 SDK along if you have it: only that one can tell where the camera is. `panel/compiled` has the compiled toolbar definitions, one per screen shape. The vehicles, people, boats, helicopters, water, fire and slides in `panel/SimObjects` are written by the author's own generator; seven of the vehicles are based on the vehicle pack by Comrade1280, the people on the Microsoft Rocketbox avatars (see Credits).

Tests: `test_app.py`, `test_voices.py`, `test_events.py`, `test_simbrief.py`, `test_look.py`, `test_panelwatch.py` and `test_simstart.py` in `tests/`.

### Voices

`tools/voices` holds the voice program, the tool that works out the pronunciations (run `make_speech.py` again after changing stories; `pronounce.py` says what it needs), and the build of the voice download.

`companion/data/chatter.txt` is what the people outside say to each other. After a change, `tools/build_chatter.py` speaks it again with the voice program and packs it.

## License

[MIT](LICENSE). The font is [Selawik](https://github.com/microsoft/Selawik) by Microsoft, SIL Open Font License (its licence is next to the font). Siren, engine, water and radio recordings by Joseph Sardin, [BigSoundBank](https://bigsoundbank.com), CC0 (see `companion/sounds/CREDITS.txt`). The crews are made from the [Microsoft Rocketbox](https://github.com/microsoft/Microsoft-Rocketbox) avatars, Copyright (c) 2020 Microsoft, MIT License (see `panel/LICENSE-Microsoft-Rocketbox.txt`). Seven vehicles are based on [Generic civil service vehicles pack](https://sketchfab.com/3d-models/generic-civil-service-vehicles-pack-8ff2a13f30914932a70c7950cfa58465) by [Comrade1280](https://sketchfab.com/comrade1280) and stay under [CC BY 4.0](http://creativecommons.org/licenses/by/4.0/), not MIT (see `panel/LICENSE-Vehicles-CC-BY-4.0.txt`).

Not affiliated with Microsoft, Asobo, FSDreamTeam, SimBrief, VATSIM or IVAO. For flight simulation only.
