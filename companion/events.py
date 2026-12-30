"""Made-up emergencies. Nothing here changes the simulator: an event is a story, a decision for the pilot, and help on arrival.

When something happens is decided by a hazard that grows with the running time since the last event, so events never bunch
up and never feel scheduled. The threshold, the running time and the history are saved: restarting does not re-roll the dice.

A story is alive: it has a condition that gets better, worse or stays the same, by itself and when asked for news. That condition
weighs on every later turn. While it waits, others may call (asides), and some things come back later in the flight or at the gate."""
from __future__ import annotations

import json
import logging
import math
import random
import re
import sqlite3
import time
from pathlib import Path

import beached
import crossing
import fall
import firs
import darkness
import detour
import floating
import geo
import items
import places as spots
import runway
import strangers
import groups
import laser
import launch
import missiles
import survey
import roadworks
import tarmac

DATA = Path(__file__).resolve().parent / "data" / "scenarios.txt"
TALK = DATA.with_name("dialogues.txt")
KEEP = 1000             # finished events kept in the history
#        name, sender, vehicles to meet the aircraft, who escorts, one line of advice in the air
CATS = {
    "med": ("Medical", "Cabin crew", {"ambulance": 1}, "medic", "Compare the nearest suitable airport with the time left to your destination."),
    "inj": ("Injury", "Cabin crew", {"ambulance": 1}, "medic", "Ask how bad it is and how many are hurt."),
    "unr": ("Unruly passenger", "Cabin crew", {"police": 2}, "police", "Keep the flight deck door locked."),
    "sec": ("Security", "Company security", {"police": 2, "command": 1}, "police", "Keep it between you and the purser."),
    "fir": ("Fire and smoke", "Cabin crew", {"crash": 2, "engine": 1, "ambulance": 1}, "fire", "Smoke or fumes up front: oxygen masks first."),
    "tec": ("Technical report", "Cabin crew", {"crash": 1, "command": 1}, "", "Nothing is broken in the simulator: decide as if it were."),
    "avi": ("Aircraft systems", "First officer", {"crash": 2, "engine": 1, "ambulance": 1}, "", "Fly first, then the checklist, then the radio."),
    "haz": ("Hazard", "Operations", {"crash": 1, "ops": 1}, "", "Seat belts on, then tell ATC what you need."),
    "crw": ("Crew", "Cabin crew", {"ambulance": 1}, "medic", "Make sure somebody is flying the aircraft."),
    "pax": ("Cabin", "Cabin crew", {"ops": 1}, "", "Let the purser lead."),
    "dst": ("Destination", "Dispatch", {}, "", "Check your fuel: how long can you hold?"),
    "dis": ("Company", "Dispatch", {"ops": 1}, "", "Answer when you have time."),
    "gnd": ("On the ground", "Ground control", {"ops": 1, "crash": 1}, "", "Look outside before anything moves."),
    "crg": ("Cargo", "First officer", {"ops": 1}, "", "Ask exactly what is loaded, and where."),
    "fol": ("Follow-up", "Dispatch", {}, "", "It can wait until you have time."),
}
# Passenger and cargo flights. A story marked P in its places is for passenger flights only, F for cargo flights only. Unmarked stories
# go on cargo flights only if nothing in them needs passengers, and their conversation is one of these (answers in them can be marked too).
CARGO_TREES = {"dented", "pirep", "ride", "smooth", "icing", "pirepgo", "sheargo", "shear", "seen", "burnt", "smell", "bird", "cut", "struck", "late", "chat", "inspect", "engine", "apufire", "gear", "flaps", "radio", "systems", "spill", "fo_minor", "newroute", "deice", "company", "reroute", "cg_ill", "cg_smoke", "cg_load", "cg_dgr",
               "cg_live", "cg_cool", "cg_door", "cg_paper", "mayday", "clearaway", "relay", "giveway", "inway", "notice", "notam", "roadworks", "narrow", "rwyworks", "tarmac", "tugfail", "tugfire", "stoppush", "contact", "intercept", "goround", "blocked", "excursion", "silent", "volcano", "jamming", "lostnav", "rvsm", "autoland", "ilsoff", "datalink"}
CARGO_TREES.update(["balloon_pass", "balloon_field", "ramp_contact", "impact", "drone_stop", "solo_tower", "strike_route", "drone_marks", 'beached', 'strike_slot', 'strike_one', 'strike_shut', 'dronehit', 'darkwait', 'darkfinal', 'crosswait', 'drones', 'balloon', 'case_near_miss_with_a_drone', 'missiles', 'missiletest', 'falling', 'launch', 'case_laser_from_the_ground', 'burnt', 'case_aircraft_inspection', 'case_apu_fire_bottle_did_not_help', 'case_cat_on_the_tractor', 'case_clearance_for_somebody_else', 'case_company_jet_needs_help', 'case_crew_over_their_hours', 'case_crew_rest_is_too_short', 'case_crossword_from_dispatch', 'case_inspector_requests_a_cockpit_observation_flight', 'case_lost_contact_with_another_flight', 'case_lost_umbrella', 'case_lottery_in_the_control_centre', 'case_multiple_engine_surges', 'case_new_company_song', 'case_runaway_baggage_cart', 'fuel_advisory', 'fuel_priority', 'fuel_stop', 'inway%facing', 'narrow%narrow&beside', 'roadworks%works&taxi', 'runway_recovery', 'sandwich_score', 'seen'])
PAX_ONLY = re.compile(r"(?i)\{(who|seat|row)\}|passenger|cabin|purser|boarding|galley|aisle|meal|toilet|lavator|overhead|\bbins?\b|trolley|jetway|baby|child|infant|business class|economy")
PAX_TALK = {"x_windows", "x_connect", "x_family", "x_details", "f_call", "f_patient", "f_police", "f_hours", "f_crewtalk", "f_bill", "f_thanks", "f_count"}
OTHERS = {"darkwait": "Tower", "darkfinal": "Tower", "mayday": "ATC", "clearaway": "ATC", "intercept": "ATC", "goround": "Tower", "blocked": "Tower", "silent": "First officer", "volcano": "Dispatch", "ilsoff": "ATC", "relay": "Another aircraft", "giveway": "Ground control", "inway": "Ground control", "roadworks": "Ground control", "narrow": "Ground control", "rwyworks": "Ground control", "tarmac": "Ground control", "stoppush": "Ramp control", "crosswait": "Tower", "beached": "Tower", "drones": "Ground control"}        # somebody else is in trouble: the conversation, and who tells us
SMALL = 13.5             # metres of wingspan: only aircraft like a C172 stray into a military area by mistake
# What is said about the fighter jets that accompany the aircraft, see escort.py: by them, or by the crew if the radio is dead
JETS = {
    "coming": ("ATC", ("As a precaution, there's an escort on its way to you. They'll stay behind your wings and see you home. Just fly as you always do.",
                       "You're getting company, captain. It's only a precaution. They'll stay behind you, and they won't get in your way.")),
    "there": ("First officer", ("There they are, behind our wings. The passengers have noticed as well, I can hear the cameras from here.",
                                "Our escort is here. Look back along the wing. That's a lot of noise for so little aircraft.")),
    "looked": ("Fighter pilot", ("I've had a look at your cockpit. Two pilots, two cups of coffee. Everything looks normal from here.",
                                 "I'm right beside you, and all I can see is a very friendly wave. Falling back behind your wing.")),
    "left": ("Fighter pilot", ("That's as far as we go, the runway's yours. Have a good landing.", "We leave you here. It was a pleasure to fly with you.")),
    "clear": ("Fighter pilot", ("We hear that everything's all right. We're going home, then. Have a good flight.", "All clear, they say. Time for our coffee. Fly safely.")),
}
MUTE = {
    "there": ("Look back along the wing, we've got company. They want to know why we don't answer.",),
    "looked": ("They looked right into the cockpit. I pointed at my headset and shook my head, and I got a thumbs up.",),
    "left": ("They've rocked their wings and turned away. The runway's ours.",),
    "clear": ("They've turned away. I think we've convinced them.",),
}
ROUGH = re.compile(r"(?i)aggressive|attack|punch|fight|hitting|spitting|threaten|headbutt|chok|restrain|\bbit\b|broken bottle|kicked|hit a ground|pepper spray|slipped past|wanted person|stolen jewels|smuggler")
FLIGHTS = ("auto", "pax", "cargo")
PATIENCE = {1: 600.0, 2: 420.0, 3: 210.0}       # seconds until the crew decides without you
NEWS = {1: (720, 1500), 2: (360, 840), 3: (180, 420)}        # seconds between news while a story waits
QUIET = ("Nothing new, we are as ready as we can be.", "No change. You would be the first to know.", "All as before here.", "Nothing to add for now.")
ODDS = {1: (0.45, 0.4, 0.15), 2: (0.3, 0.4, 0.3), 3: (0.22, 0.36, 0.42)}        # better, same, worse
HURRY = {3: ("Captain, we need a decision now!", "This cannot wait any longer, what do we do?", "Every minute counts here. Your decision, please."),
         2: ("We still need your decision, please.", "What would you like us to do, captain?", "Any decision yet? It is not getting easier."),
         1: ("No hurry, but do not forget us.", "Whenever you have a moment.")}
FIRS = {"all": ",".join(firs.NAMES)}          # for the voices: every name that can come, see firs.py
PATIENT = 2700.0        # while the pilot works on something outside the simulator, nobody presses; after this long they go on without it
ADVICE = {"g": "You are at the stand: nobody needs to hurry.", "p": "You are at the stand: nobody needs to hurry.", "o": "Stop in a safe place and set the parking brake.",
          "h": "Tell tower at once. Vacate, or hold position with the brake set.", "i": "Stop in a safe place and set the parking brake."}
SOON = {"g": (20, 240), "o": (15, 90), "h": (4, 16), "c": (20, 240), "r": (30, 600), "d": (20, 240), "i": (10, 60), "p": (15, 120)}        # seconds into that part of the flight until a planned event comes
EACH, PLANS = 5, 40            # planned events in one part of the flight, and all together
GAP = (45, 150)                 # seconds of peace between two that were planned for the same part of the flight
CALM = {1: 0.0, 2: 25 / 60, 3: 1.0}             # hours without a new event by chance after one of this severity
WHY = {"moment": "Wrong moment", "flight": "Wrong aircraft or flight", "much": "Too much", "answer": "Bad answer", "never": "Could never happen"}      # what is unrealistic about a story
PCT = {"rare": 5, "normal": 12, "often": 33, "busy": 100}                  # chance of an event per hour of running time, in %
LADDER = (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 33, 40, 50, 66, 80, 100)    # the slider's steps; the presets are on it
RATES = {"off": 0, **{k: 100 / v for k, v in PCT.items()}}                  # mean running hours between events
PHASES = {"g": "At the gate", "o": "Taxiing out", "h": "On the runway", "c": "Climb", "r": "Cruise", "d": "Descent", "i": "Taxiing in", "p": "Parked after the flight"}
AIR, GROUND = "crd", "gohip"
SPOTS = {"grass", "nextstand", "taxiway", "runway", "terminal", "behind"}
EARLY = 12.0            # so far out the other aircraft is already put onto the runway: whoever comes closer sees it there (user, 2026-12-27)
FINAL = (2.4, 8.0)       # nautical miles from the runway: only there somebody can be in the way on it. It is settled SETTLED miles out
SETTLED = 2.0            # there the tower insists on a go-around (user, 2026-12-29)
NOTICED = 4.0            # and nobody says a word about what is in the way any earlier than here (user, 2026-12-29)
HIGH = 28500             # feet: from there on the altimeters have to be better than usual (RVSM)
BACK = ("And now back to the other thing, captain. That one hasn't gone away.", "That's one problem less. The other one's still here, I'm afraid.", "So, where were we before all that grass?")        # an event goes on that had to wait
OFF = ("side", "end", "verge")               # where the pilot's own aircraft has left the pavement, see Engine.watch_ground
PLACED = {"volcano", "gps", "launch", "conflict", "final", "push", "touch", *OFF}   # stories that belong to a place: !volcano, !gps, !final, !side, !end, !verge; !conflict = in an area of missiles.py; !launch = a launch site is near, see launch.py; !push = while the aircraft is pushed back, !touch = it has really touched another one
RARE = {"launch": 0.5, "falling": 0.4, "missiles": 0.1, "missiletest": 0.1, "drones": 0.5, "dronehit": 0.5, "beached": 0.4, "balloon": 0.4, "contact": 0.25, "roadworks": 0.6, "narrow": 0.6, "rwyworks": 0.6, "notice": 0.7}                     # by chance hardly ever: such a flight is over (user, 2026-12-26)
BY = {"balloon_field": "Ground control", "balloon_pass": "First officer", "ramp_contact": "Ramp crew", "dented": "Ramp crew", "tugfail": "Ramp crew", "tugfire": "Ramp crew", "contact": "Ramp crew", "stoppush": "Ramp control"}           # who tells it; nobody is sent before the pilot has answered
# What is said about a passenger on the apron while the police is after them, see tarmac.py
WALK = {
    "allclear": ("ATC", ("All stations, all missiles were intercepted. Nothing has reached the ground. The airports and the airspace open again in a few minutes.", "That was the last one. All of them were intercepted, high up and far from you.")),
    "splashed": ("ATC", ("The missile has come down in the open sea. There were no ships in the area, and the airspace opens again shortly.", "It's down, in the open sea and far from everybody. Thank you for your patience.")),
    "liftoff": ("ATC", ("There it goes! Look at that. I've seen a dozen of them, and I still stop working for it.", "Lift-off! That's the loudest departure we have today.")),
    "near_on": ("Ground control", ("They're coming towards you! Shut down your engines, please, right now!", "They've seen your aircraft, and they're walking straight at it. Engines off, please, quickly!")),
    "near": ("Ground control", ("They're coming your way now. Please keep those engines off.", "They've turned towards you. Nobody starts anything, please.")),
    "off": ("Ground control", ("Engines off, I can see it. Thank you, now I can breathe again.", "Thank you, that was quick. One worry less.")),
    "flees": ("Police", ("They've slipped right between our cars! Hold on, we're going after them.", "That was close, but they're off again. For somebody with that much luggage, they're fast.")),
    "tackled": ("Police", ("Got them! They're on the ground, and nobody's hurt.", "We've got them. Everybody's out of breath, but nobody's hurt.")),
    "held": ("Police", ("We're with them now. They're calm, and a bit embarrassed.", "We've got them. They've asked us if we could carry the luggage.")),
}
SHOWS = strangers.TAXIWAY | strangers.RUNWAY | strangers.FINAL | strangers.PUSH | tarmac.KINDS | roadworks.KINDS | laser.KINDS | launch.KINDS | fall.KINDS | missiles.KINDS | crossing.KINDS | floating.KINDS | darkness.KINDS | beached.KINDS              # %facing ...: another aircraft is really there, see strangers.py
LATER = strangers.FINAL | roadworks.FINAL | floating.RUNWAY         # in the way of a landing: told late enough to be believed
SIGHTS = laser.KINDS | launch.KINDS | fall.KINDS | missiles.KINDS | beached.KINDS | floating.PASS | floating.FIELD | darkness.FINAL         # only to be looked at: they are in nobody's way, so no answer waits until they are gone
FINAL_CONFLICTS = {"haz-take-off-on-the-crossing-runway", "haz-landing-on-the-crossing-runway",
                   "haz-balloon-in-your-approach", "haz-drones-over-your-runway"}
CLEARED = {"crosswait": {"clear"}, "darkwait": {"clear"}, "goround": {"clear"}, "giveway": {"second"}, "blocked": {"again"}}         # there somebody says that the way is free: not before it is
LUCK = {("giveway", "wait"): "fine", ("blocked", "hold"): "open"}           # here it is decided whether it gets out of the way now
WEATHER = {"ice", "snow", "rain", "wind", "fog", "storm", "warm", "sea", "dark"}
KNOWN = {"taxi", "beside", "runway", "late", "upkeep"}       # planned works: first the notice (tree notice), long before, and then a story with the same mark. Never by chance without it (user, 2026-12-27)
SELFSTART = 3.0          # seconds after the word until help sets off by itself
TOLD = 4.0               # with "Surprise encounters" the tower says so this many miles out: there is still time to go around before SETTLED
# All stories were looked through for this (user, 2026-12-27). It takes something that is really there to be seen; whatever moves across the runway in front of a landing is told while it happens, what passes
# behind a pushback cannot be seen from the cockpit, and planned works are announced
HUSH = (strangers.TAXIWAY | strangers.RUNWAY | {"stopped", "lined", "nose", "tyre"} | tarmac.KINDS | {"works", "narrow"})             # with "Surprise encounters" nobody tells the pilot about these until he is close (user, 2026-12-27)
HUSHED = {"walker": 240.0, "runner": 240.0, "strolling": 240.0}             # seconds until somebody else tells it after all; the others: LONGEST
LONGEST = 900.0
STANDS = {"latework", "stopped", "lined", "nose", "tyre", "beside", "overrun", "beached"}         # scenes on the runway in front of a landing that do not move by themselves
SLIDES, STRAYS = {"skid", "beside", "overrun"}, {"cross", "lined", "facing"}         # scenes of strangers.py that go with slippery ground, and with a bad view; and the words of stories without a scene, see Events.slick
SLID = re.compile(r"(?i)(skidded|slid) (off|on the wet)|gone (off the (side|runway|taxiway)|past the end)|runway excursion|overran|last one slid")
STRAYED = re.compile(r"(?i)without permission|never cleared|crossed the runway|wrong (runway|turn)|runway incursion")
HAZMAT = re.compile(r"(?i)^(fuel (seems to be leaking|leaking|trail)|dangerous goods|chemical|mercury|corrosive|undeclared|dripping from the door|solvent|gas leak at|fumes make|smell of (fuel|paint))")      # the hazmat truck comes too
# Keep saved schedules and history valid when the displayed title changes.
ORIGINAL_TITLES = {'Ground worker knocked down by jet blast': 'Hearing protection ignored', 'Possible exposure to a contaminated meal': 'Both pilots ate the fish', 'Multiple engine surges': 'Both engines surge', 'Persistent hiccups': 'Hiccups for two hours', 'Possible preterm labour': 'Baby born too early', 'Passenger in swimwear in the aisle': 'Will not wear clothes that fit the cabin', 'Passengers exchanging notes': 'Two passengers who pretend', 'Customs inspection requested': 'Smuggler on board', 'Conflicting smoke detector indications in the hold': 'Smoke detector in the hold failed', 'Fall in the crew rest area': 'Crew member fell down the crew stairs', 'Dizziness after the crew meal': 'Dizzy after the crew meal', 'Inspector requests a cockpit observation flight': "Captain's licence check", 'Passengers asleep during cabin checks': 'Passengers refuse to wake up for landing', 'MAYDAY FUEL behind you': 'Fuel emergency behind you'}
ACTIVE_FIRE = frozenset(('fir-smoke-in-the-cabin', 'fir-fire-in-an-overhead-bin', 'fir-laptop-on-fire', 'fir-oven-fire', 'fir-toilet-fire', 'fir-smoke-from-the-cargo-hold', 'fir-flames-from-an-engine', 'fir-ground-power-unit-on-fire', 'fir-tailpipe-fire', 'fir-wheel-on-fire', 'fir-vape-battery-burning', 'fir-smoke-before-take-off', 'avi-engine-fire-warning', 'avi-smoke,-and-an-engine-that-keeps-running', 'fir-smoke-behind-a-wall-panel', 'fir-cargo-fire-warning', 'fir-power-bank-smoking', 'fir-fire-in-the-galley', 'fir-smoke-in-the-cockpit', 'fir-scooter-in-the-overhead-bin', 'fir-smoke-from-the-loading-belt', 'fir-seat-cushion-smouldering', 'fir-electric-blanket-on-fire', 'fir-fire-behind-the-galley-wall', 'fir-power-bank-on-fire', 'fir-smoke-from-under-the-floor', 'fir-burning-hair-dryer', 'fir-camera-battery-smoking', 'fir-wireless-earphones-smoking', 'fir-suitcase-smoking-at-the-gate', 'fir-hoverboard-hidden-in-a-bag', 'fir-tablet-burning-after-landing', 'fir-smartwatch-smoking', 'fir-flames-under-the-wing', 'fir-brake-caught-fire-at-the-stand', 'fir-smoke-on-the-main-deck', 'fir-lithium-batteries-smoking', 'fir-second-smoke-warning', 'fir-fire-warning-in-the-lower-hold', 'fir-smoke-from-the-door-seals', 'fir-smoke-from-a-pallet-on-the-loader', 'avi-apu-fire-at-the-stand', 'avi-apu-fire-during-boarding', 'avi-apu-fire-while-refuelling', 'avi-apu-fire-during-loading', 'avi-apu-fire-before-take-off', 'avi-apu-fire-after-landing', 'avi-apu-fire-after-shutdown', 'avi-apu-fire-bottle-did-not-help', 'avi-apu-fire-light-flickers', 'avi-apu-fire-warning-on-the-way-down', 'fir-oven-fire-at-the-gate', 'fir-smoke-from-a-seat-during-boarding', 'fir-smoke-in-the-cabin-after-landing', 'fir-forgotten-laptop-smoking', 'fir-fire-behind-a-side-panel', 'gnd-pushback-tug-on-fire', 'avi-smoke-from-a-wheel'))


