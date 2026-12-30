"""Where a story is found when the pilot picks one himself: main group > subgroup, both alphabetical inside (user, 2026-12-26: "Passenger > Outside"). The categories of scenarios.txt stay what they are:
they decide who comes and what may happen by chance."""
import re

NEWEST = 60                     # so many of the last stories in the file are "Newest"
NAMES = {
    "med": ("Medical", {"heart": "Heart and breathing", "ill": "Other illness", "hurt": "Injured", "minor": "Small ailments", "cabin": "Cabin crew", "pilot": "Pilots", "ground": "Ground staff", "cargo": "On cargo flights"}),
    "pax": ("Passengers", {"violent": "Aggressive", "rules": "Breaking the rules", "annoy": "Annoying", "cabin": "Cabin life",
                           "wish": "Requests", "lost": "Lost things", "animal": "Animals", "out": "Outside"}),
    "sec": ("Security", {"threat": "Threats", "object": "Suspicious objects", "person": "Suspicious people", "bags": "Bags without owner"}),
    "fire": ("Fire and smoke", {"cabin": "In the cabin", "smell": "Fumes and smells", "engine": "Engines, APU, wheels", "hold": "Cargo hold", "near": "Around you"}),
    "ac": ("Aircraft", {"engine": "Engines", "control": "Flight controls", "gear": "Gear, tyres, brakes", "fuel": "Fuel", "air": "Pressure and air", "sys": "Electrics, instruments", "nav": "Radio and navigation",
                        "cabin": "Cabin equipment", "body": "Doors, wings, outside", "seen": "Seen by another crew", "minor": "Little annoyances"}),
    "wx": ("Weather", {"storm": "Storms, rough air", "winter": "Ice and snow", "other": "Fog, wind, sky", "crews": "Reports from other crews"}),
    "sky": ("In the air", {"near": "Too close", "help": "Others in trouble", "final": "On final", "mil": "Military", "silent": "Silent controllers"}),
    "gnd": ("On the ground", {"push": "Pushback", "taxi": "Taxiways", "rwy": "Runway", "apron": "Stand and apron", "off": "Off the pavement", "wait": "Delays"}),
    "way": ("Route, destination", {"route": "Route changes", "wx": "Bad weather there", "rwy": "Runway trouble there", "apt": "Airport trouble there"}),
    "co": ("Company", {"ask": "Company wants something", "late": "Somebody is late", "crew": "Crew life", "talk": "Small talk", "tv": "Television"}),
    "cargo": ("Cargo", {"load": "Load and papers", "danger": "Dangerous goods, smoke", "live": "Animals and cooling", "goods": "Special cargo"}),
}
TREES = {
    "impact": "wx/other", "drone_stop": "gnd/wait", "drone_marks": "ac/body",
    "solo_tower": "gnd/wait", "strike_route": "way/apt",
    "case_another_aircraft_with_fumes": "sky/help",
    "case_drone_near_the_approach": "sky/near",
    "case_laser_from_the_ground": "sky/near",
    "launch": "wx/other",
    "crosswait": "gnd/rwy",
    "darkwait": "gnd/rwy",
    "darkfinal": "sky/final",
    "drones": "gnd/taxi",
    "beached": "sky/final",
    "strike_slot": "gnd/wait",
    "strike_one": "way/apt",
    "strike_shut": "way/apt",
    "dronehit": "ac/body",
    "balloon_pass": "sky/near", "balloon_field": "sky/near", "balloon": "sky/near",
    "missiles": "sky/mil",
    "missiletest": "sky/mil",
    "falling": "wx/other",
    "case_missile_test_announced": "sky/near",
    "case_near_miss_with_a_drone": "sky/near",
    "case_parachutists_below": "sky/near",
    "case_satellite_coming_down": "wx/other",
    "case_smoke_from_a_forest_fire": "wx/other",
    "case_solar_storm": "wx/other",
    "case_unknown_aircraft_close_by": "sky/near",
    "case_volcanic_ash_reported": "wx/other",
    "wrong_flight": "pax/cabin",

    "access_1141": "med/ground",
    "access_1142": "med/ground",
    "access_45": "med/ground",
    "access_453": "med/ground",
    "access_63": "med/ground",
    "access_64": "med/ground",
    "access_640": "med/ground",
    "access_669": "med/ground",
    "access_670": "med/ground",
    "access_671": "med/ground",
    "access_672": "med/ground",
    "apron_spill": "fire/engine",
    "case_aircraft_goes_to_the_hangar": "co/ask",
    "case_aircraft_inspection": "co/ask",
    "case_apu_fire_bottle_did_not_help": "fire/engine",
    "case_cabin_not_ready": "med/cabin",
    "case_cat_on_the_tractor": "co/talk",
    "case_catering_sent_the_wrong_meals": "co/talk",
    "case_celebrity_on_board": "pax/cabin",
    "case_changed_their_mind": "sec/bags",
    "case_chemical_smell_from_a_bag": "fire/smell",
    "case_chicks_too_warm": "cargo/live",
    "case_child_locked_in_the_toilet": "pax/cabin",
    "case_child_travelling_alone_missing": "pax/cabin",
    "case_clearance_for_somebody_else": "ac/nav",
    "case_coffin_without_papers": "cargo/goods",
    "case_company_jet_needs_help": "co/ask",
    "case_crew_have_lost_the_corkscrew": "co/crew",
    "case_crew_member_lost_a_lens": "co/crew",
    "case_crew_member_recognised_an_old_enemy": "co/crew",
    "case_crew_member_wants_to_resign": "co/crew",
    "case_crew_over_their_hours": "co/ask",
    "case_crew_quarrel": "co/crew",
    "case_crew_rest_is_too_short": "co/ask",
    "case_crossword_from_dispatch": "co/talk",
    "case_dangerous_goods_mistake": "cargo/goods",
    "case_dogs_howling_in_the_hold": "cargo/live",
    "case_extra_box_in_the_hold": "sec/object",
    "case_first_officer_has_the_hiccups": "co/crew",
    "case_inspector_requests_a_cockpit_observation_flight": "co/ask",
    "case_knife_found_in_the_galley": "sec/object",
    "case_last_look_at_the_house": "pax/wish",
    "case_late_express_parcels": "cargo/load",
    "case_locked_briefcase": "sec/object",
    "case_lost_boarding_passes": "pax/lost",
    "case_lost_contact_with_another_flight": "co/ask",
    "case_lost_umbrella": "co/talk",
    "case_lost_wedding_dress": "pax/lost",
    "case_lottery_in_the_control_centre": "co/talk",
    "case_mercury_thermometer_broke": "pax/cabin",
    "case_moment_of_silence": "pax/wish",
    "case_multiple_engine_surges": "ac/engine",
    "case_nervous_giraffe": "cargo/live",
    "case_new_company_song": "co/talk",
    "case_nobody_collects_the_child": "pax/cabin",
    "case_nobody_to_load_the_bags": "pax/cabin",
    "case_number_of_passengers_is_wrong": "co/talk",
    "case_overheated_phone": "fire/cabin",
    "case_passenger_left_a_bag_of_money": "co/ask",
    "case_passenger_list_was_wrong": "co/ask",
    "case_passenger_refuses_to_disembark": "pax/rules",
    "case_passenger_takes_many_photos": "sec/object",
    "case_passenger_too_nervous": "sec/person",
    "case_passengers_are_complaining": "co/ask",
    "case_phone_message_from_a_passenger": "sec/threat",
    "case_plaster_from_the_first_aid_kit": "med/minor",
    "case_racing_car_came_loose": "cargo/goods",
    "case_refuses_to_leave": "pax/rules",
    "case_runaway_baggage_cart": "co/talk",
    "case_seat_taken_twice": "pax/cabin",
    "case_space_debris_advisory": "wx/other",
    "case_steam_from_the_oven": "fire/cabin",
    "case_stowaway_in_the_wheel_well": "sec/person",
    "case_strange_ticking": "sec/object",
    "case_too_many_bags": "pax/cabin",
    "case_uniform_mishap": "co/crew",
    "case_unknown_powder_in_an_envelope": "sec/object",
    "case_unusual_passenger_list": "sec/object",
    "case_wrong_destination_label": "cargo/load",
    "crew_patients": "med/cabin",
    "doctor_present": "med/heart",
    "fuel_advisory": "sky/help",
    "fuel_priority": "sky/help",
    "fuel_stop": "way/route",
    "loose_oxygen": "pax/cabin",
    "meal_patients": "med/ill",
    "mini_drone": "pax/rules",
    "pilot_fatigue": "med/pilot",
    "pilot_glasses": "pax/cabin",
    "pilot_meals": "med/pilot",
    "protected_witness": "sec/person",
    "restraint_failure": "pax/violent",
    "resuscitation": "med/heart",
    "runway_recovery": "way/apt",
    "sandwich_score": "co/talk",
    "stairs_fall": "med/ground",
    "standby_crew": "co/crew",
    "two_patients": "med/ill",
    "watch_theft": "pax/rules",

    "contagious": "med/ill", "birth": "med/ill", "poisoned": "med/ill", "death": "med/ill", "request": "pax/wish", "lost": "pax/lost", "animal": "pax/animal", "tarmac": "pax/out", "cabin": "pax/cabin", "coffee": "ac/cabin",
    "cabincrew": "med/cabin", "pilotdown": "med/pilot", "captain": "med/pilot", "threat": "sec/threat", "object": "sec/object", "person": "sec/person", "offload": "sec/bags",
    "fire": "fire/cabin", "fumes": "fire/smell", "burnt": "ac/seen", "outfire": "fire/engine", "apufire": "fire/engine", "hold": "fire/hold", "nostop": "ac/engine", "spill": "ac/fuel", "engine": "ac/engine", "flaps": "ac/control",
    "gear": "ac/gear", "tyre": "ac/gear", "cut": "ac/gear", "fuel": "ac/fuel", "pressure": "ac/air", "systems": "ac/sys", "radio": "ac/nav", "lostnav": "ac/nav", "jamming": "ac/nav", "rvsm": "ac/nav", "autoland": "ac/nav", "datalink": "ac/nav",
    "fo_minor": "ac/minor", "report": "ac/body", "inspect": "ac/body", "ramp_contact": "ac/body", "dented": "ac/body", "struck": "ac/body", "seen": "ac/seen", "smell": "ac/seen", "bird": "ac/seen", "weather": "wx/storm", "deice": "wx/winter", "volcano": "wx/other",
    "pirep": "wx/crews", "ride": "wx/crews", "smooth": "wx/crews", "icing": "wx/crews", "pirepgo": "wx/crews", "sheargo": "wx/crews", "clearaway": "sky/near", "mayday": "sky/help", "relay": "sky/help", "seek": "sky/help",
    "goround": "sky/final", "blocked": "sky/final", "intercept": "sky/mil", "silent": "sky/silent", "tugfail": "gnd/push", "tugfire": "gnd/push", "stoppush": "gnd/push", "contact": "gnd/push", "inway": "gnd/taxi", "notice": "way/route", "notam": "way/route", "roadworks": "gnd/taxi", "narrow": "gnd/taxi", "rwyworks": "gnd/rwy", "giveway": "gnd/taxi",
    "sweep": "gnd/rwy", "closure": "gnd/rwy", "heli": "gnd/apron", "excursion": "gnd/off", "delay": "gnd/wait", "reroute": "way/route", "newroute": "way/route", "closed": "way/wx", "swept": "way/rwy", "ilsoff": "way/rwy", "destination": "way/apt",
    "company": "co/ask", "late": "co/late", "chat": "co/talk", "tv": "co/tv", "cargo": "cargo/goods", "cg_load": "cargo/load", "cg_paper": "cargo/load", "cg_door": "cargo/load", "cg_dgr": "cargo/danger", "cg_smoke": "cargo/danger",
    "cg_live": "cargo/live", "cg_cool": "cargo/live", "cg_ill": "med/cargo",
}
# Inside one conversation: the first whose words are in the title. (conversations, words, place)
FINER = (
    ("poisoned", r"pilots", "med/pilot"), ("poisoned", r"crew members", "med/cabin"), ("closure", r"standing water", "gnd/rwy"), ("object", r"chemical", "fire/smell"),
    ("ill", r"broken hip|dislocated|eye injury|broken tooth|head injury|burns", "med/hurt"),
    ("ill", r"^Crew member|^Cabin not ready", "med/cabin"),
    ("ill", r"heart|cardiac|chest|breath|asthma|chok|lung|pacemaker|blue|oxygen|blood pressure|throat|clot|carbon", "med/heart"),
    ("small", r"space debris|balloon with|northern|meteor", "wx/other"),
    ("small", r"^Crew |uniform|first officer|lens$|crew rest", "co/crew"),
    ("small", r"ticking|unusual passenger|toy with|takes many photos|briefcase", "sec/object"),
    ("small", r"candle|toast|steam from|overheated", "fire/cabin"),
    ("small", r"entertainment|seat stuck|squeaking|music does not|screens show|reading lamp|toilet paper|seat sings|air vent", "ac/cabin"),
    ("cabin", r"crew member|cabin crew", "co/crew"), ("cabin", r"dog|duck", "pax/animal"),
    ("unruly", r"drunk|attack|fight|spit|threat|broken bottle|restraint|headbutt|punch|chok|pepper|pulls|broke the|banging|harass|insult|violent|coffee|powder|stag", "pax/violent"),
    ("unruly", r"past security", "sec/person"), ("unruly", r"", "pax/rules"),
    ("object", r"dangerous goods", "cargo/danger"),
    ("fire", r"masks dropped", "ac/cabin"),
    ("inspect", r"engine|fan blades", "ac/engine"), ("inspect", r"flap|spoiler|rudder", "ac/control"), ("inspect", r"brake|braking|gear|nose wheel|hydraulic|hard landing", "ac/gear"), ("inspect", r"pressur", "ac/air"),
    ("inspect", r"warning|speed shows|lights", "ac/sys"), ("inspect", r"grinding", "ac/gear"),
    ("systems", r"rudder|elevator|trim|aileron|controls|spoiler|autopilot|autothrottle|stall", "ac/control"), ("systems", r"brake", "ac/gear"), ("systems", r"fuel|crossfeed", "ac/fuel"),
    ("systems", r"navigation|position|radar|transponder|landing system|flight plan|compass|collision", "ac/nav"), ("systems", r"cabin temp|heating", "ac/air"),
    ("report", r"tyre|gear", "ac/gear"), ("report", r"fuel", "ac/fuel"),
    ("report", r"water|toilet|cabin|lavatory|galley|bin |seats|phone|lights|flicker|extinguisher|handle|address|rattling|ceiling|floor|masks|bump", "ac/cabin"),
    ("radio", r"fighters", "sky/mil"), ("animal", r"", "pax/animal"),
    ("weather", r"freezing|ice crystals", "wx/winter"), ("weather", r"elmo", "wx/other"),
    ("mayday", r"destination", "way/apt"), ("company", r"does not add up|change of runway", "way/route"),
    ("giveway", r"runway|take-off|returns|right behind|overran", "gnd/rwy"), ("closure", r"taxiway|one at a time|branches|oil", "gnd/taxi"), ("closure", r"stand", "gnd/apron"),
    ("destination", r"fog|storm|snow|wind|freezing|sand|tornado|ice on|slippery|flood|smoke", "way/wx"),
    ("destination", r"runway|landing aid|approach lights|belly|cows|ostrich|jets", "way/rwy"),
    ("delay", r"de-icing", "wx/winter"),
    ("outside", r"stowaway|protesters|security exercise|bomb|person on the roof", "sec/person"),
    ("outside", r"smoke from a forest|sand in|fog has|ash|solar|satellite|heavy rain|storm gusts|wind shear|loose sheet", "wx/other"),
    ("outside", r"icing", "wx/winter"), ("outside", r"turbulence|lightning|thunderstorm", "wx/storm"),
    ("outside", r"power unit on fire|fire at|loading belt|terminal$|smoke|fire in|grass fire|gas leak|foam|aircraft on fire", "fire/near"),
    ("outside", r"flying|missile|another aircraft too|wake|glider|unknown aircraft|balloon|parachut|near miss|geese|stork|birds during|kites|firework|laser|drone near|crane near", "sky/near"),
    ("outside", r"with fumes", "sky/help"), ("outside", r"runway|holding point", "gnd/rwy"),
    ("outside", r"push|chocks", "gnd/push"), ("outside", r"taxi|bus crosses|runaway|barrier|lost on|emergency landing expected|marshaller|flight ahead|needs help", "gnd/taxi"), ("outside", r"frozen block", "ac/body"),
    ("outside", r"", "gnd/apron"),
)
KINDS = {"med": "med/minor", "inj": "med/minor", "unr": "pax/annoy"}


def place(cat, tree, title):
    """Where this story is found: "pax/out"."""
    t = title.lower()
    if tree == "doctor_present" and "baby" in t:
        return "med/hurt"
    if cat == "inj" and tree == "ill" and not re.search(r"^crew member", t):
        return "med/ground" if re.search(r"ground worker|hearing|loading belt|tractor|^fell from the steps|jetway door", t) else "med/hurt"
    for trees, words, to in FINER:
        if tree == trees and re.search(words.lower(), t):
            return to
    if tree == "ill":
        return "med/ill"
    if tree == "small":
        return KINDS.get(cat, "pax/cabin")
    return TREES.get(tree, "ac/body")


def menu(stories):
    """[[id, name, [[id, name, [[story, title, phases, severity], ...]], ...]], ...] as the panel shows it; every story once, and the newest ones again at the end."""
    row = lambda x: [x["id"], x["title"], x["ph"], x["sev"]]
    out = []
    for g, (name, subs) in NAMES.items():
        l = [[f"{g}/{s}", n, sorted((row(x) for x in stories if x["group"] == f"{g}/{s}"), key=lambda r: r[1].lower())] for s, n in subs.items()]
        l = [s for s in l if s[2]]
        if l:
            out.append([g + "/", name, l])
    out.append(["new/", "Newest", [["new/", "Newest", sorted((row(x) for x in stories if x["new"]), key=lambda r: r[1].lower())]]])
    return out