# Fainted or worse: they are carried, whatever anybody says
CARRIED = re.compile(r"(?i)\b(fainted|faints|passed out|out cold|unconscious|collapsed?|unresponsive|seizure|(will not|won't|cannot|can't) wake|((do|does|did) not|don't|doesn't|didn't) (wake|answer me)"
                     r"|(does|did) not answer|not waking|(cannot|can't) (stand|walk)|(no feeling in|cannot feel|can't feel) (their|the|my) legs"
                     r"|(ankle|leg|hip|foot|knee)( is|'s) (probably )?broken|broken (ankle|leg|hip)|stopped breathing|hardly breathing|no pulse)\b")
CREW_ILL = re.compile(r"(?i)\b(ill|unwell|sick|passed out|faint\w*|fell|fallen|panic|burned|chest pain|pain in your|stomach pain|allergic|can't wake|does not wake)\b")
WALKS = re.compile(r"(?i)(walking|they can walk|yes, with help|she would rather walk)")
INDOORS = re.compile(r"(?i)\b(jetway|galley|cabin|aisle|seat|trolley|toilet|locker|flight deck)\b")       # hurt, but not lying beside the aircraft


# Who tells a story, where the category would give the wrong one: nobody at a desk sees the birds on the windscreen (user, 2026-12-26: "the whole conversation makes no sense")
TELLS = {
    "First officer": "Runaway hot air balloon; Hail damage; Severe icing; Wake of a heavy aircraft; Another aircraft too close; Storm line ahead; Mountain waves; Line of storms ahead; Towering clouds; Inside a thunderstorm; Strong jet stream; Freezing drizzle; "
                     "Ice crystals; Saint Elmo's fire; Glider without a transponder; Fireworks near the approach; Birds during take-off; Sand in the air; Smoke from a forest fire; Balloon with a camera; De-icing has expired; Fog has come down; "
                     "Storm in the departure direction; Frost on the wings; Snow is getting heavier; Swarm of locusts; Near miss with a drone; Laser from the ground; Burning smell in the flight deck; Smoke in the cockpit; Cargo fire warning; "
                     "Hold temperature rising; Conflicting smoke detector indications in the hold; Smoke over the taxiway; Flames under the wing; Hard landing",
    "ATC": "Severe turbulence ahead; Volcanic ash reported; Wind shear on final; Balloon at your level; Another aircraft with fumes; Flock of geese reported; Flock of storks; Heavy rain at the destination; Large hail in the clouds; "
           "Turbulence at your level; Storm over the approach; Low wind shear warning; Microburst reported; Parachutists below; Kites near the airport; Crane near the runway; Laser show under the approach; Missile test announced; "
           "Unknown aircraft close by; Drone near the approach; Tyre burst on take-off; Your own report from up here",
    "Cabin crew": "Clear air turbulence; Northern lights; Meteor shower; Chemical smell from a bag; Mercury thermometer broke; Suspicious bag; Note found in the toilet; Theft in business class; Strange ticking; Phone message from a passenger; "
                  "Strange name for a hotspot; Unknown powder in an envelope; Hidden phone in the toilet; Knife found in the galley; Stranger in a uniform; Passenger too nervous; Word written on the mirror; Joke about a bomb; "
                  "Package that nobody knows; Bag changed its place; Box behind the toilet panel; Suitcase with a blinking light; Passengers exchanging notes; Passenger under a false name; Changed their mind; Somebody slipped past security; "
                  "Toy with a timer; Passenger takes many photos; Locked briefcase; Runaway teenager",
    "Ramp crew": "Stowaway in the wheel well; Fuel spill under the wing; Ground power unit on fire; Brake caught fire at the stand; Smoke from the loading belt; Fire in a waste container; Smoke from a pallet on the loader; "
                 "Smoke from the door seals; Tug hit the aircraft; Catering truck dent; Fluid dripping from the gear; Fluid under the wing; Something hangs under the belly; Loose panel under the wing; Fuel cap is missing; Fuel drips from a panel; "
                 "Ground worker hurt; Ground worker knocked down by jet blast; Fell from the steps; Finger in the jetway door; Fell from the loading belt; Hit by a baggage tractor; Ramp agent fell from the loader; Loader trapped a foot; Drone landed on the wing; "
                 "Envelope under the windscreen; Extra box in the hold; Bees on the wing; Monkey on the stairs; Wasps at the cargo door; Ice falls from the terminal roof; Oil on the apron; Wing tip touched a lamp; Snow on top of the fuselage; "
                 "Ice below the wing tanks",
    "Ground control": "One controller for everybody; Balloon over the airport; Animal on the taxiway; Debris on the taxiway; Gust front on its way; Lightning over the apron; Storm gusts on the ground; Loose sheet of metal; Foam on the apron; Gas leak at the airport; Deer beside the taxiway; "
                      "Tortoise on the taxiway; Long queue for de-icing; Person on the taxiway; Protesters on the apron; Fire in the terminal; Fire at the next stand; Grass fire beside the apron",
    "Tower": "Rocket launch from the ground; Wheel on fire; Hot brakes; Tail hit the runway; Your own report from the runway",
    "Another aircraft": "Tailpipe fire; Panel lost on landing; Cover left on the aircraft",
    "Engineer": "Marks of a drone found; Bird found in the engine; Lightning marks; Dirt on the fan blades; Bird nest in the tail; Ice in the engine intake",
    "Dispatch": "Batteries in the hold; Part found on the runway",
}
TELLS = {title: by for by, titles in TELLS.items() for title in titles.split("; ")}
REPORTS = {"pirep", "ride", "smooth", "icing", "pirepgo", "sheargo", "smell", "bird"}            # what other crews tell: nobody has to come because of it
TREE_TELLS = {"launch": "ATC", "falling": "First officer", "dronehit": "First officer", "missiles": "ATC", "missiletest": "ATC", "pirep": "ATC", "ride": "Another aircraft", "smooth": "Another aircraft", "icing": "Another aircraft", "pirepgo": "Tower", "sheargo": "Tower", "seen": "Another aircraft", "burnt": "Another aircraft", "smell": "Another aircraft", "bird": "Another aircraft", "struck": "First officer", "captain": "First officer", "animal": "Cabin crew", "late": "Operations", "company": "Operations", "cg_smoke": "First officer"}