def holds(cat, x):
    """Is the story in this category of old ("med"), in this group ("pax/") or in this subgroup ("pax/out")?"""
    if "/" not in cat:
        return x["cat"] == cat
    if cat == "new/":
        return x.get("new", False)
    g = x.get("group", "")
    return g.startswith(cat) if cat.endswith("/") else g == cat


def known(cat):
    g, slash, s = str(cat or "").partition("/")
    return bool(slash) and (cat == "new/" or g in NAMES and (not s or s in NAMES[g][1]))


def name(cat):
    g, _, s = cat.partition("/")
    return "One of the newest" if g == "new" else NAMES[g][1][s] if s else NAMES[g][0]


# ------------------------------------------------------------------ search
# What somebody may type who does not know the title: (words in the title or the text of a story, or its conversation as [name]; what it is also found by). User, 2026-12-26: "volcano" finds "Ash on your route"
TAGS = tuple((re.compile("(?i)" + a), b) for a, b in (
    (r"volcan|\bash\b|eruption|\[volcano\]", "volcano volcanic ash eruption lava iceland cloud"),
    (r"heart|cardiac|chest pain|pacemaker|pulse", "heart attack cardiac arrest cpr defibrillator aed"),
    (r"breath|asthma|chok|lung|oxygen", "breathing suffocating choking oxygen inhaler"),
    (r"stroke|seizure|epilep|half the face|slurred", "stroke seizure epilepsy brain neurological"),
    (r"allerg|anaphyl|\bnut\b|wasp|swelling", "allergy allergic epipen nuts sting"),
    (r"diabet|insulin|blood sugar", "diabetes diabetic insulin sugar"),
    (r"pregnan|labour|baby on the way|\[birth\]|born too", "birth baby pregnant pregnancy labour delivery"),
    (r"\[death\]|death", "dead death died deceased body"), (r"fever|infect|contagious|mening|virus", "virus infection contagious disease epidemic covid quarantine"),
    (r"poison|\[poisoned\]|ate the fish", "food poisoning sick vomiting meal"), (r"faint|collapse|unconscious|passed out|unresponsive|not waking", "unconscious collapse fainted passed out"),
    (r"broken (hip|wrist|tooth)|dislocated|fell|twisted|sprain|injur|deep cut|burn", "injury hurt wound accident fracture bleeding"),
    (r"\[(ill|cabincrew|pilotdown|captain|cg_ill|poisoned|contagious|birth|death)\]", "medical doctor ambulance medlink sick ill patient hospital"),
    (r"\[pilotdown\]|\[captain\]", "pilot incapacitation copilot fo captain cockpit"), (r"drunk|alcohol|stag|wine|singing", "drunk alcohol wine beer party"),
    (r"\[unruly\]", "unruly aggressive violent police restrain handcuffs behaviour"), (r"smok(ing|er) (again|in the toilet)|vap", "cigarette smoking vaping smoker"),
    (r"bomb|\[threat\]|suspicious|\[object\]", "bomb threat explosive terror security search dogs"), (r"\[tarmac\]", "passenger tarmac apron runner chase police intruder missed flight suitcase running outside"),
    (r"stowaway|past security|fence", "intruder trespasser stowaway"), (r"\bbags?\b|suitcase|baggage|luggage", "luggage baggage bag suitcase"),
    (r"phone|laptop|battery|batteries|power bank|tablet|vape|e-?cig|hoverboard|smartwatch|earphones", "lithium battery phone thermal runaway electronics"),
    (r"\bfire\b|flames|burning|smok|\[(fire|outfire|apufire|hold|cg_smoke|tugfire)\]", "fire smoke flames burning extinguisher firefighters"), (r"\[apufire\]|auxiliary", "apu auxiliary power tail"),
    (r"\[(fumes|burnt|smell)\]|smell|stink", "smell odour odor fumes stink"), (r"\[engine\]|\[nostop\]|\bengines?\b", "engine motor thrust turbine failure flameout v1 cut"),
    (r"bird|geese|stork|feather|flock", "bird strike birds geese gulls wildlife"), (r"\[animal\]|\bdog|\bcat\b|hamster|snake|spider|monkey|deer|tortoise|hare|rabbit|horse|chick|cows|ostrich|bees|wasps|locust", "animal animals wildlife pet zoo insect"),
    (r"\[gear\]", "landing gear undercarriage wheels belly landing"), (r"\[(tyre|cut)\]|tyre", "tyre tire wheel burst puncture flat"), (r"brake|braking", "brake brakes braking hot stopping"),
    (r"\[flaps\]|flap|slat", "flaps slats"), (r"rudder|elevator|aileron|trim|controls|spoiler", "flight controls steering stab trim runaway"), (r"autopilot|autothrottle|automatic landing|\[autoland\]", "autopilot autoland autothrust automation"),
    (r"\[pressure\]|pressuri|masks", "decompression depressurisation cabin altitude rapid descent masks pressurization"), (r"\[fuel\]|\[spill\]|fuel", "fuel leak kerosene petrol tank refuel spill"),
    (r"hydraulic", "hydraulics leak fluid"), (r"electric|generator|battery does|breaker", "electrical power generator blackout"), (r"speeds? (do|reading|shows)|altimeter|air data|probe|standby instr", "unreliable airspeed pitot instruments adr"),
    (r"\[(jamming|lostnav)\]|gps|satellite|rnav|rnp", "gps jamming spoofing navigation rnav rnp gnss"), (r"\[ilsoff\]|landing system|glide path", "ils localizer glideslope approach"), (r"\[(radio|silent|datalink)\]|frequency", "radio communication nordo comms cpdlc atc silent controller no answer"),
    (r"\[(intercept)\]|fighters|military|missile|shooting range", "military fighter jets intercept f18 escort airspace restricted"), (r"turbulen|\[ride\]|rough|chop|mountain waves|\bwake", "turbulence bumpy shaking chop cat wake"),
    (r"storm|thunder|lightning|hail|\[weather\]", "thunderstorm storm cb lightning hail weather radar"), (r"\bice\b|icing|snow|frost|de-icing|freez|slippery|skating", "ice snow winter cold frost deicing icing slippery"),
    (r"wind ?shear|gust|crosswind|microburst|\[shear", "windshear wind gust crosswind microburst"), (r"fog|visibility|hardly any runway", "fog visibility low vis cat3 rvr mist"),
    (r"\[(pirep|ride|smooth|icing|pirepgo|sheargo)\]", "pirep pilot report weather other crew"), (r"\[(seen|burnt|smell|bird)\]", "aircraft behind sees another crew noticed observer"),
    (r"\[(tugfail|tugfire|stoppush)\]|push", "pushback tug towing towbar"), (r"\[contact\]|wing tip|collision", "collision contact wingtip crash damage touched"), (r"\[(excursion)\]|skidded|overran|off the side", "excursion overrun grass mud off runway veer"),
    (r"\[(goround|blocked)\]", "go around goaround missed approach final runway occupied incursion"), (r"\[(notice|roadworks|narrow|rwyworks)\]|workers still|roller on", "roadworks construction works digger excavator barriers cones closed repair building site"), (r"\[(inway|giveway)\]", "blocked taxiway nose to nose aircraft stopped traffic wait"), (r"slides|evacuat", "evacuation slides evacuate"),
    (r"\[(sweep|swept|closure|closed)\]", "runway closed inspection fod debris closure"), (r"strike (closes|leaves|shuts)|on strike|by a strike|one controller|walked out|long gaps", "atc strike controllers walkout staff shortage reduced staffing single runway airspace closed slot delay"), (r"\[beached\]", "cruise ship beached aground boat sea coast wreck"), (r"drone", "drone uav quadcopter rogue activity collision strike hit"), (r"crossing runway|across your runway", "crossing runway intersection intersecting take-off takeoff landing traffic"), (r"laser", "laser pointer lazer blinded light"), (r"\[(missiles|missiletest)\]", "missile interception air defence conflict war gulf israel ukraine red sea japan korea"), (r"\[falling\]", "meteor meteorite asteroid shooting star satellite space debris falls crash"), (r"rocket", "rocket launch spaceship space shuttle lift-off cape canaveral kourou baikonur"), (r"balloon|parachut|kite|glider", "balloon hot air rogue parachute glider kite sky"),
    (r"\[(destination|closed)\]", "divert diversion alternate airport closed destination"), (r"\[(reroute|newroute)\]", "reroute route airspace closed detour flight plan simbrief"), (r"strike|walked out|no controllers", "strike staff controllers atc"),
    (r"\[(delay|late)\]", "delay late slot waiting ctot"), (r"coffee|\bmeals?\b|catering|galley", "food catering coffee drinks meal galley"), (r"toilet|lavatory", "toilet lavatory wc bathroom"), (r"\bdoors?\b", "door doors open unlocked"),
    (r"child|baby|babies|teenager|kid|schoolchildren", "child children kid baby family"), (r"\[(lost)\]", "lost missing found search"), (r"\[(cargo|cg_\w+)\]", "cargo freight freighter pallet load"), (r"dangerous goods|chemical|dry ice|corrosive|flammable", "dangerous goods hazmat chemical dgr leak"),
    (r"\[tv\]|journalist|film", "press media journalist television camera"), (r"\[heli\]|helicopter", "helicopter rescue"), (r"\[seek\]|boat|flares", "search rescue sea ship boat sos"), (r"\[(mayday|relay|clearaway)\]", "mayday emergency panpan other aircraft distress"),
))
WORD = re.compile(r"[a-z0-9]+")