def phrases():
    """{answer: [what is said]}, see companion/data/phrases.txt"""
    out = {}
    for line in (TALK.parent / "phrases.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            label, text = line.split(" = ", 1)
            out[label] = [t.strip() for t in text.split(" | ")]
    return out


PHRASES = phrases()
CONTROL = {"ATC", "Tower", "Ground control", "Ramp control"}          # they begin with the callsign, and the pilot ends with it (user, 2026-12-29)
KEPT = re.compile(r"this is \{me\}|\{me\} on one|mayday, mayday|pan-pan", re.I)          # here it stands where it belongs


def lowered():
    """All words that are written small somewhere: these lose their capital when something is put in front of them."""
    text = TALK.read_text(encoding="utf-8") + (TALK.parent / "scenarios.txt").read_text(encoding="utf-8")
    return {w for w in re.findall(r"(?<![\w'])[a-z][a-z']*", text)}


SMALL_WORDS = lowered()


def called(call, text):
    """What a controller says, with the callsign first."""
    if not call or call in text or text.startswith("All stations") or not text[:1].isalnum():
        return text
    first = re.match(r"[\w']+", text)[0]
    if first[0].isalpha() and first.lower() in SMALL_WORDS and first not in ("I", "I'm", "I've", "I'll", "I'd"):
        text = text[0].lower() + text[1:]
    return f"{call}, {text}"


def signed(text, call):
    """What the pilot says to a controller, with the callsign last."""
    if not call or call in text or text.startswith("Ladies and"):
        return text
    m = re.match(r"(.*?)([.!?]*)$", text, re.S)
    return f"{m[1]}, {call}{m[2] or '.'}"


def with_ops(units):
    """Airport ops come to everything that happens at an airport (user, 2026-12-26). Where there is no airport, Engine.real leaves them out."""
    return {**units, "ops": 1} if units and not units.get("ops") else units


def places(text):
    return text.replace("A", AIR).replace("G", GROUND)


ONLY = {}                       # wordings that are only said in some parts of the flight: text -> parts


def distance(m, miles=False):
    """A visibility as a pilot says it: "1,200 metres", "half a mile"."""
    if miles:
        q = m / 1609
        for most, text in ((0.3, "a quarter of a mile"), (0.62, "half a mile"), (0.9, "three quarters of a mile"), (1.25, "one mile"), (1.75, "one and a half miles")):
            if q < most:
                return text
        return "ten miles" if q > 9.4 else f"{round(q)} miles"
    if m > 9400:
        return "more than ten kilometres"
    return f"{max(50, round(m / 50) * 50 if m < 800 else round(m / 100) * 100):,} metres"


def wording(text):
    """"{A} We're flying by hand": the text, and where it is said is kept in ONLY."""
    m = re.match(r"\{([AGgohcrdip]+)\} ", text.strip())
    if not m:
        return text.strip()
    text = text.strip()[m.end():]
    ONLY[text] = places(m[1])
    return text


def read(path=DATA):
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cat, ph, sev, title, text = (x.strip() for x in line.split(";", 4))
        cat, *marks = re.split(r"(?=[@*!%&])", cat)
        cat, _, tree = cat.partition("/")
        spot, wx = "".join(m[1:] for m in marks if m[0] == "@"), {m[1:] for m in marks if m[0] == "*"}
        placed, show, known = ("".join(m[1:] for m in marks if m[0] == k) for k in "!%&")
        kind = "F" if "F" in ph else "P" if "P" in ph else ""
        small = "S" in ph
        ph = places(re.sub("[FPS]", "", ph))
        if cat not in CATS or not set(ph) <= set(PHASES) or sev not in "123" or spot and spot not in SPOTS or not wx <= WEATHER or placed and placed not in PLACED or show and show not in SHOWS or known and known not in KNOWN:
            raise ValueError(f"scenarios.txt line {n}")
        out.append({"id": f"{cat}-{ORIGINAL_TITLES.get(title, title).lower().replace(' ', '-')}", "cat": cat, "ph": ph, "sev": int(sev), "title": title, "text": text, "tree": tree, "kind": kind, "small": small, "spot": spot, "wx": wx, "placed": placed, "show": show, "known": known,
                    "there": cat == "dst" or "{dest}" in text or "destination" in title.lower() or tree == "weather" and ph == "d"})
    return out


def read_talk(path=TALK):
    """({tree: {node: {...}}}, {category: tree}, {story title: tree}, {tree: what else it knows})"""
    trees, cats, titles, extra, tree, node = {}, {}, {}, {}, None, None
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("["):
                name, role, rest = re.fullmatch(r"\[(\w+)\] (for|aside|after|scene|risk):(.*)", line).groups()
                if role == "risk":              # what comes back when a risk goes wrong: no conversation of its own
                    f = [x.strip() for x in rest.split(";")]
                    lo, hi = f[2].split("-")
                    extra[name] = {"role": role, "better": [], "same": [], "worse": [], "crisis": "", "settled": set(), "cats": [f[0]], "cat": f[0], "ph": places(f[1]), "needs": set(), "delay": (60 * float(lo), 60 * float(hi)),
                                   "chance": float(f[3]), "into": f[4], "sev": int(f[5]), "by": f[6], "title": f[7], "text": [t.strip() for t in ";".join(f[8:]).split("|")]}
                    if f[0] not in CATS or not set(extra[name]["ph"]) <= set(PHASES):
                        raise ValueError
                    tree = node = None
                    continue
                tree, ex = trees.setdefault(name, {}), extra.setdefault(name, {"role": role, "better": [], "same": [], "worse": [], "crisis": "", "settled": set()})
                if role == "for":
                    first, *more = rest.split(";")
                    for c in first.split(","):
                        if c.strip():
                            cats.setdefault(c.strip(), name)
                    for t in more:
                        titles[t.strip()] = name
                    continue
                f = [x.strip() for x in rest.split(";")]
                if role == "scene":             # who is there comes by, see scene()
                    lo, hi = f[1].split("-")
                    ex.update(cats=["fol"], ph=places("AG"), needs=set(f[0].split()), delay=(60 * float(lo), 60 * float(hi)), sev=int(f[2]), title=f[3], text=f[5], by=f[4])
                    continue
                ex["cats"] = [c for c in CATS if c != "fol"] if f[0] == "*" else f[0].split()
                ex["ph"] = places(f[1])
                ex["needs"] = set(f[-1 if role == "aside" else 3].split()) - {"-"}
                if role == "after":
                    lo, hi = f[2].split("-")
                    ex.update(delay=(60 * float(lo), 60 * float(hi)), sev=int(f[4]), title=f[5], text=f[6])
                if not set(ex["cats"]) <= set(CATS) or not set(ex["ph"]) <= set(PHASES):
                    raise ValueError
            elif line.startswith("~crisis"):
                extra[name]["crisis"] = line.split()[1]
            elif line.startswith("~settled"):
                extra[name]["settled"] = set(line.split()[1:])
            elif line.startswith("~"):
                kind, by, text = re.fullmatch(r"~(better|same|worse) ([^:(]+): (.+)", line).groups()
                extra[name][kind] += [(by, wording(t)) for t in text.split("|")]
            elif line == ":start":
                node = tree["start"] = {"by": "", "text": [""], "when": "0", "flags": set(), "ask": [], "next": None}
            elif line.startswith(":"):
                k, when, by, flags, text = re.fullmatch(r":(\w+) (\S+) ([^:(]+?)(?: \(([\w ]+)\))?: (.+)", line).groups()
                node = tree[k] = {"by": by, "text": [wording(t) for t in text.split("|")], "when": when, "flags": set((flags or "").split()), "ask": [], "next": None}
            elif line.startswith(">"):
                node["next"] = targets(line[1:])
            else:
                ph, label, to, acts = re.fullmatch(r"- (?:\{(\w+)\} )?(.+?) > ([\w:, ]+?)((?: \+\S+)*)", line).groups()
                fl = "".join(k for k in "PF" if k in (ph or ""))
                ph = (ph or "").replace("P", "").replace("F", "")
                node["ask"].append({"ph": places(ph or "AG"), "fl": fl, "label": label, "to": targets(to), "acts": acts.split()})
        except (AttributeError, TypeError, ValueError, IndexError):
            raise ValueError(f"dialogues.txt line {n}") from None
    return trees, cats, titles, extra


def targets(text):
    out = []
    for t in text.split(","):
        name, _, w = t.strip().partition(":")
        out.append((name, int(w or 1)))
    return out


def alternates(db, lat, lon, span, exclude=(), here=None, limit=4, least=8, near=False):
    """Open airports with a long enough hard runway around a point, one in each direction, nearest first."""
    if not db:
        return []
    need = 2500 if span > 50 else 1900 if span > 25 else 1000
    con = sqlite3.connect("file:" + str(db).replace("\\", "/") + "?mode=ro", uri=True)
    try:
        f, out = geo.Frame(lat, lon), []
        g = geo.Frame(*here) if here else f
        dy = 5.0
        dx = dy / max(0.2, math.cos(math.radians(lat)))
        for ident, icao, name, ln, y, x in con.execute(
                "select ident,icao,name,longest_runway_length,laty,lonx from airport where is_closed=0 and is_military=0 and num_runway_hard>0 and num_taxi_path>0 "
                "and longest_runway_length>? and laty between ? and ? and lonx between ? and ?", (need / 0.3048, lat - dy, lat + dy, lon - dx, lon + dx)):
            code = icao or ident
            d = math.hypot(*f.xy(y, x)) / 1852
            if code not in exclude and d > least and len(code) == 4 and code.isalpha():
                fx, fy = g.xy(y, x)
                out.append((d, round(math.degrees(math.atan2(*f.xy(y, x)))) % 360, {"icao": code, "name": name, "nm": round(math.hypot(fx, fy) / 1852), "brg": round(math.degrees(math.atan2(fx, fy)) % 360),
                                "rwy": round(ln * 0.3048 / 50) * 50}))
        return detour.nearest(out) if near else detour.spread(out, limit)
    finally:
        con.close()


class Phase:
    """Which part of the flight this is, from a few simple readings. None while the crew is too busy for stories."""

    def __init__(self):
        self.flown, self.t, self.cur = False, 0.0, None

    def tick(self, ac, dt, place=""):
        """place: "stand", "runway", "apron" (parked somewhere else), or "" for taxiways and unknown airports."""
        if ac["ground"] or ac.get("water"):
            parked = ac["gs"] < 1 and (place == "stand" and (ac["brake"] or not ac["engines"]) or place != "runway" and not ac["engines"])
            if ac["gs"] > 45:
                new = None
            elif parked:
                new = "p" if self.flown else "g"
                if self.flown and not ac["engines"] and self.cur == "p" and self.t > 2400:
                    self.flown = False                      # a long stop: the next flight begins
            elif place == "runway" and not self.flown:
                new = "h"
            else:
                new = "i" if self.flown else "o"
                if self.flown and self.cur == "p" and self.t > 600:     # moving again after a turnaround
                    self.flown, new = False, "o"
        else:
            self.flown = True
            vs = ac.get("vs", 0)
            if ac.get("agl", 99999) < 3000:
                new = None
            elif self.cur in "crd" if self.cur else False:
                new = "c" if vs > 500 else "d" if vs < -500 else ("r" if self.cur != "d" or self.t > 400 else "d")
            else:
                new = "d" if vs < -500 else "c" if vs > 300 else "r"
        self.t = self.t + dt if new == self.cur else 0.0
        self.cur = new
        return new


REPEAT, LATELY = 0.05, 10                # how often a story may come back that was there before, if the pilot allows it, and never one of the last ones


class Director:
    def __init__(self, path=None, seed=None, db=None):
        self.paused = False                     # nothing new until the pilot presses the button again; forgotten when the program closes (user, 2026-12-29)
        self.notams, self.quietly = {}, 0.0      # what the real NOTAMs of the plan say: {"out"/"in": (airport, when the plan was made, words)}, see notams.py; and for how long somebody could have said it
        self.all, self.path, self.db = read(), Path(path) if path else None, db
        self.trees, self.by_cat, self.by_title, self.extra = read_talk()
        for i, x in enumerate(self.all):        # where the pilot finds it when he picks one, see groups.py
            x["group"], x["new"] = groups.place(x["cat"], self.tree_of(x), x["title"]), i >= len(self.all) - groups.NEWEST
        self.rng = random.Random(seed)
        self.phase = Phase()
        self.met = set()                        # who came by already during this evacuation
        self.rested = 1e9                       # seconds since the last event was over
        self.away = False                       # it stands, but not at a stand: pushed back, or parked somewhere else
        self.aboard = None                      # firefighters in the aircraft: "busy", "done", or nobody is seen
        self.bagged = None                      # a bag is looked for in the hold: the same
        self.looked = None                      # engineers who look at the aircraft: the same
        self.swept = None                       # airport ops on the runway: "busy", "done", "broken" off for the pilot, or nobody is seen
        self.s = {"hours": 0.0, "since": 0.0, "dice": None, "count": 0, "seen": {}, "rate": "normal", "pct": 12, "flight": "auto", "planned": [], "active": None, "held": None, "calm": None, "max3": 1, "grave": {"n": 0, "flown": False, "at": 0.0}, "later": [], "off_phases": "", "off_cats": [], "off_sev": [], "repeat": False, "recent": [], "born": time.time()}
        old = []
        if path and Path(path).exists():
            try:
                self.s.update(json.loads(Path(path).read_text(encoding="utf-8")))
            except ValueError:
                pass
            old = self.s.pop("log", [])
            if not isinstance(self.s["planned"], list):         # until 3.3.0 only one could be planned
                self.s["planned"] = [{"n": 1, **self.s["planned"]}] if self.s["planned"] else []
            a = self.s["active"]
            if a and ("path" not in a or a["tree"] not in self.trees or a["node"] not in self.trees[a["tree"]]):       # from another version
                self.s["active"] = None
        self.hold = False           # somebody is speaking: the time to answer waits
        self.sound = None           # picked up by whoever plays sounds
        self.places = spots.Places()
        self.told_off = False                   # what happens to an aircraft that left the pavement was told
        self.fly, self.scramble, self.company, self.tell = False, None, False, []         # fighter jets, see escort.py: can they come, who is wanted, is somebody there, and what they did
        # another aircraft that a story is about, see strangers.py: the scenes that are possible now; the one that is asked for; what became of it, and why there is none; whether it may go;
        # the story that waits for it: [story, words, seconds, by chance]; stories that were left out because a real aircraft is there: id -> hours; their titles, for a note; the pilot's own tug is wanted
        self.acting, self.stage, self.actor, self.actor_why, self.free = set(), None, None, "", False
        self.firs = firs.shared()
        self.fixes = lambda: ()                     # fixes on upper airways that the simulator itself has told us, see airways.py
        self.found_out = {}                       # what was found outside a closed area, see outside
        self.sight = ""                             # where the thing is that a story is about, seen from the aircraft: "about 10 miles to the north-west of us", see run.py
        self.selfstart = False                      # the option: help comes without being asked, see by_itself
        self.surprise, self.close_by = False, False         # the option; and whether the pilot is so close to it by now that he sees it
        self.casting, self.taken, self.refused, self.pull = None, {}, [], False
        # the pushback: another tug, the tug fails ("fire", "break"), back to the stand; what became of the way back ("busy", "done"), whether the tug still burns; and what was told about a contact
        self.newtug, self.blaze, self.back, self.towed, self.burning, self.told_touch, self.steps = False, None, False, None, None, False, []
        self.real = {"here": {}, "there": {}}               # the numbers behind them, see weather.read: what other crews report is what it is really like
        self.weather = {"here": None, "there": None}        # words of weather.py, None as long as it is not known
        self.wish = []              # vehicles asked for in an answer: picked up by run.py
        self.opens = []             # web pages asked for in an answer: the same
        self.saved = 0.0
        self.unseen = bool(self.s["active"])
        self.finder = None          # another way to find airports, for a version without a database
        self.ac, self.plan, self.place, self.last = None, {}, "", self.s.get("last") if self.s.get("last") in PHASES else "g"
        self.book = Path(path).with_name("history.jsonl") if path else None
        self.history = []
        if self.book and self.book.exists():
            for line in self.book.read_text(encoding="utf-8").splitlines():
                try:
                    self.history.append(json.loads(line))
                except ValueError:
                    pass
        elif old:
            self.history = [{**e, "talk": [], "end": "", "flight": ""} for e in old if not self.s["active"] or e["n"] != self.s["active"]["n"]]
            self.write_book()
        self.dropped, self.passes = [], None    # events that had to wait and were closed meanwhile; (one that is over, the one that goes on now): picked up by run.py
        if not self.s["active"]:
            self.s["held"] = None
        if self.s["active"]:                    # the program was cut off (Windows shut down, it crashed): the event ends now
            self.shut("Closed: the program had stopped")

    def shut(self, why="Closed when the program stopped"):
        """The program stops: an open event is closed for good and goes into the history. It never comes back on the next start."""
        while self.s["active"]:                 # and one that was waiting behind it
            a = self.s["active"]
            a["end"] = a["end"] or why
            self.close()

    def write_book(self):
        if self.book:
            self.history = self.history[-KEEP:]
            tmp = Path(str(self.book) + ".new")
            tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.history), encoding="utf-8")
            tmp.replace(self.book)

    def save(self):
        self.saved, self.s["last"] = self.s["hours"], self.last
        if self.path:
            tmp = Path(str(self.path) + ".new")
            tmp.write_text(json.dumps(self.s), encoding="utf-8")
            tmp.replace(self.path)

    # ------------------------------------------------ when
    @property
    def cargo(self):
        """A cargo flight: chosen in the settings, or found from SimBrief (no passengers) or the aircraft's name."""
        f = self.s.get("flight", "auto")
        return f == "cargo" or f == "auto" and bool((self.plan or {}).get("freighter"))

    def tree_of(self, x):
        return x.get("tree") or self.by_title.get(x["title"]) or (self.by_cat.get(x["cat"] + "1") if x["sev"] == 1 else None) or self.by_cat[x["cat"]]

    def compatible_load(self, x):
        p = self.plan or {}
        pax = p.get("pax") if p.get("pax_known", True) else None
        if x["id"] == 'avi-both-engines-surge' and p.get("engines") is not None and p["engines"] < 2:
            return False
        if x["id"] == 'crg-nervous-giraffe' and (not self.cargo or 0 < (p.get("span") or 0) < SMALL):
            return False
        if pax is not None and x["id"] in ('med-food-poisoning', 'med-mass-food-poisoning', 'med-motion-sickness', 'inj-injuries-from-turbulence', 'inj-broken-glass-in-the-cabin', 'unr-stag-party-out-of-control', 'unr-rush-for-the-doors', 'sec-theft-in-business-class', 'med-two-patients-at-once', 'pax-celebrity-on-board', 'pax-too-many-bags', 'unr-group-sings-and-stamps', 'pax-teenagers-lost-their-teacher', 'pax-lost-boarding-passes', 'fir-smell-of-paint'):
            return pax >= (3 if x["id"] == 'pax-celebrity-on-board' else 2)
        return True

    def flies(self, x):
        """Does this story fit this kind of flight?"""
        if not self.compatible_load(x):
            return False
        if x.get("small") and not self.little():
            return False
        k = x.get("kind", "")
        if not self.cargo:
            return k != "F"
        return k == "F" or k != "P" and not PAX_ONLY.search(x["title"] + " " + x["text"]) and self.tree_of(x) in CARGO_TREES

    def little(self):
        return 0 < (self.plan or {}).get("span", 35) < SMALL

    def fits_flight(self, q):
        return not q.get("fl") or q["fl"] == ("F" if self.cargo else "P")

    def set_rate(self, rate=None, pct=None):
        """A preset, or a chance per hour: on a preset's value, it becomes that preset; otherwise "custom"."""
        if rate == "off":                           # no more surprises, not even those that are waiting
            self.s["later"] = [x for x in self.s["later"] if not self.hidden(x)]
        if rate in RATES:
            self.s["rate"] = rate
            self.s["pct"] = PCT.get(rate, self.s.get("pct", 12))
        elif isinstance(pct, (int, float)) and not isinstance(pct, bool):
            p = min(LADDER, key=lambda x: abs(x - pct))
            self.s["pct"], self.s["rate"] = p, next((k for k, v in PCT.items() if v == p), "custom")
        else:
            return False
        self.s["paused"] = None
        if self.s["rate"] != "off" and len(self.s["off_sev"]) == 3:          # none of them could come: all are wanted again
            self.s["off_sev"] = []
        self.save()
        return True

    def hazard(self):
        """Grows with the square of the time since the last event; its mean is the chosen number of hours."""
        r = self.s["rate"]
        mean = 0 if r == "off" else 100 / max(1, min(100, PCT.get(r) or self.s.get("pct") or 12))
        return (self.s["since"] * math.gamma(1.5) / mean) ** 2 if mean else 0.0

    def tick(self, ac, dt, plan=None, place=""):
        self.ac, self.plan, self.away = ac, plan or {}, place != "stand"
        ph = self.phase.tick(ac, dt, place)
        self.last = ph or (self.last if (self.last in AIR) != ac["ground"] else "o" if ac["ground"] else "d")
        s = self.s
        s["hours"] += dt / 3600
        if self.last not in s["off_phases"] and not self.paused:        # the waiting time only runs where something may happen
            s["since"] += dt / 3600
        if s["dice"] is None:
            s["dice"] = self.rng.expovariate(1.0)
        if s["hours"] - self.saved > 1 / 60:
            self.save()
        g = s["grave"]
        if g["flown"] and not self.phase.flown or g["n"] and time.time() - g["at"] > 16 * 3600:      # the next flight, or the next day
            s["grave"] = g = {"n": 0, "flown": False, "at": 0.0}
        g["flown"] = g["flown"] or self.phase.flown
        calm = self.calm()
        if calm:
            s["since"] = 0.0
        a = s["active"]
        busy = bool(a and (not a["end"] or a["off"]["who"]))        # one thing at a time: what was planned waits for its turn
        self.rested = 0.0 if busy else self.rested + dt
        if self.casting and self.cast(dt, ph):
            return
        if self.paused:                         # what was planned waits, and its time stands still; a story that has begun goes on
            self.told_off, self.told_touch = bool(self.plan.get("off")), bool(self.plan.get("touch"))
            if a:
                self.follow(a, dt, ph)
            return
        if s.get("final") and (self.early(next((x for x in self.all if x["id"] == s["final"]), None)) and not busy or ph and ph in "ipgoh"):             # it has waited for this moment, or the moment never came
            x, s["final"] = next((x for x in self.all if x["id"] == s["final"]), None), None
            if x and self.early(x):
                self.fire(x)
                return
        off = self.plan.get("off")
        if not off:
            self.told_off = False
        elif not self.told_off:                                 # the pilot's aircraft has just come to rest beside the pavement
            self.told_off = True
            if s["rate"] != "off" and "haz" not in s["off_cats"] and not (busy and a["tree"] == "excursion"):
                if busy:                                        # a burst tyre may well end in the grass: that one waits, and goes on afterwards
                    s["held"], s["active"] = a, None
                self.fire(self.rng.choice([x for x in self.all if x["placed"] == off]))
                return
        touch = self.plan.get("touch")
        if not touch:
            self.told_touch = False
        elif not self.told_touch:                               # the aircraft has really touched another one
            self.told_touch = True
            if s["rate"] != "off" and "gnd" not in s["off_cats"] and not (busy and a["tree"] == "contact"):
                if busy:
                    s["held"], s["active"] = a, None
                self.fire(self.rng.choice([x for x in self.all if x["placed"] == "touch"]), {"whose": touch[0], "part": touch[1], "side": touch[2]})
                return
        for p in list(s["planned"]):
            if p.get("known") and self.outdated(p, ph):
                s["planned"].remove(p)
                continue
            if p["when"] == "push":
                if self.plan.get("push") and not busy:
                    s["planned"].remove(p)
                    self.fire(next((x for x in self.all if x["id"] == p["id"]), None))
                    return
                continue
            if p["when"] == "final":
                if self.early(next((x for x in self.all if x["id"] == p["id"]), None)) and not busy:
                    s["planned"].remove(p)
                    self.fire(self.told(next((x for x in self.all if x["id"] == p["id"]), None), p))
                    return
                continue
            if p["when"] == ph:
                p["in"] = p.get("in", 0.0) + dt
            elif p["when"] != "time" and p.get("in", 0) > p.get("delay", 0) and ph:         # that part of the flight went by meanwhile
                p.update(when="time", left=self.rng.uniform(40, 120), label="after this event" if busy else "soon", after=True)
            if p["when"] == "time" and not (busy and p.get("after")):
                p["left"] = max(0.0, p.get("left", 0) - dt)
            if busy or not ph or (p["left"] > 0 if p["when"] == "time" else p["when"] != ph or p["in"] <= p.get("delay", 0) or self.rested < p.get("gap", 0)):
                continue
            x = self.choose(p.get("cat"), ph, p.get("id"))
            if x and p.get("known") and x["show"] and x["show"] not in self.acting and p.get("in", 0.0) < p.get("delay", 0) + 120.0:
                continue                        # still at the stand, or too fast: in a moment there is room for it
            if x:                               # otherwise it waits for a part of the flight where it makes sense
                s["planned"].remove(p)
                self.fire(self.told(x, p))
                return
            p.update(when="time", left=0.0, label="as soon as it fits")
        for x in list(s["later"]):              # what comes back later; a new flight forgets the last one
            x["left"] -= dt
            x["age"] = x.get("age", 0) + dt
            if x["flown"] and not self.phase.flown or x["age"] > 6 * 3600:
                s["later"].remove(x)
            x["flown"] = x["flown"] or self.phase.flown
        a = s["active"]
        x = next((x for x in s["later"] if x["left"] <= 0 and ph and (x.get("scene") or ph in self.extra[x["tree"]]["ph"] and (self.extra[x["tree"]]["role"] != "risk" or ph not in s["off_phases"]) and (not calm or ph not in AIR or x["n"] == calm["n"]))), None) if not a or a["end"] and not a["off"]["who"] and a.get("done", 0) > 45 else None
        if x:
            s["later"].remove(x)
            self.come_back(x)
        elif a:
            self.follow(a, dt, ph)
        elif self.read_notam(dt, ph, calm):
            pass
        elif not calm and ph and ph not in s["off_phases"] and s["since"] > 0.1 and self.hazard() >= s["dice"]:
            self.fire(self.choose(None, ph, dice=True), dice=True)

    def pause(self, on):
        """Nothing new happens by itself. What the pilot starts now still comes."""
        self.paused = bool(on)
        if self.paused and self.casting and self.casting[3]:            # chosen by chance, and nobody knows of it yet
            self.casting = None

    def real_notam(self, ph):
        """Which of the real NOTAMs fit here: (airport, plan, words) if there is something to say that has not been said yet."""
        side = "out" if ph == "g" and not self.phase.flown else "in" if ph in tuple("rd") else ""
        n = self.notams.get(side)
        return n if n and n[2] and [side, n[0], n[1]] not in self.s.get("read", []) else None

    def read_notam(self, dt, ph, calm):
        """Dispatch reads them out, once for each airport and plan: they are no event, and nothing comes sooner or later because of them."""
        n = self.real_notam(ph) if self.s["rate"] != "off" and not calm else None
        self.quietly = self.quietly + dt if n else 0.0
        if not n or self.quietly < (90.0 if ph == "g" else 240.0 if ph == "r" else 20.0):
            return False
        side = "out" if ph == "g" else "in"
        self.s["read"] = [*self.s.get("read", []), [side, n[0], n[1]]][-8:]
        keep = {k: self.s[k] for k in ("since", "dice")}
        self.fire({"id": "dis-real-notams", "cat": "dis", "ph": ph, "sev": 1, "title": f"NOTAMs for {n[0]}", "text": f"I've got the real NOTAMs for {n[0]}. {n[2]}", "tree": "notam"})
        self.s.update(keep)
        self.save()
        return True

    def cast(self, dt, ph):
        """A story waits for the other aircraft that it is about. True: it has just begun."""
        self.casting[2] += dt
        x, words, t, dice = self.casting
        if x.get("placed") == "final" and self.near_final() and not self.on_final():
            return False                        # it stands there already: the tower says so later
        if x.get("placed") == "final" and not self.on_final() and not self.ac_ground() and not dice:
            self.casting = None                 # turned away: at the next approach
            self.wait_for(x, "final", "On final")
            return False
        fits = self.on_final() if x.get("placed") == "final" else bool(ph) and ph in x["ph"] or not ph and self.ac_ground()
        if x.get("placed") == "push" and not self.plan.get("push") and self.actor in ("no", None):
            self.casting = None                 # the pushback was over before there was room behind the aircraft
            if not dice:
                self.wait_for(x, "push", "During the pushback")
            return False
        near = self.on_final() and self.plan["final"] <= TOLD if x.get("placed") == "final" else self.close_by
        if self.hushed and self.actor == "there" and fits and not near and t < HUSHED.get(x["show"], LONGEST):
            return False                        # it is there, and nobody says so yet
        if self.actor == "there" and fits and not self.ac_ground() and x["show"] in LATER and self.plan["final"] > NOTICED:
            return False
        if self.actor in ("there", "leaving", "gone") and fits:
            self.fire(x, words, shown=True)
            return True
        if fits and self.actor not in ("no", None) and t < 480.0:
            return False
        why, self.casting = self.actor_why, None
        if why in ("taken", "uncrossed", "alone", "dry"):       # somebody real is where it would happen, or no taxiway leads across this runway: it does not
            self.taken[x["id"]] = self.s["hours"]
            if not dice:
                self.refused.append((x["title"], "no taxiway crosses this runway" if why == "uncrossed" else "no other runway crosses yours" if why == "alone" else "there is no sea in front of this runway" if why == "dry" else "another aircraft is already where it would happen"))
        elif x.get("told"):                     # announced, but there is no place for it on the pilot's way: they are somewhere else
            self.refused.append((x["title"], "the works are not on your way"))
        elif not fits and not dice and self.ac_ground() and not (self.ac or {}).get("engines") and set(x["ph"]) & set("oi") and not set(x["ph"]) & set("gp"):
            self.refused.append((x["title"], "it only happens while you are taxiing. Start your engines first"))          # it was dropped without a word (user, 2026-12-29)
        elif fits and not (dice and why == "way"):
            self.fire(x, words, shown=False)    # no room for it: words only
            return True
        return False

    @property
    def hushed(self):
        """Is something waiting there that the pilot is not to know of?"""
        return bool(self.surprise and self.casting and self.casting[0].get("show") in HUSH and not self.casting[0].get("told"))

    @staticmethod
    def told(x, p):
        """The story itself, or that it has been announced."""
        return {**x, "told": True} if x and p.get("known") else x

    def announce(self, x, n):
        """A notice has just been read out: the works that it is about wait for the pilot, on the way out or at the destination."""
        out = not self.phase.flown and set(x["ph"]) <= set("gp")
        pool = [q for q in self.all if q.get("known") == x["known"] and q["tree"] != "notice" and (q["placed"] == "final" or ("o" if out else "i") in q["ph"])]
        if not pool or any(p.get("known") == x["known"] for p in self.s["planned"]):
            return
        q = min(self.rng.sample(pool, len(pool)), key=lambda q: self.s["seen"].get(q["id"], 0))
        when = "final" if q["placed"] == "final" else "o" if out else "i"
        self.wait_for(q, when, "On final" if when == "final" else PHASES[when])
        self.s["planned"][-1].update({"known": x["known"], "of": n, "out": out, "flown": self.phase.flown, "dest": None if out else (self.plan or {}).get("dest_pos"), "in": 0.0, "delay": self.rng.uniform(4, 15)})

    def outdated(self, p, ph):
        """Announced works that the pilot has passed, or that are at an airport where he did not go."""
        if p["out"]:
            return self.phase.flown or ph == "h"
        if p["flown"] and not self.phase.flown or ph == "p" or p["when"] == "final" and ph == "i":
            return True
        p["flown"] = p["flown"] or self.phase.flown
        ac, to = self.ac or {}, p.get("dest")
        return bool(to and ph == "i" and ac.get("lat") is not None and math.hypot(*geo.Frame(*to).xy(ac["lat"], ac["lon"])) > 12000)

    def keep_calm(self, a):
        """After something serious nobody rings about spilled champagne. The rest of the flight stays quiet when the aircraft itself was
        in danger, when it goes down to land because of it, or when it went badly; otherwise for a while."""
        if a["cat"] == "fol" or a["worst"] < 2 and a["course"] != "land":
            return
        rest = self.phase.flown and bool(set(a["ph"]) & set(AIR)) and (a["course"] == "land" or a["worst"] == 3 and (a["cat"] in ("fir", "tec", "avi", "haz", "sec") or a["turns"][1] > a["turns"][0]))
        until, old = self.s["hours"] + (12.0 if rest else CALM[a["worst"]]), self.s["calm"]
        if not old or until > old["until"]:
            self.s["calm"] = {"n": a["n"], "until": until, "flown": self.phase.flown, "rest": rest, "title": a["title"]}

    def calm(self):
        """The serious event that still keeps new ones away, if there is one. A new flight begins with a clean sheet."""
        c = self.s["calm"]
        if c and (self.s["hours"] >= c["until"] or c["flown"] and not self.phase.flown):
            c = self.s["calm"] = None
        return c

    # ------------------------------------------------ what
    def suits(self, x):
        """Does the weather go with this story? A story that needs some is only told when it is known."""
        now = self.weather["there" if x.get("there") else "here"]
        return not x.get("wx") or bool(now and x["wx"] & now) or "sea" in x["wx"] and bool((self.ac or {}).get("sea"))

    def set_off(self, phases=None, cats=None, sev=None):
        """Parts of the flight, and kinds of events, that the pilot does not want by chance. What they start themself always works.
        sev: how serious events may not be (1 to 3): for everything but a story that was picked by its name. Without any of the three nothing comes by
        chance: the rate goes to "off", and back to what it was with the first one that is wanted again."""
        if isinstance(phases, str):
            self.s["off_phases"] = "".join(p for p in PHASES if p in phases)
        if isinstance(cats, list):
            self.s["off_cats"] = [c for c in CATS if c in cats and c != "fol"]
        if isinstance(sev, list):
            was, self.s["off_sev"] = len(self.s["off_sev"]), [k for k in (1, 2, 3) if k in sev]
            if len(self.s["off_sev"]) == 3 and self.s["rate"] != "off":
                self.s["paused"], self.s["rate"] = [self.s["rate"], self.s.get("pct", 12)], "off"
            elif was == 3 > len(self.s["off_sev"]) and self.s.get("paused"):
                (self.s["rate"], self.s["pct"]), self.s["paused"] = self.s["paused"], None
        self.save()

    def wanted(self, x):
        """Is it as serious as the pilot wants them? With all three switched off only nothing comes by chance: what they plan themself may be anything."""
        return x["sev"] not in self.s["off_sev"] or len(self.s["off_sev"]) == 3

    def set_limit(self, n):
        """Emergencies that may come by chance in one flight; None: no limit."""
        self.s["max3"] = n if n in (0, 1, 2) and not isinstance(n, bool) else None
        self.save()

    def quiet(self):
        """Why nothing comes by chance at the moment, for the panel."""
        c = self.calm()
        if not c or self.s["rate"] == "off" or (self.s["active"] or {}).get("n") == c["n"] and not self.s["active"]["end"]:
            return None
        return {"rest": bool(c.get("rest")), "title": c.get("title", ""), "min": max(1, math.ceil((c["until"] - self.s["hours"]) * 60))}

    def possible(self):
        """How many stories the dice can choose from, by part of the flight and by kind."""
        every = [x for x in self.all if self.flies(x) and not (x["sev"] == 3 and self.s["max3"] == 0)]
        ok = [x for x in every if x["sev"] not in self.s["off_sev"]]
        return {"sev": {k: sum(x["sev"] == k and x["cat"] not in self.s["off_cats"] and bool(set(x["ph"]) - set(self.s["off_phases"])) for x in every) for k in (1, 2, 3)},
                "phases": {p: sum(p in x["ph"] and x["cat"] not in self.s["off_cats"] for x in ok) for p in PHASES},
                "cats": {c: sum(x["cat"] == c and bool(set(x["ph"]) - set(self.s["off_phases"])) for x in ok) for c in CATS if c != "fol"},
                "left": sum(x["cat"] not in self.s["off_cats"] and bool(set(x["ph"]) - set(self.s["off_phases"])) for x in ok)}

    def choose(self, cat=None, ph=None, id_=None, dice=False):
        if id_:
            return next((x for x in self.all if x["id"] == id_ and self.compatible_load(x) and ph and ph in x["ph"] and (not x.get("small") or self.little()) and (x.get("placed") not in ("volcano", "gps", "launch", "conflict") or self.sense(x))), None)
        pool = [x for x in self.all if (not cat or groups.holds(cat, x)) and self.flies(x) and self.wanted(x)]
        pool = [x for x in pool if ph and ph in x["ph"] and self.sense(x) and self.suits(x)]
        if not ((self.plan or {}).get("danger") or {}).get("chance"):         # missiles: only for who picks them, or has switched them on
            pool = [x for x in pool if x.get("placed") != "conflict"]
        if dice:
            pool = [x for x in pool if self.s["hours"] - self.taken.get(x["id"], -9.0) > 0.25]
            full = self.s["max3"] is not None and self.s["grave"]["n"] >= self.s["max3"]        # enough emergencies for one flight
            pool = [x for x in pool if x["cat"] not in self.s["off_cats"] and not (full and x["sev"] == 3)]
        if not pool:
            return None
        if not cat:                         # first the kind of trouble, then the story: big categories must not drown small ones
            kinds = sorted({x["cat"] for x in pool})
            recent = [e["cat"] for e in self.history[-3:]]
            w = [math.sqrt(sum(self.slick(x) for x in pool if x["cat"] == k)) * (0.25 if k in recent else 1.0) for k in kinds]
            k = self.rng.choices(kinds, w)[0]
            pool = [x for x in pool if x["cat"] == k]
        if dice and self.s["repeat"] and self.rng.random() < REPEAT:                    # now and then one that came before, but not lately
            again = [x for x in pool if self.s["seen"].get(x["id"], 0) and x["id"] not in self.s["recent"]]
            if again:
                return self.rng.choice(again)
        least = min(self.s["seen"].get(x["id"], 0) for x in pool)
        pool = [x for x in pool if self.s["seen"].get(x["id"], 0) == least]         # no repeats until all had their turn
        grown = min(1.0, self.s["hours"] / 15)          # gentle at first; serious trouble becomes likelier with experience
        return self.rng.choices(pool, [{1: 1.0 - 0.5 * grown, 2: 1.0, 3: 0.35 + 0.65 * grown}[x["sev"]] * (3 if x.get("wx") else 1) * self.slick(x) * RARE.get(x["tree"], 1.0) for x in pool])[0]

    def slick(self, x):
        """How much likelier a story is in this weather: whoever slides off does it on wet or icy ground, and where nobody sees far somebody ends up on the wrong runway (user, 2026-12-27)."""
        now = self.weather["there" if x.get("there") else "here"] or set()
        if x.get("show") in SLIDES or SLID.search(x["title"] + " " + x["text"]):
            return 5.0 if now & {"ice", "snow"} else 3.0 if now & {"rain", "storm", "wet"} else 1.0
        if x.get("show") in STRAYS or STRAYED.search(x["title"] + " " + x["text"]):
            return 2.5 if now & {"fog", "rain", "snow", "storm"} else 1.0
        return 1.0

    def sense(self, x):
        """Not at this height: flaps and wheels belong to the first and last part of a flight, losing the pressure to high altitudes."""
        if x["tree"] == "notice" and (self.notams.get("in" if x.get("there") else "out") or (0, 0, ""))[2]:       # there are real ones: nobody makes any up
            return False
        if x.get("known") and (x["tree"] != "notice" or any(p.get("known") == x["known"] for p in self.s["planned"])):         # planned works never come out of nowhere, and nobody announces them twice
            return False
        if x["tree"] == "apufire" and not (self.plan or {}).get("apu", True):       # nothing to burn there
            return False
        if x["tree"] == "swept" and self.phase.cur != "d":      # closed for half an hour, hours before the arrival: nobody would care
            left = self.eta()
            return left is not None and left < 50
        if "{fir}" in x["text"] and self.ac and self.ac.get("lat") is not None and not self.regions():          # no region between here and the destination: nothing can be closed on the way
            return False
        if x.get("placed") in ("volcano", "gps"):
            return bool(self.places.fits(x["placed"], self.ac, self.plan))
        if x.get("show") in beached.KINDS and not (self.plan or {}).get("coast"):
            return False
        if x.get("show") in crossing.KINDS and not (self.plan or {}).get("crossing"):          # there is no such runway here
            return False
        if x.get("placed") == "conflict":
            return ((self.plan or {}).get("danger") or {}).get("danger") == x["show"]
        if x.get("placed") == "launch":
            return bool((self.plan or {}).get("launch"))
        if x.get("placed") == "push":
            return bool((self.plan or {}).get("push"))
        if x.get("placed") in (*OFF, "touch"):          # by chance never: only when it has really happened, see tick()
            return False
        crews, real = (self.plan or {}).get("crews") or {}, self.real["there" if x.get("there") else "here"] or {}
        if any("{" + k + "}" in x["text"] and crews.get("some") and not crews.get(k) for k in ("behind", "beside")):         # there are others, but nobody who could see it
            return False
        if ("{vis}" in x["text"] or "{seen}" in x["text"]) and real.get("vis") is None:             # nobody makes up what it is like there
            return False
        if x["tree"] == "rvsm":
            return bool(self.ac) and (self.ac.get("alt") or self.ac.get("agl") or 0) > HIGH
        agl = (self.ac or {}).get("agl")
        if agl is None or self.ac_ground():
            return True
        if x["tree"] == "pressure":
            return agl > 14000
        return agl < 13000 or "r" in x["ph"] or not (x["tree"] in ("gear", "flaps", "tyre") or "take-off" in x["title"])

    def on_final(self):
        """Is the aircraft lined up, at the right distance for somebody to be in its way?"""
        nm = (self.plan or {}).get("final")
        return nm is not None and FINAL[0] <= nm <= FINAL[1]

    def near_final(self):
        """Lined up, but further out: time to put the other aircraft in its place."""
        nm = (self.plan or {}).get("final")
        return nm is not None and FINAL[0] <= nm <= EARLY

    def early(self, x):
        """May it be put in its place already? Only one that stands there: one that crosses would be gone before anybody hears of it."""
        return self.on_final() or self.near_final() and bool(x) and x.get("show") in STANDS and x["show"] in self.acting

    def eta(self):
        """Minutes to the destination, or None."""
        ac, to = self.ac or {}, (self.plan or {}).get("dest_pos")
        if not to or ac.get("ground", True) or ac.get("gs", 0) < 80 or ac.get("lat") is None:
            return None
        return math.hypot(*geo.Frame(ac["lat"], ac["lon"]).xy(*to)) / (ac["gs"] * 0.5144) / 60 * 1.15

    def clock(self, minutes):
        """("1435Z", seconds until then): about that many minutes from now, by the clock of the simulator."""
        now = (self.ac or {}).get("zulu")
        now = (time.time() if now is None else now) % 86400 / 60
        end = math.ceil((now + minutes) / 5) * 5
        return f"{end // 60 % 24:02d}{end % 60:02d}Z", (end - now) * 60

    def regions(self):
        """The flight information regions that are still ahead, for closed airspaces."""
        return self.firs.ahead(self.ac, self.plan) if self.ac and self.ac.get("lat") is not None else []

    def region(self):
        """One of the next ones on the way. Picked by hand on a short flight: the next one there is, or where the pilot is."""
        ahead = self.regions()
        if ahead:
            return self.rng.choice(ahead[:5])
        way = self.firs.along(self.firs.way(self.ac, self.plan)) if self.ac and self.ac.get("lat") is not None else []
        return way[min(1, len(way) - 1)][0] if way else self.rng.choice(("Reims", "Langen", "Barcelona"))

    def words(self):
        r = self.rng
        age = r.choice([r.randint(19, 45), r.randint(40, 85)])
        row = r.randint(4, 31)
        p = self.plan or {}
        pax = p.get("pax") if p.get("pax_known", True) else None
        most = max(2, min(6, pax if pax is not None else 6))
        return {"eng": r.randint(1, max(1, p.get("engines") or 2)), "side": r.choice(["left", "right"]), "fir": self.region(),
                "who": f"{'An' if str(age)[0] == '8' else 'A'} {age}-year-old {r.choice(['man', 'woman'])}", "row": row, "seat": f"{row}{r.choice('ABCDEF')}",
                "n": r.randint(2, most), "alt": p.get("alt") or "your alternate", "callsign": p.get("callsign") or "", "you": p.get("callsign") or ("You at the holding point" if self.ac_ground() else "You on final"), "other": f"{r.choice(('Skylark', 'Marigold', 'Sunbeam', 'Kingfisher Blue'))} {r.randint(2, 9)}{r.randint(1, 9)}{r.randint(1, 9)}", "min": r.choice([10, 15, 20, 25, 30, 40]), "door": r.choice(["1L", "1R", "2L", "2R"]), "whose": "the aircraft next to you", "part": "wing tip", **self.placed_words(self.places.any("volcano", r)), "area": self.places.any("gps", r)["name"], **(p.get("launch") or launch.words(None)), "zone": (p.get("danger") or {}).get("zone") or "this area", "shut": (p.get("danger") or {}).get("shut") or missiles.SHUT[0],
                "dest": (self.plan or {}).get("dest") or "your destination", "origin": (self.plan or {}).get("origin") or "your departure airport"}

    def numbers(self, x):
        """The weather as it really is, in the words of another crew. Where nothing is known, or it is not as bad as the story says (picked by hand): something that fits."""
        f, r = self.real["there" if x.get("there") else "here"] or {}, self.rng
        c = (self.plan or {}).get("crews") or {}
        miles, vis, base, wind, gust = f.get("miles"), f.get("vis"), f.get("base"), f.get("wind"), f.get("gust")
        bad = vis if vis is not None and vis <= 3000 else r.choice((300, 400, 500, 600, 800))
        blow = max(gust or 0, wind or 0)
        if vis is None:
            vis, base, wind, gust = r.choice((4000, 6000, 8000, 10000)), r.choice((None, 1200, 1800, 2500)), r.randint(4, 14), None
            turn = r.randint(1, 36) * 10
        else:
            turn = f.get("dir")
        return {"vis": distance(bad, miles), "less": distance(bad * 0.6, miles), "base": f"{base if base and base <= 1000 else r.choice((200, 300, 400)):,}", "gust": blow if blow >= 22 else r.choice((28, 32, 35, 38)),
                "seen": distance(vis, miles), "cloud": f"clouds at {base:,} feet" if base else "hardly a cloud",
                "blow": "calm" if not wind or wind < 3 else (f"{turn or 360:03d} degrees at {wind} knots" if turn is not None else f"{wind} knots, from everywhere") + (f", gusting {gust}" if gust else ""),
                "behind": c.get("behind") or "the crew behind you", "beside": c.get("beside") or "the crew on the stand next to you", "ahead": c.get("ahead") or "the crew ahead of you"}

    @staticmethod
    def placed_words(z):
        return {"hill": z["name"], "field": z["icao"], "radius": z["nm"]}

    @staticmethod
    def fill(text, w):
        if not w.get("layout") and any(k in text for k in ("{row}", "{seat}")):
            text = re.sub(r"(?i)row \{row\}", "the middle of the cabin", text)
            text = re.sub(r"(?i)\b(in|at|from|for) \{seat\}", r"\1 the forward cabin", text)
            text = text.replace("{seat}", "a forward seat").replace("{row}", "the middle section")
        if not w.get("doors"):
            text = text.replace("Door {door}", "The forward door").replace("door {door}", "the forward door")
        for k, v in w.items():
            text = text.replace("{" + k + "}", str(v))
        if "who" not in w:
            return text
        out, start = "", True               # "A 54-year-old man" in mid-sentence becomes "a 54-year-old man"
        for part in text.split(w["who"]):
            if out or not start:
                head = out.rstrip()
                out += w["who"] if not head or head[-1] in ".!?" else w["who"][0].lower() + w["who"][1:]
            out += part
            start = False
        return out[0].upper() + out[1:]

    def fire(self, x, words=None, dice=False, shown=None):
        """shown: the other aircraft that it is about is really there. None: nobody has looked for a place yet."""
        if not x or not self.compatible_load(x):
            return False
        s = self.s
        if x.get("placed") == "final" and not (self.early(x) and shown is None or self.on_final()) and not self.ac_ground():             # not there yet: it waits, and nobody knows
            s.update(final=x["id"], since=0.0, dice=self.rng.expovariate(1.0))
            self.save()
            return True
        if x.get("show") in beached.KINDS and shown is None and not (self.plan or {}).get("coast"):
            self.refused.append((x["title"], "there is no sea in front of this runway"))
            return True
        if x.get("show") in crossing.KINDS and shown is None and not (self.plan or {}).get("crossing"):          # picked where it cannot happen
            self.refused.append((x["title"], "no other runway crosses yours"))
            return True
        if x.get("show") in self.acting and shown is None:
            self.casting, self.stage, self.actor, self.actor_why = [x, words, 0.0, dice], x["show"], "coming", ""
            return True
        self.casting, self.free = None, False
        if s["active"]:
            self.close(back=False)
        zone = None
        if x.get("placed") in ("volcano", "gps"):
            zone = dict(self.places.fits(x["placed"], self.ac, self.plan) or self.places.any(x["placed"], self.rng))
            words = {**(self.placed_words(zone) if x["placed"] == "volcano" else {"area": zone["name"]}), **(words or {})}
        name, sender, units, who, _ = CATS[x["cat"]]
        tree = self.tree_of(x)
        sender = x.get("by") or TELLS.get(x["title"]) or TREE_TELLS.get(tree) or sender
        if self.cargo and sender == "Cabin crew":
            sender = "First officer"
        sender = OTHERS.get(tree, "Tower" if tree == "excursion" and x["cat"] == "haz" else sender)
        left = self.eta() if tree == "swept" else None
        until, lasts = self.clock(self.rng.choice((12, 15)) if tree == "sweep" else min(self.rng.choice((10, 15, 20, 25)), max(8.0, (left or 99) - 4)))
        finds = runway.find(x["title"] + " " + x["text"], self.rng)
        w = {"until": until, "found": finds[0], **self.words(), **self.numbers(x), **(words or {}), "what": (words or {}).get("what") or x["title"]}
        if tree == "ramp_contact":
            w["stair_end"] = self.rng.choice(("forward", "rear")) if len((self.plan or {}).get("doors") or []) > 1 else "forward"
        p_eng = int((self.plan or {}).get("engines") or 2)
        key = x["id"]
        plan = self.plan or {}
        pax = plan.get("pax") if plan.get("pax_known", True) else None
        seats, doors = plan.get("seats"), plan.get("doors")
        if isinstance(seats, (list, tuple)) and seats:
            seat = str(self.rng.choice(seats))
            if re.fullmatch(r"\d+[A-Z]", seat):
                w.update(layout=True, seat=seat, row=int(seat[:-1]))
        if isinstance(doors, (list, tuple)) and doors:
            w.update(doors=True, door=self.rng.choice(doors))
        if "{litres}" in x["text"]:
            w["litres"] = self.rng.choice([15, 30, 50, 80])
        if "{group}" in x["text"]:
            limit = (pax if pax is not None else 24) - (key == 'pax-celebrity-on-board')
            w["group"] = self.rng.randint(2, max(2, min(limit, 24)))
        if tree == "standby_crew":
            w["delay"] = self.rng.randrange(20, 91, 5)
        if tree == "watch_theft":
            w["n"] = self.rng.randint(1, max(1, min(4, pax-1 if pax is not None else 4)))
            w["suspects"] = "one suspect" if w["n"] == 1 else f'{w["n"]} suspects'
        if tree == "crew_patients":
            w["n"] = 3 if key == 'crw-crew-faint-one-after-another' else self.rng.randint(2,3) if key == 'crw-dizzy-after-the-crew-meal' else 2
            w["crewstatus"] = "A third crew member is also off duty." if w["n"] == 3 else "Only those two are affected."
        if tree == "meal_patients" and key == 'med-mass-food-poisoning':
            w["n"] = self.rng.randint(2, max(2,pax)) if pax is not None and pax < 8 else self.rng.randint(8, min(30,pax or 30))
        count = 0
        if who and who != "fire" and ("{who}" in x["text"] or x["cat"] in ("med", "inj", "unr")):
            # Count subjects rather than inferring roles from the words in a report.
            count = 1
            if key in ("med-motion-sickness", "inj-broken-glass-in-the-cabin", "unr-rush-for-the-doors"):
                count = w["n"]
            elif key in ("unr-fight-about-an-armrest", "inj-elbow-war", "unr-two-exes-in-one-row"):
                count = 2
        if x["cat"] == "crw" and tree not in ("pilotdown","captain","cabincrew","crew_patients"):
            units, who, count = {}, "", 0
        if tree in ("pilotdown","captain","cabincrew","crew_patients","pilot_meals"):
            who, units, count = "medic", {"ambulance": 1}, w["n"] if tree == "crew_patients" else 0 if tree == "pilot_meals" else 1
        if tree == "two_patients":
            count = 2
        if key == "inj-injuries-from-turbulence":
            count = w["n"] + 1
        if tree == "meal_patients":
            count = w["n"]
        if tree in ("watch_theft","protected_witness","mini_drone","pilot_meals","loose_oxygen","fuel_priority","fuel_advisory","runway_recovery","case_unusual_passenger_list","case_strange_ticking") or key in ('sec-phone-message-from-a-passenger', 'sec-unknown-powder-in-an-envelope', 'sec-passenger-too-nervous', 'sec-changed-their-mind', 'sec-passenger-takes-many-photos', 'sec-locked-briefcase', 'unr-refuses-to-leave', 'unr-passenger-refuses-to-disembark', 'sec-knife-found-in-the-galley', 'sec-extra-box-in-the-hold', 'sec-stowaway-in-the-wheel-well', 'med-plaster-from-the-first-aid-kit', 'fir-overheated-phone', 'fir-steam-from-the-oven'):
            units, who, count = {}, "", 0
        if tree in ('case_laser_from_the_ground', 'case_drone_near_the_approach', 'case_volcanic_ash_reported', 'case_solar_storm', 'case_another_aircraft_with_fumes', 'case_parachutists_below', 'case_satellite_coming_down', 'case_near_miss_with_a_drone', 'case_missile_test_announced', 'case_smoke_from_a_forest_fire', 'case_unknown_aircraft_close_by'):
            units, who, count = {}, "", 0
        if tree == "pilot_fatigue":
            sender = "First officer"
        if tree in ("fuel_priority", "fuel_advisory", "runway_recovery"):
            sender = "ATC"
        if key == 'gnd-lost-on-the-airport':
            sender = "First officer"
        if key in ('crw-purser-lost-their-voice', 'crw-purser-unwell'):
            sender = "Cabin crew"
        if tree.startswith("access_") or tree == "stairs_fall":
            sender, who, count, units = "Ground staff", "medic", 1, {"ambulance":1}




        if tree in ("impact", "drone_stop", "solo_tower", "strike_route"):
            units, who, count = {}, "", 0
            sender = {"impact":"First officer", "drone_stop":"Ground control", "solo_tower":"Ground control", "strike_route":"Dispatch"}[tree]
        if tree == "drone_marks":
            sender, units = "Engineer", {"engineer":1}
        if x.get("tree") in ("reroute", "newroute", "coffee", "sweep", "notice", "notam", "launch", "falling", "missiles", "missiletest", "balloon", "strike_slot", "strike_one", "strike_shut", *REPORTS):        # airport ops are on their way to the runway already
            units = {}
        if tree in OTHERS:                      # vehicles go to the other aircraft, if that is somewhere at this airport; never to ours
            units = {"crash": 2, "engine": 1, "ambulance": 1} if x.get("spot") else {}
        if x["cat"] in ("tec", "avi") and x["sev"] < 3 and self.last in "gp":           # at the stand somebody has to look at it, nobody has to put it out
            units = {"engineer": 1} if x["cat"] == "tec" else {"engineer": 1, "command": 1}
        if tree in BY:
            sender, units = BY[tree], {}
        if tree in ("inspect", "seen", "burnt"):        # nobody has to be saved: they look at it, wherever it stands
            units = {"engineer": 1, "ops": 1}
        if tree == "excursion":
            units = {"crash": 2, "engineer": 1, "ops": 1, "ambulance": 1}
        if self.tree_of(x) == "spill":                  # foam, somebody to close it, and somebody to look at it afterwards
            units = {"crash": 2 if x["sev"] == 3 else 1, "hazmat": 1, "engineer": 1}
        elif units and HAZMAT.search(x["title"]):
            units = {**units, "hazmat": 1}
        thing = items.find(x["cat"], x["title"] + " " + x["text"])            # what firefighters can carry out, and what the others call it
        if thing:
            w["thing"] = thing[0]
        raw = x["title"] + " " + x["text"]              # on which side of the aircraft it is, if the story says so
        sided = w["side"] if "{side}" in raw else ("left" if w["eng"] <= max(2, p_eng) / 2 else "right") if "{eng}" in raw else ""
        lying = tree.startswith("access_") or tree == "stairs_fall" or x["cat"] == "inj" and set(x["ph"]) <= set("gp") and not INDOORS.search(x["title"] + " " + x["text"])
        carry = who == "medic" and bool(count) and not lying and tree != "birth" and (x["sev"] == 3 or bool(CARRIED.search(raw)))
        p = self.plan or {}
        e = {"n": s["count"] + 1, "id": x["id"], "cat": x["cat"], "kind": name, "from": sender, "sev": x["sev"], "title": self.fill(x["title"], w), "text": called(self.callsign(w), self.fill(x["text"], w)) if sender in CONTROL else self.fill(x["text"], w),
             "ph": x["ph"], "units": with_ops(units), "spot": x.get("spot", ""), "burns": key in ACTIVE_FIRE, "at": None, "time": time.time(), "words": w, "sided": sided, "age": 0.0, "asked": False, "alternates": [],
             "off": {"who": who if count else "", "count": min(4, count), "remaining": count, "total": count, "how": "ground" if lying and count else "stretcher" if carry or x["sev"] == 3 and who == "medic" else "walk", "carry": carry},
             "zone": zone, "until": lasts, "sweep": "asked" if tree == "sweep" else "", "finds": finds, "thing": thing, "carried": False, "tree": tree, "node": "start", "talk": [], "left": PATIENCE[x["sev"]], "wait": None, "end": "", "hurt": 0, "note": "",
             "stack": [], "course": "", "mood": max(-1.0, min(1.0, self.rng.gauss(0, 0.45))), "trend": "", "worst": x["sev"], "turns": [0, 0], "used": [], "asides": 0, "still": 0.0,
             "news": self.rng.uniform(*NEWS[x["sev"]]), "ping": None, "quiet": 0.0, "asked_news": 0, "hurried": False, "crisis": False, "place": self.last, "path": ["start"], "show": bool(shown), "wanted": x.get("show", "") in strangers.TAXIWAY | strangers.RUNWAY, "cast": x.get("show", "") if shown else "",
             "flight": f"{p.get('origin') or '?'} - {p.get('dest') or '?'}" if p.get("origin") or p.get("dest") else ""}
        if x["cat"] == "dst" or x["sev"] == 3 and not self.ac_ground():
            e["alternates"] = self.where(x["cat"] == "dst")
        if count > 4:
            e["text"] += " Up to four people can be transferred at a time."
        if tree in ("crew_patients", "two_patients", "pilotdown", "captain", "cabincrew"):
            e["patients"] = [{"number": i+1, "checked": False} for i in range(count)]
        if key == "crw-cabin-not-ready":
            w["damage"] = "the broken crew seat"
        if tree == "f_patient":
            e["outcome"] = "good" if self.rng.random() < 0.75 else "bad"
        e["original_dest"] = plan.get("dest")
        e["original_pos"] = plan.get("dest_pos")
        self.prepare_story(e)
        s.update(active=e, count=s["count"] + 1)
        if x["cat"] != "fol" and x["sev"] == 3:
            s["grave"].update(n=s["grave"]["n"] + 1, at=time.time())
        if tree == "notice" and x.get("known"):
            self.announce(x, e["n"])
        if x["cat"] != "fol":                   # what comes back later does not delay the next event
            s.update(since=0.0, dice=self.rng.expovariate(1.0))
            s["seen"][x["id"]] = s["seen"].get(x["id"], 0) + 1
            s["recent"] = [*s["recent"], x["id"]][-LATELY:]
        if x["title"] == "Fighters next to you" and self.fly:       # the story begins with them beside the cockpit
            self.order_jets(e, 0.0, beside=True)
        self.unseen = True
        self.sound = "message" if sender in ("Dispatch", "Operations", "Company security") and x["sev"] < 3 else "urgent" if x["sev"] == 3 else "chime"
        self.save()
        return True

    def prepare_story(self, a):
        """Keep facts that are shared between the opening, status calls and the final report."""
        tree, key, w = a["tree"], a["id"], a["words"]
        if tree == "darkfinal":
            w.setdefault("light_extent", "Partial edge-light outage reported. Exact extent unknown.")
        if tree == "ramp_contact":
            self.ramp_report(a)
        if tree in ("strike_one", "strike_shut") and not self.plan.get("alt"):
            w["alt"] = "an alternate"
        if tree == "strike_slot":
            w["slipped"] = w["min"] + 15
        elif tree == "strike_one":
            if key == "dst-long-gaps-on-the-approach":
                w["sequence"] = "Approach is spacing aircraft ten miles apart. Allow about {min} extra minutes.".format(**w)
            else:
                w["sequence"] = "One runway is available. The current estimate is {min} minutes of extra delay.".format(**w)
        elif tree == "strike_route":
            w["sector"] = ("The sector is still open. We'll check whether you can exit before the restriction starts." if self.last in AIR
                           else "The sector is closed for the day. No reopening has been confirmed.")
        elif tree == "crosswait":
            w["crossing_report"] = ("They were assigned the other runway. We're checking the readback." if "landing" in key
                                    else "They started their take-off roll without clearance. We're checking the readback.")
        elif tree == "missiles":
            w["closure"] = (w["shut"].replace("{dest}", w["dest"]) if w["shut"] == missiles.SHUT[2]
                            else "Your destination is outside the closed area, but nobody flies through it. I'll have to take you around.")
        elif tree == "dronehit":
            site = "engine" if "engine" in key else "wing" if "wing" in key else "nose"
            a["impact_point"] = site
            w["traffic"] = ("I'm alerting departing traffic." if self.last == "c" else "I'm warning following arrivals.")
            w["view"] = {"engine":"We heard the impact. We can't assess internal engine damage from here.",
                         "nose":"We felt a jolt. The nose is out of sight from the cabin.",
                         "wing":"There's a dent on the {side} leading edge. We can't assess the structure from here."}[site].format(**w)
            w["stable"] = {"engine":"Engine {eng} vibration has levelled off. The ingestion still requires inspection.",
                           "nose":"The airspeed readings agree. The nose still needs inspection.",
                           "wing":"The dent is visible on the {side} wing. The readings are stable."}[site].format(**w)
            w["serious"] = {"engine":"Vibration on engine {eng} is still increasing.",
                            "nose":"The speed readings disagree after the nose strike.",
                            "wing":"The crew report a possible tear in the {side} leading edge."}[site].format(**w)
            w["trend_report"] = {"engine":self.rng.choice(("Engine {eng} vibration remains high.", "Engine {eng} vibration is increasing.", "Engine {eng} vibration is easing. The ingestion still needs investigation.")),
                                 "nose":"The speed readings still disagree.",
                                 "wing":"The possible tear still needs a structural check."}[site].format(**w)
            w["release"] = ("The nose inspection found only superficial marks. The probes passed their checks. Maintenance has signed off the inspection."
                            if site == "nose" else "The {side} leading edge has a shallow dent within limits. Maintenance has signed off the inspection.".format(**w))
            w["grounding"] = {"engine":"Engine {eng} needs an internal examination after the ingestion.",
                              "nose":"The nose and air data probes need further checks.",
                              "wing":"The {side} leading edge needs a structural examination."}[site].format(**w)
            a["fragment"] = self.rng.random() < 0.5
            w["evidence"] = ("Inspection complete. We recovered a fragment and secured it for identification." if a["fragment"]
                             else "Inspection complete. No recoverable debris was found.")
        if tree == "drones" or key == "haz-drones-over-your-runway":
            a["drones"] = 3
            if key == "haz-drones-over-your-runway":
                a["drone_check"] = self.rng.uniform(16, 45)

    def ramp_report(self, a):
        w = a["words"]
        # The target, findings and available repairs all describe the same component.
        reports = {
            "tec-belt-loader-dented-the-cargo-door": ("cargo_frame", "cargo door frame",
                "The dent is within limits. The door closes and locks normally.",
                "The frame is distorted. The door will not lock correctly.", "door frame"),
            "tec-baggage-tractor-clipped-an-engine": ("cowling " + str(w["eng"]), f"cowling of engine {w['eng']}",
                "Only the finish is scuffed. The cowling and latches are intact.",
                "The cowling is cracked near a latch. The engine needs further inspection.", "cowling"),
            "tec-fuel-truck-touched-the-wing": ("wing " + w["side"], w["side"] + " wing underside",
                "No structural damage found. The fuel crew can review the restart of fuelling.",
                "The lower wing skin is deformed. Keep fuelling suspended.", "wing skin"),
            "tec-stairs-pushed-against-the-fuselage": ("sill " + w.get("stair_end", "forward"), "panel below the " + w.get("stair_end", "forward") + " door sill",
                "Only the paint is scuffed. The sill and panel are intact.",
                "The panel below the sill is buckled and the frame is distorted.", "fuselage panel"),
            "tec-power-unit-rolled-into-the-nose-gear": ("nosegear", "nose gear and its attachments",
                "The steering check passed. There's no damage to the gear or its attachments.",
                "A steering link is bent. The aircraft must remain parked.", "steering assembly"),
            "tec-truck-backed-into-the-tail": ("tail", "tail assembly",
                "Only a paint mark. The tail surfaces and controls checked out.",
                "The tail surface is dented near a hinge. We need a structural inspection.", "tail surface"),
        }
        target, part, minor, major, component = reports[a["id"]]
        a["point"] = target
        w["equipment_clear"] = ("The power unit has been secured and moved clear of the nose gear." if target == "nosegear"
                                else "Photographs taken. The equipment is secured and clear of the aircraft.")
        w["checked_part"] = f"We've inspected the {part}." + (" No fuel leak found. Fuelling is still suspended." if target.startswith("wing") else "")
        w["minor_contact"] = minor
        w["major_contact"] = major
        w["limited_contact"] = "The scrape below the sill needs surface protection. Maintenance has approved a temporary repair for this panel."
        parked = a.get("place") == "p"
        w["release_contact"] = "Inspection logged for the next crew." if parked else "Inspection signed off and recorded. Aircraft released for departure."
        w["contact_repair"] = (f"Allow several hours for the {component} assessment. The repair time depends on the findings." +
                               ("" if parked else " Dispatch will review alternatives if the flight is delayed."))

    def landing_message(self, a):
        runway = (self.plan or {}).get("landing_runway")
        suffix = ("Runway " + runway + ", cleared to land.") if runway else "Cleared to land."
        if a["tree"] == "darkfinal":
            return suffix
        prefix = {"haz-take-off-on-the-crossing-runway":"Traffic no longer a factor.",
                  "haz-landing-on-the-crossing-runway":"Crossing traffic clear.",
                  "haz-balloon-in-your-approach":"The balloon has drifted clear of final."}.get(a["id"], "The runway is clear.")
        if a["id"] == "haz-drones-over-your-runway":
            if a.get("drones", 3):
                self.say("Airport operations", "Drone activity has ceased. All three drones are accounted for.")
                a["drones"] = 0
            prefix = "Runway clear."
        return prefix + " " + suffix

    def closure_times(self, a):
        w = a["words"]
        remaining = w["min"] - a["age"] / 60
        eta = self.eta()
        if remaining <= 0:
            w["deadline"] = "The deadline has passed. Routine arrivals are suspended."
        else:
            w["deadline"] = f"Routine arrivals stop in {math.ceil(remaining)} minutes. No extension is confirmed."
        if eta is None:
            w["arrival_window"] = "We have no reliable arrival estimate. Please compare your ETA with the deadline."
        else:
            delta = remaining - eta
            w["arrival_window"] = f"Estimated arrival in {math.ceil(eta)} minutes, roughly {round(abs(delta))} minutes " + ("before" if delta > 0 else "after") + " the deadline. No slot guaranteed."
        w["agreement"] = ("The restriction has been lifted. Routine arrivals can resume." if remaining <= 0 else
                          "The planned closure has been cancelled. Routine arrivals will continue.")

    def where(self, near_destination):
        """Airports to consider: around the destination if that is the problem, otherwise around the aircraft."""
        here = (self.ac["lat"], self.ac["lon"]) if self.ac else None
        p = self.plan or {}
        closed = missiles.area(self.ac) if here and (self.s["active"] or {}).get("tree") == "missiles" else None
        if closed:                                          # nothing in the closed area, not even the alternate of the flight plan
            out, own, home = self.outside(closed)[0], [], self.way_back(closed)
            alt = p.get("alt")
            if alt and p.get("alt_pos") and alt != p.get("dest") and not closed.closed(tuple(p["alt_pos"])):
                q = tuple(p["alt_pos"])
                own.append({"icao": alt, "name": "Alternate in your flight plan", "nm": round(firs.nm(here, q)), "brg": round(detour.places.bearing(here, q)) % 360, "rwy": 0, "planned": True})
            out = detour.with_own([*own, *([home] if home and home["icao"] != alt else [])], out)
            return [{k: v for k, v in x.items() if k != "at"} for x in out]
        at = p.get("dest_pos") if near_destination and p.get("dest_pos") else here
        try:
            if self.finder:
                out = self.finder(at, p.get("span", 35), {p.get("dest")} if near_destination else set(), here) if at else []
            else:
                out = alternates(self.db, *at, p.get("span", 35), exclude={p.get("dest")} if near_destination else (), here=here) if at else []
        except sqlite3.Error:
            out = []
        alt = p.get("alt")
        if alt and p.get("alt_pos") and here and alt != p.get("dest"):         # the alternate of the flight plan first
            fx, fy = geo.Frame(*here).xy(*p["alt_pos"])
            out = detour.with_own([{"icao": alt, "name": "Alternate in your flight plan", "nm": round(math.hypot(fx, fy) / 1852), "brg": round(math.degrees(math.atan2(fx, fy)) % 360),
                    "rwy": 0, "planned": True}], out)
        return out

    def outside(self, closed, divert=True):
        """(the best airports outside the closed area, the fix that leads out of it or None, the heading if there is none). divert: towards the first of these airports, else on towards the destination,
        if that is open. Kept for a minute, as the library takes a moment."""
        here, p, geo_ = (self.ac["lat"], self.ac["lon"]), self.plan or {}, detour.places
        old = self.found_out.get(divert)
        if old and time.time() - old[0] < 60.0 and firs.nm(here, old[1]) < 12.0:
            return old[2]
        ports = detour.airports(self.db, closed, here, p.get("span") or 35, {p.get("dest")}, self.finder)
        dest = tuple(p["dest_pos"]) if p.get("dest_pos") else None
        to = dest if dest and not divert and not closed.closed(dest) else ports[0]["at"] if ports else geo_.ahead(closed.at, geo_.bearing(closed.at, here), closed.radius + 200.0)
        got = ports, detour.fix(self.db, closed, here, to, self.fixes()), detour.way_out(closed, here, to)
        self.found_out[divert] = time.time(), here, got
        logging.getLogger("events").info("out of the closed area: %s, %s", [x["icao"] for x in ports], got[1]["ident"] if got[1] else f"heading {got[2]}")
        return got

    def way_back(self, closed):
        """The airport of departure, as long as the pilot is not past the middle of the flight, and it is open (user, 2026-12-29)."""
        p = self.plan or {}
        if not p.get("origin") or not p.get("origin_pos") or not p.get("dest_pos") or p["origin"] == p.get("dest"):
            return None
        here, home, dest = (self.ac["lat"], self.ac["lon"]), tuple(p["origin_pos"]), tuple(p["dest_pos"])
        flown = firs.nm(home, here)
        if flown > firs.nm(here, dest) or closed.closed(home):
            return None
        return {"icao": p["origin"], "name": "Where you came from", "nm": round(flown), "brg": round(detour.places.bearing(here, home)) % 360, "rwy": 0, "planned": True}

    def guide(self, divert):
        """{turnout} and {offer}: where the controller sends the pilot, and which airports he offers."""
        closed = missiles.area(self.ac) if self.ac and self.ac.get("lat") is not None else None
        if not closed:
            return {"turnout": "Remain clear of the restricted area.", "offer": "Stand by for diversion options." if divert else ""}
        ports, fix, heading = self.outside(closed, divert)
        hdg = self.ac.get("hdg") or 0.0
        way = f"{detour.turn(hdg, fix['brg'])}, direct {fix['ident']}, {fix['nm']} miles. That takes you out of the area." if fix else f"{detour.turn(hdg, heading)}, heading {heading:03d}. That's the shortest way out."
        names = [f"{x['icao']}, {x['nm']} miles from you" for x in ports[:2]]
        out = {"turnout": way, "offer": f"One option outside the area is {names[0]}" + (f", or there's {names[1]}." if names[1:] else ".") if names else "I'll look for an airport for you."}
        home = self.way_back(closed)
        if home and home["icao"] not in [x["icao"] for x in ports[:2]]:
            out["offer"] += f" You're not halfway yet, so you could also go back to {home['icao']}, {home['nm']:,} miles."
        return out

    # ------------------------------------------------ the conversation
    def cuffs(self, a):
        """Do the police put handcuffs on? Only on those who hurt or threaten somebody, or when it got out of hand."""
        if a.get("tree") in ("protected_witness", "watch_theft"):
            return bool(a.get("tied")) and a["tree"] != "protected_witness"
        return a["off"]["who"] == "police" and (a["cat"] == "unr" and max(a["sev"], a["worst"]) == 3 or bool(a.get("tied")) or bool(ROUGH.search(a["title"] + " " + a["text"])))

    def answers(self):
        """What can be answered now: [(number, label)]."""
        a = self.s["active"]
        if not a or a["wait"] or a["end"]:
            return []
        ask = self.trees[a["tree"]][a["node"]]["ask"]
        ask = [(i, q) for i, q in enumerate(ask) if self.fits_flight(q) and not (a["off"].get("carry") and WALKS.match(q["label"]))]
        if a["tree"] in ("strike_one", "strike_shut") and not (self.plan or {}).get("alt"):
            ask = [(i, q) for i, q in ask if q["to"][0][0] != "alternate"]
        if a["tree"] == "ramp_contact" and a.get("whole_checked"):
            ask = [(i, q) for i, q in ask if q["to"][0][0] != "rest"]
        if a["tree"] == "dronehit" and not a.get("fragment"):
            ask = [(i, q) for i, q in ask if q["to"][0][0] != "police"]
        if a["tree"] == "falling" and a["id"] == "haz-satellite-breaks-up":
            ask = [(i, q) for i, q in ask if q["to"][0][0] != "wish"]
        if a["tree"] == "launch" and self.last in "ip":
            ask = [(i, q) for i, q in ask if q["to"][0][0] != "tell"]
        fit = [(i, self.fill(q["label"], a["words"])) for i, q in ask if self.last in q["ph"]]
        return fit[:5] or [(i, self.fill(q["label"], a["words"])) for i, q in ask][:5]

    def node(self):
        a = self.s["active"]
        return self.trees[a["tree"]][a["node"]]

    def patience(self):
        return PATIENT if "patient" in self.node()["flags"] else PATIENCE[self.s["active"]["sev"]]

    @staticmethod
    def opener(q):
        """The web page that this answer opens, if any. The question stays open: it is answered by the next one."""
        return next((a[6:] for a in q["acts"] if a.startswith("+open:")), None)

    def say(self, by, text, me=False, worse=0):
        a = self.s["active"]
        if "{turnout}" in text or "{offer}" in text:
            a["words"].update(self.guide("{offer}" in text))
        text = self.fill(text, a["words"])
        text = called(self.callsign(a["words"]), text) if by in CONTROL and not me else text
        a["talk"] = (a["talk"] + [{"by": by, "text": text, "me": me, "worse": worse, "time": time.time()}])[-40:]
        if not me and not a["stack"] and CARRIED.search(text):
            self.carry(a)

    @staticmethod
    def carry(a):
        """From now on they leave on a stretcher."""
        if a["off"]["who"] == "medic" and a["off"]["how"] != "ground" and a["tree"] != "birth":
            a["off"].update(how="stretcher", carry=True)

    def answer(self, i, by="You"):
        a = self.s["active"]
        if not a or i not in [k for k, _ in self.answers()]:
            return False
        q = self.node()["ask"][i]
        if self.opener(q):
            self.opens.append(self.opener(q))
            a["left"], self.unseen = self.patience(), False
            self.save()
            return True
        self.say(by, self.phrase(q["label"], a["words"], self.to_control(q)), True)
        if not a["stack"]:
            if re.match(r"(Land as soon|Divert|The nearest suitable|Accept, and divert|Full emergency)", q["label"]):
                a["course"], a["still"] = "land", 0.0
            elif re.match(r"(Keep going|Continue|Hold|Let them rest)", q["label"]):
                a["course"] = "continue"
        if not a["stack"]:
            a["risk"] = None                        # whoever decides again takes no risk any more
        self.carry_out(a, q, q["acts"], by)
        if re.search(r"(?i)restrain|handcuff|tie (them|him|her)|cuffs", q["label"]):
            a["tied"] = True
        if a["off"]["who"] == "medic" and WALKS.match(q["label"]):
            a["off"]["how"] = "walk"
        elif a["off"]["who"] == "medic" and "stretcher" in q["label"].lower():
            a["off"]["how"] = "stretcher"
        self.unseen = False
        self.go(q["to"])
        self.save()
        return True

    def by_itself(self, dt):
        """Whoever is needed on the ground comes at once, before the pilot has said a word (user, 2026-12-28: "Most of them should just trigger without the user's acknowledgement"): what the first answer that calls somebody would call.
        His answers still decide how it goes on, and an evacuation, a diversion or a tug stays his decision."""
        a = self.s["active"]
        if not self.selfstart or not a or a["end"] or a["stack"] or a["wait"] or a["cat"] == "fol" or a.get("auto") is not None or a["node"] != "start" or not self.ac_ground() or a["age"] < SELFSTART or (self.ac or {}).get("gs", 0.0) > 15.0:
            return
        a["auto"] = []
        for i, _ in self.answers():
            q = self.node()["ask"][i]
            if a.get("wanted") and not a["show"]:             # it is about something that could not be shown: nobody drives to an empty place
                return
            acts = [x for x in q["acts"] if x.startswith(("+call", "+inspect")) or x in ("+bag", "+tugfire", "+tugfail")]
            if acts and "+evac" not in q["acts"]:
                self.carry_out(a, q, acts, "nobody")
                a["auto"] = [x.split(":")[0] for x in acts]
                self.save()
                return

    def callsign(self, w=None):
        return (w or {}).get("callsign") or (self.plan or {}).get("callsign") or ""

    def phrase(self, label, w, radio=False):
        """What the pilot says when he picks this answer: never the title on the button (user, 2026-12-29). radio: to a controller."""
        text = self.rng.choice(PHRASES.get(label) or (label if label[-1:] in ".!?" else label + ".",))
        me = self.callsign(w)
        if me and KEPT.search(text):
            text = text.replace("{me}", me)
        else:
            radio = radio or "{me}" in text
            text = re.sub(r"\{me\}, (\w)", lambda m: m[1].upper(), text).replace("{me}", "our flight")
        text = self.fill(text.replace("{pos}", self.sight or "ahead of us"), w)
        text = text[:1].upper() + text[1:]
        return signed(text, me) if radio else text

    def to_control(self, q):
        """Does this answer go to a controller? The one who replies is the one who was spoken to."""
        a = self.s["active"]
        tree = self.trees[a["tree"]]
        return any((tree.get(k) or {}).get("by") in CONTROL for k, _ in q["to"])

    def carry_out(self, a, q, acts, by):
        """What an answer sets going."""
        for act in acts:
            kind = act.split(":")[0]
            if kind in (a.get("auto") or ()) and kind != "+call":           # it is going on already, or it is over: the story only waits for it
                if kind == "+inspect" and not a.get("inspect"):
                    a["inspect"] = "was"
                elif kind == "+bag" and not a.get("bag"):
                    a["bag"] = "was"
                continue
            if act.startswith("+risk:"):
                a["risk"] = act[6:] if by == "You" else None            # nobody else takes one for the pilot
            elif act.startswith("+later:"):
                self.remember(act[7:], a)
            elif act.startswith("+course:"):
                a["course"] = act[8:]
            elif act == "+board":
                a["board"] = "asked"                # see run.py: they go in as soon as the aircraft stands
            elif act.startswith("+inspect"):        # engineers and airport ops look at it: at what the answer names, or at what the story is about
                a["inspect"] = (act[9:].replace(",", " ") or "story").replace("story", survey.guess(a["title"] + " " + a["text"]))
                if a["tree"] == "ramp_contact":
                    a["whole_checked"] = act == "+inspect:all"
                    a["inspect"] = a["point"] + (" all" if a["whole_checked"] else "")
                if a["tree"] == "dronehit" and act == "+inspect":
                    point = a["impact_point"]
                    a["inspect"] = "wing " + a["words"]["side"] if point == "wing" else point
            elif act == "+tug":
                self.pull = True
            elif act == "+newtug":
                self.newtug = True
            elif act in ("+tugfire", "+tugfail"):
                self.blaze = "fire" if act == "+tugfire" else "break"
            elif act == "+towback":
                self.back, self.towed = True, None
            elif act == "+bag":                     # a bag has to come out of the hold: see run.py
                a["bag"], a["words"]["bags"] = "asked", self.rng.randint(14, 58)
            elif act == "+alt" and not self.ac_ground():
                a["alternates"] = a["alternates"] or self.where(a["cat"] == "dst")
            elif act.startswith("+call") or act == "+evac":
                if act == "+evac":
                    a["units"] = {"crash": 2, "engine": 1, "ambulance": 2, "bus": 2}
                    if "rope" not in q["label"].lower():        # from the cockpit window: no slides
                        side = a.get("sided") or ("other side" in q["label"].lower() and (a.get("words") or {}).get("side"))
                        a["evac"] = {"left": "right", "right": "left"}.get(side, "auto") if "all doors" not in q["label"].lower() else "both"       # away from the trouble
                        if "rear doors" in q["label"].lower():      # an engine cannot be shut down
                            a["evac"] = "rear " + a["evac"]            # and on the side of the engines that did stop
                elif ":" in act:
                    a["units"] = {k: int(v) for k, v in (p.split("=") for p in act.split(":")[1].split(","))}
                if a["tree"] == "watch_theft":
                    a["units"]["police"] = 2 if a["words"]["n"] > 2 else 1
                if a["tree"] in ("crew_patients", "meal_patients") and "ambulance" in a["units"]:
                    a["units"]["ambulance"] = min(a["words"]["n"], a["units"]["ambulance"])
                if a["units"].get("police"):
                    a["police_requested"] = True
                    if a["tree"] in ("watch_theft", "protected_witness", "mini_drone") or a["id"] in ('unr-refuses-to-leave', 'unr-passenger-refuses-to-disembark', 'sec-changed-their-mind'):
                        n = a["words"]["n"] if a["tree"] == "watch_theft" else 1
                        a["off"] = dict(who="police", count=n, remaining=n, total=n, how="walk")
                a["units"] = with_ops(a["units"])
                if a["units"]:
                    self.wish.append(dict(a["units"]))

    def ac_ground(self):
        return bool((self.ac or {}).get("ground", True))

    def lean(self, a, node, w):
        """How likely a turn is: things that go badly tend to go on going badly, and every event has its own luck."""
        c = a["mood"] + 0.5 * (a["turns"][1] - a["turns"][0])
        hard = max(a["sev"], a["worst"]) - 2 + (a["trend"] == "worse") - (a["trend"] == "better")         # what a doctor advises follows how serious it is
        w *= 3.0 ** (hard if "grave" in node["flags"] else -hard if "mild" in node["flags"] else 0)
        return w * 1.35 ** (c if "worse" in node["flags"] else -c if "better" in node["flags"] else 0)

    def go(self, to):
        a = self.s["active"]
        t = self.trees[a["tree"]]
        if a["off"].get("carry"):               # somebody who fainted does not walk off on their own later
            to = [(k, w) for k, w in to if "alone" not in t[k]["flags"]] or to
        names = [k for k, _ in to]
        if a["tree"] == "ramp_contact" and "skin" in names and not a["point"].startswith("sill"):
            to = [(k, weight) for k, weight in to if k != "skin"]
        if a["tree"] == "dronehit" and "okay" in names and (a["impact_point"] == "engine" or "bad" in a["path"]):
            to = [("grounded", 1)]
        if a["id"] == "haz-drones-over-your-runway" and "clear" in names and "late" in names:
            # Await the simulated runway check. A missing visual actor is never an all-clear.
            to = [("clear", 1)]
        if a["tree"] == "f_patient" and "good" in names:
            outcome = a["outcome"]
            to = [(outcome if outcome in names else "politely", 1)]
        if a.get("show") and a["tree"] == "goround" and "clear" in names:       # whether it is off the runway in time is seen, not thrown
            to = [("clear", 1)]
        elif a.get("luck") is not None and not a["stack"] and LUCK.get((a["tree"], a["node"])) in names:
            to = [(k, w) for k, w in to if (k == LUCK[a["tree"], a["node"]]) == bool(a["luck"])]
            a["luck"] = None
        name = self.rng.choices([k for k, _ in to], [self.lean(a, t[k], w) for k, w in to])[0]
        a["node"] = name
        if not a["stack"]:
            a["path"].append(name)
        w = t[name]["when"]
        if name == "clear" and a["id"] == "haz-drones-over-your-runway":
            a["wait"] = {"for":"time", "left":max(0.1, a["drone_check"] - a["age"])}
        elif w == "0":
            self.arrive()
        elif w in "dlp":
            a["wait"] = {"for": w}
        elif w in ("t", "e"):                   # until the tug has brought the aircraft back; until the fire at the tug is out
            a["wait"] = {"for": w, "left": self.rng.uniform(420, 660) if w == "t" else self.rng.uniform(150, 260)}
        elif w == "w":                          # until the other aircraft is out of the way
            a["wait"] = {"for": w, "left": self.rng.uniform(120, 260)}
        elif w[0] == "v":
            a["wait"] = {"for": "v", "left": 150.0, "else": w[2:]}
        elif w[0] in "zo":                      # until the circle is behind them (or they fly into it), or until they are out of the region
            a["wait"] = {"for": w[0], "else": w[2:], "left": 60.0, "long": 0.0}
        elif w in "bi":
            a["wait"] = {"for": w, "left": self.rng.uniform(150, 300), "long": 0.0}
        elif w == "k":                          # until the bag is found
            a["wait"] = {"for": w, "left": self.rng.uniform(240, 660), "long": 0.0}
        elif w in "ru":                         # until the time that was given, or until airport ops are off the runway
            a["wait"] = {"for": w, "left": max(20.0, a.get("until", 300.0) - a["age"]), "long": 0.0}
        else:
            lo, hi = w.split("-")
            a["wait"] = {"for": "time", "left": 60 * self.rng.uniform(float(lo), float(hi))}
            if self.fly and a.get("jets") is None and a["tree"] in ("radio", "intercept") and not self.ac_ground() and self.shows(t[name]):
                a["jets"] = a["tree"] == "intercept" or self.rng.random() < 0.8
                if a["jets"]:
                    self.order_jets(a, a["wait"]["left"] - 40.0, look=True)        # they are beside the cockpit when somebody speaks of them

    # ------------------------------------------------ fighter jets
    @staticmethod
    def shows(node):
        """Is a jet beside the aircraft when this is said?"""
        return node["by"] == "Fighter pilot" or any("fighter next to us" in x for x in node["text"])

    def order_jets(self, a, seconds, look=False, beside=False):
        """Picked up by run.py. seconds: until they are there; look: one of them comes to the cockpit at once, and stays there until it was answered."""
        a["jets"] = True
        self.scramble = {"many": 1 if a["tree"] == "intercept" else self.rng.choice((1, 2, 2)), "seconds": max(0.0, seconds), "look": look, "beside": beside}

    def escorted(self, a):
        """A threat on board that ATC knows about: now and then somebody comes along. Decided once."""
        if a.get("jets") is None and self.fly and a["cat"] == "sec" and a["tree"] in ("threat", "object") and a["wait"] and not a["stack"] and a["age"] > 20 and not self.ac_ground() and a["course"] == "land":
            a["jets"] = self.rng.random() < (0.75 if max(a["sev"], a["worst"]) == 3 else 0.45)
            if a["jets"]:
                self.order_jets(a, self.rng.uniform(100, 220))
                if self.surprise:               # they are simply there, see jet_talk
                    return
                self.say("ATC", self.rng.choice(JETS["coming"][1]))
                self.sound, self.unseen = "message", True

    def jet_talk(self, a):
        """What they do is told, between two questions."""
        if not self.tell or a["stack"] or not (a["wait"] or a["end"]):
            return
        kind = self.tell.pop(0)
        if a.get("jets") and kind in JETS and not (a["tree"] == "intercept" and kind != "left"):
            by, texts = ("First officer", MUTE[kind]) if a["tree"] == "radio" else JETS[kind]
            self.say(by, self.rng.choice(texts))
            self.unseen = True

    def step_talk(self, a):
        """What the passenger on the apron does, and the pilot who goes on although he should have stopped."""
        if a["tree"] == "stoppush" and self.plan.get("push") and a["age"] > 9 and not a.get("shouted") and not a["end"]:
            a["shouted"] = True
            self.say("Ramp control", self.rng.choice(("Stop, I said! You're still moving. Brakes, please, now!", "You're still rolling back! Please stop, there's somebody behind you!")))
            self.unseen, self.sound = True, "urgent"
        while self.steps:
            k = self.steps.pop(0)
            if a["tree"] in ("tarmac", "launch", "missiles", "missiletest") and not a["end"] and k in WALK:
                if k in ("liftoff", "allclear", "splashed"):
                    a["scene_update"] = k
                by, texts = WALK[k]
                self.say(by, self.rng.choice(texts))
                self.unseen, self.sound = True, "urgent" if k in ("near_on", "flees") else "chime"
                self.save()

    def turn(self, a, bad):
        """The condition changes: bad > 0 worse, < 0 better."""
        if bad > 0:
            a["sev"], a["trend"] = min(3, a["sev"] + 1), "worse"
            a["turns"][1] += 1
            a["worst"] = max(a["worst"], a["sev"])
            if a["off"]["who"] == "medic" and a["off"]["how"] != "ground":
                a["off"]["how"] = "stretcher"
            if a["sev"] == 3:
                self.carry(a)
        elif bad < 0:
            a["sev"], a["trend"] = max(1, a["sev"] - 1), "better"
            a["turns"][0] += 1

    def apt(self, texts):
        """Those that go with this story and with where the aircraft is: what names the thing that burns, if there is one."""
        texts = [t for t in texts if self.last in ONLY.get(t if isinstance(t, str) else t[1], self.last)] or texts
        named = [t for t in texts if "{thing}" in (t if isinstance(t, str) else t[1])]
        return named if named and "thing" in self.s["active"]["words"] else [t for t in texts if t not in named]

    def arrive(self):
        """The next line is spoken."""
        a = self.s["active"]
        n = self.trees[a["tree"]][a["node"]]
        a["wait"], a["hurried"], a["quiet"], a["ping"] = None, False, 0.0, None
        node, tree = a["node"], a["tree"]
        if tree == "strike_shut":
            self.closure_times(a)
        if tree == "beached" and node == "continue":
            a["words"]["landing"] = self.landing_message(a)
        if tree == "drones":
            if node == "clear":
                a["drones"] = 0
            a["words"]["drone_count"] = f'{a["drones"]} of the original three are still overhead.'
        if tree in ("crew_patients","two_patients") and node in ("first","second"):
            a["patients"][int(node == "second")]["checked"] = True
        if (tree in ("meal_patients","crew_patients","pilot_meals") and node in ("single","pair")) or (tree == "mini_drone" and node == "medic"):
            selected = 2 if node == "pair" else 1
            a["off"] = dict(who="medic", count=selected, remaining=selected, total=selected, how="walk")
        if (tree, node) in (("apron_spill","ignition"),("mini_drone","battery")):
            a["burns"] = True
        if tree == "stairs_fall" and node in ("top","mid","foot","apron"):
            a["off"]["location"] = node
        bad = 1 if "worse" in n["flags"] else -1 if "better" in n["flags"] else 0
        texts = self.apt(n["text"])
        if a.get("jets") is not None:               # they are there, or they are not: nobody says anything else
            texts = [x for x in texts if ("fighter next to us" in x) == bool(a["jets"] and self.company)] or texts
        if a["id"] in ('haz-workers-still-on-your-runway', 'haz-roller-on-your-runway') and a["node"] == "clear":
            texts = ["The workers and equipment are clear of the runway. Cleared to land."]
        if tree == "balloon_field" and node in ("runway", "watch") and a.get("restricted"):
            texts = ["Hold position. Tower has suspended departures and arrivals due to the balloons."]
        if tree == "darkwait" and node == "clear" and not a.get("lights_restored"):
            texts = ["Hold position. Await confirmation of the lighting check from Tower."]
        if tree == "darkfinal" and node == "assess":
            runway = (self.plan or {}).get("landing_runway")
            if runway and (self.plan or {}).get("final") and not self.ac_ground() and (self.ac or {}).get("vs", 0) <= 0:
                texts = [self.landing_message(a)]
        if tree == "goround" and node == "clear" and a["id"] in FINAL_CONFLICTS:
            texts = [self.landing_message(a)]
        if tree == "goround" and node == "around" and a["id"] in FINAL_CONFLICTS:
            texts = ["Thank you. Go-around observed. Expect further instructions."]
        self.say(n["by"], self.rng.choice(texts), worse=0 if a["stack"] else bad)
        if not a["stack"] and a["tree"][:2] != "f_":
            self.turn(a, bad)
        a["left"] = self.patience()
        a["hurt"] += "hurt" in n["flags"]
        if "alone" in n["flags"]:                   # nobody has to fetch them
            a["off"] = {"who": "", "count": 0, "how": "walk"}
        if "end" in n["flags"]:
            if a["stack"]:                          # the other conversation is over: back to the story
                a["tree"], a["node"], a["wait"] = a["stack"].pop()
            else:
                self.finish()
        elif n["next"]:
            self.go(n["next"])

    # ------------------------------------------------ news, other callers, and what comes back later
    def can_ask(self):
        a = self.s["active"]
        return bool(a and not a["end"] and not a["stack"] and a["ping"] is None and a["quiet"] > 40 and a["asked_news"] < 8 and self.extra[a["tree"]]["same"])

    def can_skip(self):
        """Can the pilot have the next answer now ("Next response", user, 2026-12-26)? None: nobody is awaited. False: it waits for something that really happens: the landing, a tug that pulls, a fire that burns."""
        a = self.s["active"]
        w = a and not a["end"] and a["wait"]
        if not w:
            return None
        if (a["show"] and a["tree"] in ("balloon_field", "darkfinal", "darkwait")) or (a["tree"] == "ramp_contact" and self.looked == "busy"):
            return False
        if a["id"] == "haz-drones-over-your-runway" and a["node"] == "clear" and a["age"] < a["drone_check"]:
            return False
        busy = {"r": self.swept == "busy", "w": self.actor in ("coming", "there", "leaving"), "t": self.towed == "busy", "e": self.burning == "busy"}
        return w["for"] in ("time", "v", "u", "b", "i", "k") or w["for"] in busy and not busy[w["for"]]

    def skip(self):
        """The next answer, without the waiting. Whoever is outside goes on with his work."""
        if not self.can_skip():
            return False
        a = self.s["active"]
        w = a["wait"]
        if w["for"] == "v":
            a["node"] = w["else"]
        elif w["for"] == "b":
            self.aboard = None
        elif w["for"] == "i":
            self.looked = None
        elif w["for"] == "k":
            self.bagged = None
        self.arrive()
        self.unseen, self.sound = False, "chime"
        self.save()
        return True

    def ask_news(self):
        """The pilot wants to know more: somebody goes and looks, which takes a moment."""
        if not self.can_ask():
            return False
        a = self.s["active"]
        a["ping"], a["quiet"] = self.rng.uniform(12, 40), 0.0
        a["asked_news"] += 1
        self.say("You", self.rng.choice(["Any news?", "How does it look now?", "Give me an update, please.", "Tell me more about it."]), True)
        self.unseen = False
        self.save()
        return True

    def update(self):
        """Better, worse or the same; never the same words twice if there are others."""
        a = self.s["active"]
        ex = self.extra[a["tree"]]
        special = None
        if not a["stack"] and a.get("scene_update"):
            special = {"liftoff":"Lift-off confirmed. The countdown is complete.",
                       "allclear":"Interceptions complete. Await separate confirmation of any reopening.",
                       "splashed":"Splashdown confirmed. Await confirmation that restrictions have been lifted."}[a["scene_update"]]
        elif not a["stack"] and a.get("drones"):
            if a["drones"] > 1 and self.rng.random() < 0.5:
                a["drones"] -= 1
            special = {1:"One drone remains.", 2:"Two of the three drones remain.", 3:"All three drones are still reported."}[a["drones"]]
        elif a["tree"] == "crosswait":
            special = "Hold position. We're monitoring the crossing." if self.actor in ("there", "coming", "leaving") else "Stand by for tower instructions."
        elif a["tree"] == "goround" and a["id"] in FINAL_CONFLICTS:
            special = "We're monitoring the approach. Stand by for an update."
        if special:
            self.say(a["from"], special)
            a.update(quiet=0.0, ping=None, news=self.rng.uniform(*NEWS[a["sev"]]))
            return
        if ex["settled"] & set(a["path"]) or self.ac_ground() and a["place"] in AIR:       # what was reported from the air is over
            text = self.rng.choice([x for x in QUIET if x not in a["used"][-3:]])
            a["used"].append(text)
            a.update(trend="same", quiet=0.0, ping=None, news=2 * self.rng.uniform(*NEWS[a["sev"]]))
            self.say(a["from"], text)
            return
        b, s, w = ODDS[a["sev"]]
        c = 1.5 ** (a["mood"] + 0.3 * (a["turns"][1] - a["turns"][0]))
        kind = self.rng.choices(["better", "same", "worse"], [b / c, s, w * c])[0]
        if kind == "worse" and ex["crisis"] and not a["crisis"] and a["sev"] == 3 and a["wait"] and a["wait"]["for"] in "dl" and not self.ac_ground() \
                and ex["crisis"] not in a["path"]:
            a["crisis"], a["node"] = True, ex["crisis"]         # it cannot wait until then: a new decision
            a["path"].append(ex["crisis"])
            self.arrive()
            return
        def new(kind):
            return [x for x in self.apt(ex[kind]) if x[1] not in a["used"]] or [x for x in ex[kind] if "{thing}" not in x[1] and x[1] not in a["used"]]
        fresh = new(kind)
        if not fresh and kind != "same":
            kind, fresh = "same", new("same")
        by, text = self.rng.choice(fresh or self.apt(ex["same"]))
        a["used"].append(text)
        self.say(by, text, worse={"better": -1, "same": 0, "worse": 1}[kind])
        self.turn(a, {"better": -1, "same": 0, "worse": 1}[kind])
        if kind == "same":
            a["trend"] = "same"
        a["quiet"], a["ping"], a["news"] = 0.0, None, self.rng.uniform(*NEWS[a["sev"]])

    def fits(self, ex, a, ph):
        if ex is self.extra.get("f_patient") and not a.get("handed"):
            return False
        if ex is self.extra.get("f_police") and (not a.get("police_requested") or a["tree"] == "protected_witness"):
            return False
        if ex is self.extra.get("f_engineer") and not a.get("inspect"):
            return False
        if ex is self.extra.get("f_bill") and not a["words"].get("damage"):
            return False
        if ex is self.extra.get("f_whydivert") and not a.get("original_pos") and not a.get("original_dest"):
            return False
        marks = {a["course"], "called" if a["asked"] else "", "hurt" if a["hurt"] else "", "serious" if a["worst"] == 3 else "",
                 "worse" if a["turns"][1] > a["turns"][0] else "better" if a["turns"][0] > a["turns"][1] else "", "still" if a["still"] > 480 else "",
                 "sea" if (self.ac or {}).get("sea") else ""}
        return (a["cat"] in ex["cats"] or ex is self.extra.get("f_bill") and a["cat"] == "crw") and (not ph or ph in ex["ph"]) and ex["needs"] <= marks

    def talk_fits(self, k):
        return not (self.cargo and k in PAX_TALK)

    def aside(self, a, ph):
        """Somebody else calls while the story waits. The story goes on afterwards where it was."""
        pool = [] if a["worst"] < 2 else [k for k, ex in self.extra.items() if ex["role"] == "aside" and k not in a["used"] and self.talk_fits(k) and self.fits(ex, a, ph)]
        if a["worst"] == 3:
            pool = [k for k in pool if k not in ("x_connect", "x_media")]       # tight connections and the press can wait
        if not pool:
            return False
        k = "x_stillup" if "x_stillup" in pool else self.rng.choice(pool)
        a["used"].append(k)
        a["asides"] += 1
        a["stack"].append([a["tree"], a["node"], a["wait"]])
        a["tree"] = k
        self.go([("open", 1)])
        return True

    def remember(self, tree, a, soon=None):
        """Something will come back, at the next place where it fits."""
        s, ex = self.s, self.extra[tree]
        if any(x["tree"] == tree and x["n"] == a["n"] for x in s["later"]):
            return
        s["later"].append({"tree": tree, "n": a["n"], "left": self.rng.uniform(*ex["delay"]), "flown": self.phase.flown, "dest": a.get("original_pos") or (self.plan or {}).get("dest_pos"), "original_dest": a.get("original_dest"),
                           "words": {**a["words"], "what": a["words"].get("what", a["title"])}})

    def scene(self, now):
        """now: who can be seen around the aircraft during an evacuation (tv, boats, heli, out). Each wants a word once, and not any more when they have left."""
        s = self.s
        s["later"] = [x for x in s["later"] if x.get("scene") in (None, *now)]
        if not now:
            self.met = set()
        for k, ex in self.extra.items():
            if ex["role"] == "scene" and k not in self.met and ex["needs"] <= now and self.talk_fits(k):
                self.met.add(k)
                s["later"].append({"tree": k, "n": None, "left": self.rng.uniform(*ex["delay"]), "flown": self.phase.flown, "dest": None, "scene": min(ex["needs"]), "words": {"what": "The evacuation"}})

    def consequences(self, a):
        """At the end of a story: who will want to talk about it?"""
        if a["cat"] == "fol" or len(self.s["later"]) > 3 or a["tree"] in REPORTS or a["tree"] in ("seen", "burnt", "chat", "late", "notice", "notam"):         # nobody writes a letter about that
            return
        pool = [k for k, ex in self.extra.items() if ex["role"] == "after" and k not in ("f_call", "f_report", "f_lucky", "f_whygo", "f_landed", "f_ride") and self.talk_fits(k) and self.fits(ex, a, None)]
        want = self.rng.choices([0, 1, 2], {1: (0.85, 0.15, 0), 2: (0.35, 0.5, 0.15), 3: (0.1, 0.5, 0.4)}[a["worst"]])[0]
        for k in self.rng.sample(pool, min(want, len(pool))):
            self.remember(k, a)

    def gamble(self, a):
        """The pilot has taken a risk (user, 2026-12-26). The dice fall now, and nobody is told how: it comes back later in this flight, or somebody congratulates him after it, or nothing is ever heard of it."""
        if self.rng.random() * 100 < self.extra[a["risk"]]["chance"]:
            self.remember(a["risk"], a)
        elif self.rng.random() < 0.6:
            self.remember("f_lucky", a)

    def hidden(self, x):
        """Nobody may know that this one is waiting: it would tell how the dice have fallen."""
        return x["tree"] == "f_lucky" or self.extra.get(x["tree"], {}).get("role") == "risk"

    def goes_wrong(self, x, ex):
        """It was not over after all: the same seat, the same engine, the same thing."""
        w = {k: v for k, v in x["words"].items() if k != "what"}
        texts = [t for t in ex["text"] if ("{thing}" in t) == ("thing" in w)] or ex["text"]
        by = "First officer" if self.cargo and ex["by"] in ("Cabin crew", "Purser") else ex["by"]
        self.fire({"id": x["tree"], "cat": ex["cat"], "ph": ex["ph"], "sev": ex["sev"], "title": ex["title"], "text": self.fill(self.rng.choice(texts), x["words"]), "tree": ex["into"], "by": by}, w)
        if self.rng.random() < 0.7:
            self.remember("f_whygo", {"n": self.s["active"]["n"], "words": x["words"], "title": ex["title"]})
        self.save()

    def come_back(self, x):
        ex = self.extra[x["tree"]]
        if ex["role"] == "risk":
            return self.goes_wrong(x, ex)
        if x["tree"] == "f_whydivert" and not (x.get("dest") and self.ac):
            current = (self.plan or {}).get("dest")
            if not current or not x.get("original_dest") or current == x["original_dest"]:
                return
        if x.get("dest") and self.ac and x["tree"] in ("f_whydivert", "f_whycontinue"):         # did it really go that way?
            there = math.hypot(*geo.Frame(*x["dest"]).xy(self.ac["lat"], self.ac["lon"])) < 12000
            if there == (x["tree"] == "f_whydivert"):
                return
        self.fire({"id": x["tree"], "cat": "fol", "ph": "".join(PHASES), "sev": ex["sev"], "title": ex["title"], "text": ex["text"], "tree": x["tree"], "by": ex.get("by")}, x["words"])

    def no_more(self):
        """The pilot does not want to hear about it again."""
        self.s["later"] = []
        self.save()

    def finish(self, why=None):
        """The story is over: a short report, and it stays on the card until it is closed."""
        a = self.s["active"]
        first = not a["end"]
        bad = sum(t["worse"] for t in a["talk"])
        mine = sum(t["me"] and t["by"] == "You" for t in a["talk"])
        a["end"] = why or ("It ended well" if bad < 0 else "It ended, with some trouble" if bad else "It is settled")
        a["stack"], a["wait"], a["ping"] = [], None, None
        m = max(1, round(a["age"] / 60))
        a["note"] = (f"{m} minute{'s' if m > 1 else ''}, {mine} decision{'s' if mine != 1 else ''} by you" + (", somebody else was hurt on the way" if a["hurt"] else "")
                     + (", services called" if a["asked"] else "") + ".")
        if first and not why and a.get("risk"):
            self.gamble(a)
        if first:
            self.consequences(a)
            self.keep_calm(a)
        a["done"] = 0.0

    def tower_watch(self, a, dt):
        if a["tree"] == "balloon_field":
            status = getattr(self, "balloon_watch", None) if a.get("show") and self.actor == "there" else None
            if status is None:
                a["clear_time"] = 0
                return
            conflict, escort = status
            if escort and not a.get("escort_seen"):
                a["escort_seen"] = True
                self.say("Tower", "The police helicopter is now tracking the balloons.")
            if conflict:
                a["clear_time"] = 0
                if not a.get("restricted"):
                    self.say("Tower", "Balloons near the runway. Departures and arrivals are temporarily suspended.")
                    a["restricted"] = True
                if a["node"] == "monitor":
                    a["wait"]["left"] = max(a["wait"]["left"], dt + 15)
            else:
                a["clear_time"] = a.get("clear_time", 0) + dt
                if a["node"] == "monitor" and a["clear_time"] >= (10 if a.get("restricted") else 50):
                    self.say("Tower", ("The balloons are clear of the runway. Normal operations are resuming." if a.get("restricted")
                                      else "The balloons are clear of the runway.") + " Stand by for clearance.")
                    self.finish()
        elif a["tree"] == "darkfinal":
            if self.ac_ground():
                self.say("Tower", "Touchdown observed. Monitor Tower during rollout.")
                self.finish()
            elif (self.ac or {}).get("vs", 0) > 500:
                if a["node"] == "assess" and a["wait"]:
                    a["wait"]["left"] = max(a["wait"]["left"], dt + 4)
                a["climb_time"] = a.get("climb_time", 0) + dt
                if a["climb_time"] >= 3:
                    self.say("Tower", "Go-around observed. Expect further instructions.")
                    self.finish()
            else:
                a["climb_time"] = 0
        elif a["tree"] == "balloon_pass" and self.ac_ground():
            self.say("ATC", "Balloon advisory passed to local traffic.")
            self.finish()

    def follow(self, a, dt, ph):
        """Time passes: lines arrive, and the crew decides when the pilot has no time to answer."""
        a["age"] += dt
        there = self.watch_other(a, dt)
        self.watch_tug(a, dt)
        if not a["end"] and not a["stack"] and a["tree"] in ("balloon_field", "darkfinal", "balloon_pass"):
            count = len(a["talk"])
            self.tower_watch(a, dt)
            if len(a["talk"]) != count:
                self.unseen, self.sound = True, "message"
                self.save()
        if a["tree"] == "strike_one" and self.ac_ground() and not a["end"] and a["place"] in AIR:
            self.say("Dispatch", "Arrival recorded. The airborne delay no longer applies.")
            self.finish()
        if a["tree"] == "dronehit" and self.ac_ground() and not a["end"] and a["node"] in ("start","damage","windows","light","bad","trend","report"):
            a["units"] = with_ops({"engineer":1})
            self.wish.append(dict(a["units"]))
            self.go([("down", 1)])
        if a["tree"] in ("beached", "dronehit") and not ph and not self.ac_ground() and ((self.plan or {}).get("final") or 0.0) > 2.5:
            ph = "d"                                                    # told on the approach: the answers come before the last two miles
        if a["id"] == "haz-drones-over-your-runway" and a["tree"] == "goround" and a["age"] < a["drone_check"]:
            there = True
        if a["tree"] in ("goround", "blocked") and not a["end"] and not self.ac_ground():
            ph = ph or "d"                                              # this one is about the final approach
            nm = (self.plan or {}).get("final")
            if a["node"] in ("start", "how", "late", "ordered") and not a["wait"] and (self.ac or {}).get("vs", 0) > 500:              # the pilot does it: that is an answer
                self.answer(0)
            elif a["node"] == "around" and a["wait"] and not self.climbing(a, dt, nm, there):
                pass
            elif a["tree"] == "blocked":                                # nobody can land there
                if nm is not None and nm < SETTLED and a["node"] in ("start", "how") and not a["wait"]:
                    self.go([("ordered", 1)])
                    self.unseen, self.sound = True, "urgent"
                    self.save()
            elif nm is not None and nm < SETTLED and there and a["node"] in ("start", "clear"):          # it still stands there
                a["node"] = "late"
                a["path"].append("late")
                self.arrive()
                self.unseen, self.sound = True, "urgent"
                self.save()
            elif nm is not None and nm < SETTLED:                         # that close to the ground nobody says anything any more
                if a["wait"] and a["node"] in ("clear", "late"):
                    self.arrive()
                elif a["node"] == "start":
                    self.say("Tower", self.landing_message(a))
                    self.finish()
                if a["end"]:
                    self.unseen, self.sound = True, "message"
                    self.save()
        elif a["tree"] in ("goround", "blocked") and not a["end"]:
            told = a["node"] == "late" or a["node"] == "around" and not a.get("climbed") or a["tree"] == "blocked" and a["node"] in ("start", "how", "ordered")
            self.say("Tower", "You're down, and everybody's all right. But the next time, please go around when I ask you to." if told else
                     "Welcome! That was a bit tighter than I like it. Thank you for your help." if a["tree"] == "goround" else "Welcome! That was the long way round. Thank you for your patience.")
            self.finish()
            self.unseen, self.sound = True, "message"
            self.save()
        self.jet_talk(a)
        self.step_talk(a)
        if a["end"]:
            a["done"] = a.get("done", 0.0) + dt
            if self.s["held"] and a["done"] > 25 and not a["off"]["who"]:         # time to read it, then the other one goes on
                return self.close()
            if a["done"] > 1200 and not a["off"]["who"] or a["done"] > 5400:
                self.close()
            return
        self.escorted(a)
        self.by_itself(dt)
        w = a["wait"]
        before = len(a["talk"])
        if a["stack"] and ph and a["stack"][0][2] and a["stack"][0][2]["for"] in "dlp" and ph in {"d": "dip", "l": "ip", "p": "p"}[a["stack"][0][2]["for"]]:
            a["tree"], a["node"], w = a["stack"][0]             # the story itself goes on now: the other caller has to wait
            a["stack"], a["wait"] = [], w
        if a["tree"] in ("ramp_contact", "darkwait", "balloon_field") and ph and ph in AIR:
            self.say(a["from"], "Aircraft airborne. Contact Tower for further instructions." if a["tree"] != "ramp_contact" else "Aircraft departed. Contact maintenance to confirm the inspection status.")
            self.finish()
        elif not set(a["ph"]) & set(AIR) and ph and ph in AIR:            # a gate story must not follow the aircraft into the air
            self.say(a["from"], "We sorted that out on the ground, before departure.")
            self.finish()
        elif a["tree"] == "swept" and ph and ph in "ip" and not a["stack"]:
            self.say(a["from"], "They were off the runway again just before you came in.")
            self.finish()
        elif self.swept == "broken" and a["tree"] == "sweep" and not a["stack"]:
            self.say(a["from"], "The cars have left the runway for you. They'll check the rest of it once you're gone.")
            self.finish()
        elif w and ph:                                                  # nothing new on short final or during the take-off
            ground = ph in "goh" and not self.phase.flown
            a["quiet"] += dt
            if a["course"] == "land" and ph in "cr" and not a["stack"]:
                a["still"] += dt
            if w["for"] in "dlp":
                if ph in {"d": "dip", "l": "ip", "p": "p"}[w["for"]] or ground and (w["for"] != "p" or ph == "g"):
                    self.arrive()
                else:
                    a["news"] -= dt
                    if a["ping"] is not None:
                        a["ping"] -= dt
                    if a["ping"] is not None and a["ping"] <= 0:
                        self.update()
                    elif not a["stack"] and (a["still"] > 480 and "x_stillup" not in a["used"] and self.aside(a, ph)):
                        pass
                    elif a["news"] <= 0 and not a["stack"]:
                        if a["asides"] < 3 and a["quiet"] > 60 and self.rng.random() < 0.45 and self.aside(a, ph):
                            a["news"] = self.rng.uniform(*NEWS[a["sev"]])
                        elif self.extra[a["tree"]]["same"]:
                            self.update()
                        else:
                            a["news"] = 1e9
            elif w["for"] in "zo":
                self.pass_by(a, w, dt, ph)
            elif w["for"] == "v" and (self.ac or {}).get("vs", 0) < -1000:
                self.arrive()
            elif w["for"] in "bi" and (self.aboard if w["for"] == "b" else self.looked):           # really on their way: until they are back outside
                w["long"] += dt
                if (self.aboard if w["for"] == "b" else self.looked) == "done" or w["long"] > 900:
                    if w["for"] == "b":
                        self.aboard = None
                    else:
                        self.looked = None
                    self.arrive()
            elif w["for"] == "k" and self.bagged:                   # until it is found: nobody knows how long that takes
                w["long"] += dt
                if self.bagged == "done" or w["long"] > 1500:
                    self.bagged = None
                    self.arrive()
            elif w["for"] == "r" and self.swept in ("busy", "done"):
                w["long"] += dt
                if self.swept == "done" or w["long"] > 1200:
                    self.arrive()
            else:
                w["left"] -= dt
                if a["ping"] is not None:
                    a["ping"] -= dt
                    if a["ping"] <= 0:
                        self.update()
                if a["wait"] is w and w["left"] <= 0:
                    if w["for"] == "v":
                        a["node"] = w["else"]
                    self.arrive()
        elif not w and ph:
            a["quiet"] += dt
            a["left"] -= 0.0 if self.hold else dt
            if a["ping"] is not None:
                a["ping"] -= dt
                if a["ping"] <= 0:
                    self.update()
                    a["left"] = max(a["left"], 60.0)            # news first, then time to think
            elif a["left"] < PATIENCE[a["sev"]] / 2 and not a["hurried"] and "patient" not in self.node()["flags"]:
                a["hurried"] = True
                said = [t["by"] for t in a["talk"] if not t["me"]]
                self.say(said[-1] if said else a["from"], self.rng.choice(HURRY[1 if a["trend"] == "better" else a["sev"]]))
            elif a["left"] <= 0:
                i = self.answers()
                if i:                                           # the first answer, or after a long wait for the pilot the last one
                    self.answer(i[-1 if "patient" in self.node()["flags"] else 0][0], (a["from"] if a["tree"] == "pilotdown" or "First officer" in a["title"] else "First officer") + " decided")
        if len(a["talk"]) != before:
            self.unseen = True
            self.sound = "urgent" if a["sev"] == 3 and (a["trend"] == "worse" or a["hurried"]) and not a["end"] else "message" if a["tree"][:2] in ("x_", "f_") else "chime"
            self.save()

    def climbing(self, a, dt, nm, there):
        """The pilot said that he goes around. Nobody thanks him before he does (user, 2026-12-27)."""
        vs = (self.ac or {}).get("vs", 0)
        if a["id"] in FINAL_CONFLICTS and not a.get("climbed") and vs <= 300:
            # Missing approach data alone does not confirm a climb or authorise a landing.
            a["wait"]["left"] = max(a["wait"]["left"], dt + 5.0)
            a["unconfirmed"] = a.get("unconfirmed", 0.0) + dt
            if a["unconfirmed"] >= 120:
                self.say("Tower", "Unable to confirm the go-around. Contact Tower for further instructions.")
                self.finish()
                self.unseen, self.sound = True, "urgent"
                self.save()
            elif not a.get("intentions") and (a["unconfirmed"] >= 15 or nm is not None and nm < SETTLED + 0.2):
                self.say("Tower", "Go-around acknowledged. Confirm your intentions.")
                a["intentions"] = True
                self.unseen, self.sound = True, "urgent"
                self.save()
            return False
        if a.get("climbed") or vs > 300 or nm is None or (a["id"] not in FINAL_CONFLICTS and a.get("asked_again", 0) > 1 and a.get("sinks", 0.0) > 300.0):           # and nobody waits for ever
            a["climbed"] = True
            return True
        w = a["wait"]
        w["left"], a["sinks"] = max(w["left"], dt + 5.0), a.get("sinks", 0.0) + dt
        if a["tree"] == "goround" and not there and nm < SETTLED + 0.2:           # and by now nothing is in the way any more
            self.say("Tower", "I see you're still coming in. That's fine, the runway's free now. Cleared to land.")
            a["wait"] = None
            self.finish()
        elif a["sinks"] > 15.0 and a.get("asked_again", 0) < 2:
            a["sinks"], a["asked_again"] = 0.0, a.get("asked_again", 0) + 1
            self.say("Tower", "You're still coming down. Go around, please!")
        else:
            return False
        self.unseen, self.sound = True, "message" if a["end"] else "urgent"
        self.save()
        return False

    def watch_other(self, a, dt):
        """The other aircraft that the story is about, if it is really there: it goes when the story says so, and nobody says that the way is free before it is. True: it is still in the way."""
        if not a.get("show") or a.get("cast") in SIGHTS:
            return False
        there, w, tree = self.actor in ("coming", "there", "leaving"), a["wait"], a["tree"]
        if a["end"] or a["stack"]:
            self.free = self.free or bool(a["end"])
            return there
        soon = bool(w) and w.get("left", 1e9) < 95.0
        if (tree, a["node"]) in LUCK and soon and a.get("luck") is None:
            a["luck"] = self.rng.random() < 0.6
        nm = (self.plan or {}).get("final")
        if tree == "goround":
            self.free = self.free or (nm is not None and nm < 0.5 if a.get("cast") in roadworks.FINAL else len(a["path"]) > 1 or nm is not None and nm < 3.2)          # the workers stay longer (user, 2026-12-29)
        elif w and (w["for"] == "w" or soon and (a.get("luck") or a["node"] in CLEARED.get(tree, ()))):
            self.free = True
        if w and there and self.free and (w["for"] == "w" or a["node"] in CLEARED.get(tree, ()) or a.get("luck") and (tree, a["node"]) in LUCK):
            w["left"] = max(w["left"], dt + 1.0)
        elif w and w["for"] == "w" and not there:
            w["left"] = min(w["left"], 3.0)
        return there

    def watch_tug(self, a, dt):
        """The way back to the stand, and the fire at the tug: nobody says that it is over before it is."""
        w = a["wait"]
        if not w or w["for"] not in ("t", "e"):
            return
        now = self.towed if w["for"] == "t" else self.burning
        if now == "busy":
            w["left"], w["seen"] = max(w["left"], dt + 2.0), True
        elif now == "done" or w.get("seen"):
            w["left"] = min(w["left"], 3.0)

    def pass_by(self, a, w, dt, ph):
        """The aircraft goes round a circle on the map, or through a region without GPS. Meanwhile there is news now and then."""
        z, ac = a.get("zone"), self.ac or {}
        w["long"] += dt
        where = spots.state(z, ac) if z and ac.get("lat") is not None else "past" if w["long"] > 600 else "before"
        a["news"] -= dt
        if ph in "ip" or w["long"] > 4 * 3600:
            self.arrive()
        elif w["for"] == "z" and where == "inside":
            a["node"] = w["else"]
            a["path"].append(w["else"])
            self.arrive()
        elif w["for"] == "z" and where == "past" or w["for"] == "o" and where != "inside" and w["left"] <= 0:
            self.arrive()
        elif a["news"] <= 0 and not a["stack"]:
            self.update()
        if w["for"] == "o" and where != "inside":                       # really out of it, for a minute
            w["left"] -= dt
        elif w["for"] == "o":
            w["left"] = 60.0

    def handed_over(self, number=None, service=None):
        """The passengers were taken off the aircraft."""
        a = self.s["active"]
        if a and a["off"]["who"]:
            off = a["off"]
            if service and service != off["who"]:
                return
            remaining = max(0, off.get("remaining", off["count"]) - (number or off["count"]))
            if remaining:
                off.update(count=min(4, remaining), remaining=remaining)
                self.say("Ground staff", f"Transfer complete. {remaining} remaining. Next group: {off['count']}.")
                a["note"] = f"{remaining} awaiting transfer."
                self.unseen, self.sound = True, "message"
                self.save()
                return
            a["handed"] = True
            if a["end"] and a["cat"] in ("med","inj") and self.fits(self.extra["f_patient"], a, None):
                self.remember("f_patient", a)
            self.say("Ambulance crew" if a["off"]["who"] == "medic" else "Police", "We have them with us and are leaving now. Thank you for your help.")
            a["off"] = {"who": "", "count": 0, "how": "walk"}
            self.finish("Handed over" if not a["end"] else a["end"])
            self.unseen, self.sound = True, "message"
            self.save()

    def close(self, cancel=False, back=True):
        """cancel: the pilot wants it gone, now, and nothing of it comes back later. back: what had to wait because of it goes on now; else it is closed as well."""
        a = self.s["active"]
        if a:
            if not cancel and not a["end"]:
                self.keep_calm(a)
            if cancel:
                if a["sev"] == 3 and a["cat"] != "fol":
                    self.s["grave"]["n"] = max(0, self.s["grave"]["n"] - 1)
                if (self.s["calm"] or {}).get("n") == a["n"]:
                    self.s["calm"] = None
                self.s["later"] = [x for x in self.s["later"] if x["n"] != a["n"]]
                self.s["planned"] = [p for p in self.s["planned"] if p.get("of") != a["n"]]
            end = "Cancelled by you" if cancel and not a["end"] else a["end"] or "Closed by you"
            a.setdefault("note", "")
            self.history.append({**{k: a[k] for k in ("n", "id", "tree", "node", "place", "cat", "kind", "title", "text", "time", "sev", "flight", "talk", "note")}, "end": end, **({"reported": True} if a.get("reported") else {})})
            if self.book and len(self.history) <= KEEP + 100:
                with self.book.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(self.history[-1], ensure_ascii=False) + "\n")
            else:
                self.write_book()
        self.s["active"], self.unseen = None, False
        held, self.s["held"] = self.s["held"], None
        if held and back:
            self.s["active"], self.passes = held, (a["n"], held["n"])
            held["left"] = max(held["left"], 90.0)
            self.say(held["from"], self.rng.choice(BACK))
            self.unseen, self.sound = True, "chime"
        elif held:
            self.dropped.append(held["n"])
            self.s["active"] = held
            self.close()
        if a and a["cat"] != "fol":
            self.s["since"] = 0.0
        self.save()

    # ------------------------------------------------ "this makes no sense"
    def report(self, n=None, why=""):
        """Keep an event that the pilot finds unrealistic, with everything needed to fix it: reports.txt, newest last."""
        a = self.s["active"]
        e = a if a and (n is None or a["n"] == n) else self.past(n) if n is not None else None
        if not e or e.get("reported"):
            return False
        e["reported"] = True
        why = WHY.get(why, "")
        if self.path:
            ac = self.ac or {}
            lines = [f"## {time.strftime('%Y-%m-%d %H:%M')}  {e['title']}  ({e['cat']}, severity {e['sev']})",
                     f"why: {why or 'not said'}", f"story: {e.get('id', '?')}   conversation: {e.get('tree', '?')} at {e.get('node', '?')}   began: {PHASES.get(e.get('place'), '?')}",
                     (f"now: {PHASES[self.last]}, " + ", ".join(f"{k} {round(ac[k]) if isinstance(ac[k], float) else ac[k]}" for k in ("agl", "vs", "gs", "ground", "engines") if k in ac)) if e is a else "reported afterwards, from the history",
                     f"flight: {e.get('flight') or '?'}", f"text: {e['text']}"] + [f"  {t['by']}: {t['text']}" for t in e["talk"]]
            with self.path.with_name("reports.txt").open("a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n\n")
        if e is a:
            self.save()
        else:
            self.write_book()
        return True

    def forget(self):
        self.history = []
        self.write_book()

    def pages(self, cat="", page=0, per=8):
        """Finished events, newest first."""
        rows = [e for e in reversed(self.history) if not cat or e["cat"] == cat]
        page = max(0, min(page, (len(rows) - 1) // per))
        return {"total": len(rows), "page": page, "pages": max(1, -(-len(rows) // per)), "cats": sorted({e["cat"] for e in self.history}),
                "rows": [{k: e.get(k) for k in ("n", "cat", "kind", "title", "time", "end", "flight", "sev")} for e in rows[page * per:page * per + per]]}

    def past(self, n):
        return next((e for e in reversed(self.history) if e["n"] == n), None)

    # ------------------------------------------------ the user's own plans
    def plan_event(self, when, cat=None, id_=None, many=1, exact=False):
        """when: now, minutes as a number, or the letters of one or more parts of the flight: then one event comes in each of them.
        many: so many in each of these parts, one after the other. They come on top of what is planned there already.
        exact: after just so many minutes, not only about."""
        cat = cat if cat in CATS or groups.known(cat) else None
        if when == "now":
            x = self.choose(cat, self.last, id_)
            if not x and id_:                   # those that belong to the approach or the pushback can be picked at any time: they wait for it (user, 2026-12-27: only while descending)
                x = next((q for q in self.all if q["id"] == id_ and q.get("placed") in ("final", "push") and (not q.get("small") or self.little())), None)
                if x and x["placed"] == "final":
                    return self.wait_for(x, "final", "On final")
            if x and x.get("placed") == "push" and not self.plan.get("push"):           # it waits for the next pushback
                return self.wait_for(x, "push", "During the pushback")
            if not (x and x.get("placed") == "final" and not self.early(x) and not self.ac_ground()):
                return self.fire(x)
            return self.wait_for(x, "final", "On final")
        story = next((x for x in self.all if x["id"] == id_), None) if id_ else None
        if id_ and (not story or not self.compatible_load(story) or story.get("small") and not self.little()):
            return False
        plans, new = self.s["planned"], []
        what = {"cat": cat, "id": id_, "what": story["title"] if story else (groups.name(cat) if "/" in cat else CATS[cat][0]) if cat else "Anything"}
        if isinstance(when, str) and when and set(when) <= set(PHASES):
            for k in PHASES:
                if k in when and (k in story["ph"] if story else any(k in x["ph"] and (not cat or groups.holds(cat, x)) and self.flies(x) and self.wanted(x) for x in self.all)):
                    there = sum(p["when"] == k for p in plans)
                    if story:                       # the same one twice makes no sense
                        plans = [p for p in plans if p["when"] != k or p["id"] != id_]
                    for i in range(1 if story else max(1, min(EACH, int(many)))):
                        if there + i < EACH:
                            new.append({**what, "when": k, "in": 0.0, "delay": self.rng.uniform(*SOON[k]), "gap": self.rng.uniform(*GAP) if there + i else 0.0, "label": PHASES[k]})
        else:
            m = max(1, min(600, float(when)))
            new.append({**what, "when": "time", "left": m * 60 * (1 if exact else self.rng.uniform(0.85, 1.15)), "label": "", "exact": bool(exact)})
        for p in new:
            p["n"] = max([q["n"] for q in plans], default=0) + 1
            plans = plans + [p]
        if new:
            self.s["planned"] = plans[-PLANS:]
            self.save()
        return bool(new)

    def wait_for(self, x, when, label):
        """A story that the pilot has picked comes at the next moment that it needs."""
        self.s["planned"] = [*self.s["planned"], {"n": max([q["n"] for q in self.s["planned"]], default=0) + 1, "cat": x["cat"], "id": x["id"], "what": x["title"], "when": when, "label": label}][-PLANS:]
        self.save()
        return True

    def unplan(self, n=None):
        """One of the planned events, or all of them."""
        self.s["planned"] = [p for p in self.s["planned"] if n is not None and p["n"] != n]
        self.save()

    def snapshot(self):
        s, a = self.s, self.s["active"]
        act = None
        if a:
            act = {k: a[k] for k in ("n", "cat", "kind", "from", "sev", "title", "text", "units", "time", "asked", "alternates", "talk", "off", "end", "note", "trend")}
            act["off"] = {**a["off"], "cuffs": self.cuffs(a)}
            act["spot"] = a.get("spot", "")
            act["held"] = s["held"]["title"] if s["held"] else ""
            act["zone"] = spots.shown(a.get("zone"), self.ac) if a.get("zone") and not a["end"] else None
            ask, patient = self.answers(), not a["end"] and "patient" in self.node()["flags"]
            ask = [(i, t, self.opener(self.node()["ask"][i]) or "") for i, t in ask]
            act.update(answers=ask, waiting=bool(a["wait"]), checking=a["ping"] is not None, can_ask=self.can_ask(), can_skip=self.can_skip(), reported=bool(a.get("reported")),
                       soon=round(a["left"] / 60 + 0.4) if ask and a["sev"] > 1 and not patient else 0,
                       advice="" if a["end"] else "Change the route there, generate the plan again, and load it in the aircraft. Online, file it again too. Nobody presses you." if patient and any(x[2] for x in ask) else "Set the parking brake, and do not try to drive out of it alone." if a["tree"] == "excursion" else "Stay where you are, with the parking brake set." if self.ac_ground() and self.last in "gp" and self.away and a["cat"] != "fol" else "You are at the stand: help reaches you quickly here." if self.ac_ground() and self.last in "gp" and a["sev"] == 3 and a["cat"] != "fol" else ADVICE[self.last] if self.ac_ground() and self.last in ADVICE and a["cat"] != "fol" else CATS[a["cat"]][4])
        return {"repeat": s["repeat"], "had": sum(x["id"] in s["seen"] for x in self.all), "quiet": self.quiet(), "paused": self.paused, "max3": s["max3"], "grave": s["grave"]["n"], "off_phases": s["off_phases"], "off_cats": s["off_cats"], "off_sev": s["off_sev"], "possible": self.possible() if s["off_phases"] or s["off_cats"] or s["off_sev"] else None, "log": [{k: e[k] for k in ("title", "time")} for e in self.history[-4:]][::-1], "active": act, "unseen": self.unseen, "rate": s["rate"], "pct": s.get("pct", 12), "hours": round(s["hours"], 1), "count": s["count"], "total": len(self.all),
                "dest": (self.plan or {}).get("dest") or "", "later": sum(not self.hidden(x) for x in s["later"]), "place": self.last, "flight": s.get("flight", "auto"), "cargo": self.cargo, "place_name": PHASES[self.last], "history": len(self.history),
                "planned": [{"n": p["n"], "what": p["what"], "label": p["label"] or f"in {'' if p.get('exact') else 'about '}{max(1, math.ceil(p['left'] / 60))} min"}
                            for p in sorted(s["planned"], key=lambda p: (p["when"] != "time", "gohcrdip".find(p["when"][0] if p["when"] != "final" else "d"), p.get("left", 0)))]}