def index(stories, tree_of):
    """[(story, words of the title, words it is also found by, words of the text)]"""
    out = []
    for x in stories:
        tree = f"[{tree_of(x)}]"
        look = f"{x['title']} {x['text']} {tree}"
        also = " ".join(b for a, b in TAGS if a.search(look)) + " " + (name(x["group"]) + " " + name(x["group"].split("/")[0] + "/")).lower()
        out.append((x, WORD.findall(x["title"].lower()), set(WORD.findall(also.lower())), set(WORD.findall(re.sub(r"\{\w+\}", " ", x["text"].lower())))))
    return out


def find(q, rows, most=90):
    """[[id, title, phases, severity, group], ...], the best first, then alphabetical. Every word has to fit somewhere, its beginning is enough. A word that nobody knows: the most similar one."""
    import difflib
    words = WORD.findall(str(q).lower().replace("'", ""))[:6]
    if not words:
        return []

    def look(words):
        out = []
        for x, title, also, text in rows:
            points = 0
            for w in words:
                short = w[:-1] if len(w) > 3 and w.endswith("s") else w
                p = 9 if w in title else 7 if any(t.startswith(short) for t in title) else 5 if w in also else 4 if any(t.startswith(short) for t in also) else 2 if len(w) > 2 and any(t.startswith(short) for t in text) else 0
                if not p:
                    break
                points += p
            else:
                out.append((-points / len(words), x["title"].lower(), x))
        return sorted(out, key=lambda r: r[:2])
    got = look(words)
    if not got and any(len(w) > 3 for w in words):
        known_ = {t for _, a, b, c in rows for t in (*a, *b, *c) if len(t) > 3}
        got = look([w if any(k.startswith(w) for k in known_) else (difflib.get_close_matches(w, known_, 1, 0.72) or [w])[0] for w in words])
    return [[x["id"], x["title"], x["ph"], x["sev"], name(x["group"].split("/")[0] + "/")] for _, _, x in got[:most]]
