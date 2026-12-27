"""What is made on the user's own PC, once, with one button: MSFS's own crash tender, stairs and airport truck with our movements (a cannon
that turns, stairs that reach the door), and GSX's passengers in handcuffs, for who has GSX. Those files are only read;
what comes out holds their content: it is for this PC only, never to be shared. Everything else, our own vehicles, people, hoses, water,
fire and slides (build/fleet.py, crew.py, hoses.py, fire.py, spill.py, slides.py), is part of the download.

Every object is driven by one settable variable, WAGON FRONT LINK ORIENTATION ("state" below):
    own vehicles cannon like the crash tender, + 0.1 cab doors open, + 0.2 rear doors or shutters open, + 0.4 the crew is outside
    people       0 stand, 1 walk, + 10 x load; behind the comma: where in the movement they begin
    injured      0 on the back, 1 packed in a soft stretcher, 2 on the side
    crash tender 0 cannon ahead, 1..101 cannon full left .. full right
    stairs       0..100 tilt up, 100..200 extend
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import uuid
from pathlib import Path

import passengers as dressed
import retarget

CONTENT = 12    # raise it when what is made changes: made with a lower number, it has to be made again. 12: 3.1.0, people with vests are really in the water
log = logging.getLogger("vehicles")
OWN = "msfs-emergency"                                        # the folder of this package itself
MARK = "msfs-emergency.json"                                  # in the finished package: what was made, from which build

STATE = "(A:WAGON FRONT LINK ORIENTATION, number)"
NIGHT = "(E:TIME OF DAY,enum) 1 !="

SIM_CFG = """[VERSION]
Major=1
Minor=0

{fltsim}
[General]
category=GroundVehicle

[contact_points]
wheel_radius={radius}
static_pitch=0.0
static_cg_height=0

[DesignSpecs]
max_speed_mph = 75
acceleration_constants = 0.3, 0.4
deceleration_constants = 0.2, 0.4
{extra}"""


def guid(name):
    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "msfs-emergency/" + name)) + "}"


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\r\n")


def model_xml(name, lods, behaviours, anims="", include=("Asobo\\Generic.xml",)):
    inc = "".join(f'\t\t<Include ModelBehaviorFile="{i}"/>\n' for i in include)
    lod = "".join(
        f'\t\t<LOD minSize="{s}" ModelFile="{f}">' + (f"<AnimationFileList><AnimationFile>{a}</AnimationFile></AnimationFileList>" if a else "")
        + "</LOD>\n" for s, f, a in lods)
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<ModelInfo version="1.1" guid="{guid(name)}">\n\t<LODS>\n{lod}\t</LODS>\n'
            f"{anims}\t<Behaviors>\n{inc}{behaviours}\t</Behaviors>\n</ModelInfo>\n")


def tpl(template, **params):
    body = "".join(f"<{k}>{v}</{k}>" for k, v in params.items())
    return f'<UseTemplate Name="{template}">{body}</UseTemplate>'


def comp(id_, inner, node=True):
    return f'\t\t<Component ID="{id_}"' + (f' Node="{id_}"' if node else "") + f">{inner}</Component>\n"


def loop_anim(name, frames, fps=30):
    """Endless loop: advances by itself, like the wheels of MSFS's own vehicles."""
    return tpl("ASOBO_GT_Anim_Code", ANIM_NAME=name, ANIM_LENGTH=frames, ANIM_DELTA=1, ANIM_WRAP=1,
               ANIM_CODE=f"(A:ANIMATION DELTA TIME,seconds) {fps} *")


def used(x, key=""):
    """Numbers of the textures in a material."""
    if isinstance(x, dict):
        if key.lower().endswith("texture") and isinstance(x.get("index"), int):
            yield x["index"]
        for k, v in x.items():
            yield from used(v, k)
    elif isinstance(x, list):
        for v in x:
            yield from used(v, key)


def renumber(g, r, materials):
    """Gives r these materials of g, with only the textures they use."""
    order = list(dict.fromkeys(t for m in materials for t in used(m)))

    def fix(x, key=""):
        if isinstance(x, dict):
            y = {k: fix(v, k) for k, v in x.items()}
            if key.lower().endswith("texture") and isinstance(x.get("index"), int):
                y["index"] = order.index(x["index"])
            return y
        return [fix(v, key) for v in x] if isinstance(x, list) else x
    source = [g["textures"][t]["extensions"]["MSFT_texture_dds"]["source"] for t in order]
    images = list(dict.fromkeys(source))
    r["materials"] = [fix(m) for m in materials]
    r["images"], r["textures"] = [g["images"][i] for i in images], [{"extensions": {"MSFT_texture_dds": {"source": images.index(i)}}} for i in source]
    for k in ("images", "textures"):
        if not r[k]:
            del r[k]


def copy_model(src: Path, dst: Path, edit=None) -> dict:
    """Copies a .gltf + .bin, with the .gltf optionally changed by edit(gltf, bin)."""
    g = json.loads(src.read_text(encoding="utf-8"))
    data = src.with_suffix(".bin").read_bytes()
    if edit:
        edit(g, data)
    for s in g.get("scenes", []):
        s.pop("extras", None)   # the author's Blender settings; no use to the sim
    g["buffers"][0]["uri"] = dst.with_suffix(".bin").name
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(g, separators=(",", ":")), encoding="utf-8")
    dst.with_suffix(".bin").write_bytes(data)
    return g


BLUE, RED, AMBER = [0.05, 0.16, 1.0], [1.0, 0.03, 0.02], [1.0, 0.42, 0.02]


def add_flashers(g, spots, colours):
    """Double-flash beacons. MSFS blinks macro lights itself (flash_frequency is per minute)."""
    for i, p in enumerate(spots):
        for k, (yaw, w) in enumerate(((0.0, 1.0), (1.0, 0.0))):   # one forward, one backward
            g["nodes"].append({"name": f"ME_FLASHER_{i}_{k}", "translation": [float(x) for x in p],
                               "rotation": [0.0, yaw, 0.0, w],
                               "extensions": {"ASOBO_macro_light": {
                                   "color": colours[i % len(colours)], "cone_angle": 160.0, "day_night_cycle": False,
                                   "flash_duration": 0.14, "flash_frequency": 100.0, "flash_phase": 0.5 * (i % 2),
                                   "has_simmetry": False, "intensity": 30.0, "rotation_speed": 0.0}}})
            g["scenes"][0]["nodes"].append(len(g["nodes"]) - 1)
    if "ASOBO_macro_light" not in g["extensionsUsed"]:
        g["extensionsUsed"].append("ASOBO_macro_light")


SIZES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
PARTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def strip(g, data, keep, drop=()):
    """Only the named nodes (with everything below them) of a model that holds many figures: (gltf, bin), both much smaller."""
    nodes = g["nodes"]
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    names = {n.get("name"): i for i, n in enumerate(nodes)}
    missing = [k for k in keep if k not in names]
    if missing:
        raise ValueError(f"not in the model: {', '.join(missing)}")
    out, stay = {names[k] for k in drop if k in names}, set()

    def down(i):
        if i in out or i in stay:
            return
        stay.add(i)
        for c in nodes[i].get("children", []):
            down(c)

    def up(i):
        while i in parent and parent[i] not in stay:
            i = parent[i]
            stay.add(i)
    for k in keep:
        down(names[k])
    for i in list(stay):
        up(i)
    skins = sorted({nodes[i]["skin"] for i in stay if "skin" in nodes[i]})
    for s in skins:
        for j in g["skins"][s]["joints"] + [x for x in (g["skins"][s].get("skeleton"),) if x is not None]:
            stay.add(j)
            up(j)
    blob, views, accessors = bytearray(), [], []

    def view(raw, **kw):
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw), **kw})
        blob.extend(raw)
        return len(views) - 1

    def where(a):
        v = g["bufferViews"][a["bufferView"]]
        return v.get("byteOffset", 0) + a.get("byteOffset", 0), v.get("byteStride") or SIZES[a["componentType"]] * PARTS[a["type"]]

    def plain(i):
        """An accessor that is not part of a mesh, copied as it is."""
        if i not in same:
            a = dict(g["accessors"][i])
            at, _ = where(a)
            a["bufferView"] = view(data[at:at + a["count"] * SIZES[a["componentType"]] * PARTS[a["type"]]])
            a.pop("byteOffset", None)
            accessors.append(a)
            same[i] = len(accessors) - 1
        return same[i]
    same, vertices, indices, meshes, number = {}, {}, {}, [], {}
    materials = []
    for i in sorted(stay):
        m = nodes[i].get("mesh")
        if m is None or m in number or i in out:
            continue
        number[m] = len(meshes)
        prims = []
        for p in g["meshes"][m]["primitives"]:
            e = dict(p["extras"]["ASOBO_primitive"])
            ix = g["accessors"][p["indices"]]
            at, step = where(ix)
            n, kind = 3 * e["PrimitiveCount"], {2: "H", 4: "I"}[step]
            idx = [k + e.get("BaseVertexIndex", 0) for k in struct.unpack_from(f"<{n}{kind}", data, at + e.get("StartIndex", 0) * step)]
            lo, count = min(idx), max(idx) - min(idx) + 1
            at, stride = where(g["accessors"][p["attributes"]["POSITION"]])
            mine = vertices.setdefault(stride, bytearray())
            first = len(mine)
            base = g["bufferViews"][g["accessors"][p["attributes"]["POSITION"]]["bufferView"]].get("byteOffset", 0)
            row = (at - base) // stride
            mine.extend(data[base + (row + lo) * stride:base + (row + lo + count) * stride])
            attributes = {}
            for name, k in p["attributes"].items():
                a = dict(g["accessors"][k])
                a.update(bufferView=("v", stride), byteOffset=first + a.get("byteOffset", 0) % stride, count=count)
                accessors.append(a)
                attributes[name] = len(accessors) - 1
            kind = "H" if count < 65536 else "I"
            tail = indices.setdefault(kind, bytearray())
            a = dict(ix)
            a.update(bufferView=("i", kind), byteOffset=len(tail), count=n, componentType=5123 if kind == "H" else 5125)
            a.pop("min", None)
            a.pop("max", None)
            tail.extend(struct.pack(f"<{n}{kind}", *[k - lo for k in idx]))
            accessors.append(a)
            e.pop("StartIndex", None)
            e.pop("BaseVertexIndex", None)
            if p["material"] not in materials:
                materials.append(p["material"])
            prims.append({**p, "attributes": attributes, "indices": len(accessors) - 1, "material": materials.index(p["material"]), "extras": {**p["extras"], "ASOBO_primitive": e}})
        meshes.append({**g["meshes"][m], "primitives": prims})
    place = {("v", k): view(v, byteStride=k, target=34962, name="BufferViewVertexND") for k, v in vertices.items()}
    place.update({("i", k): view(v, target=34963, name="BufferViewIndex") for k, v in indices.items()})
    for a in accessors:
        a["bufferView"] = place.get(a["bufferView"], a["bufferView"])
    new = {k: i for i, k in enumerate(sorted(stay))}
    kept = []
    for i in sorted(stay):
        n = dict(nodes[i])
        if i in out:                            # only kept as a bone
            n.pop("mesh", None)
            n.pop("skin", None)
        n["children"] = [new[c] for c in n.get("children", []) if c in new]
        if not n["children"]:
            del n["children"]
        if "mesh" in n:
            n["mesh"] = number[n["mesh"]]
        if "skin" in n:
            n["skin"] = skins.index(n["skin"])
        kept.append(n)
    r = {k: v for k, v in g.items() if k not in ("accessors", "bufferViews", "buffers", "meshes", "nodes", "skins", "animations", "materials", "textures", "images", "scenes")}
    r.update(nodes=kept, meshes=meshes, scene=0, scenes=[{"name": "Scene", "nodes": [new[i] for i in sorted(stay) if i not in parent]}])
    if skins:
        r["skins"] = [{**g["skins"][s], "joints": [new[j] for j in g["skins"][s]["joints"]], "inverseBindMatrices": plain(g["skins"][s]["inverseBindMatrices"]),
                       **({"skeleton": new[g["skins"][s]["skeleton"]]} if "skeleton" in g["skins"][s] else {})} for s in skins]
    moves = []
    for a in g.get("animations", []):
        ch, sm = [], []
        for c in a["channels"]:
            if c["target"]["node"] in new:
                q = a["samplers"][c["sampler"]]
                sm.append({**q, "input": plain(q["input"]), "output": plain(q["output"])})
                ch.append({**c, "sampler": len(sm) - 1, "target": {**c["target"], "node": new[c["target"]["node"]]}})
        if ch:
            moves.append({**a, "channels": ch, "samplers": sm})
    if moves:
        r["animations"] = moves
    renumber(g, r, [g["materials"][m] for m in materials])
    r.update(accessors=accessors, bufferViews=views, buffers=[{"byteLength": len(blob), "uri": "x.bin"}])
    return r, bytes(blob)


# ---------------------------------------------------------------- the builder
FLASH = "(E:SIMULATION TIME, second) 3.3 * 1 % 0.5 &lt; if{ 1 } els{ 0.05 }"
WHEELS = ("Wheel_Rotation", "3510798D-EE26-4264-A532-0E81959618BB"), ("Wheel_Orientation", "B4E328E8-6D7B-4EE8-AE90-9B88F69D4545")
GYRO = ("Gyrolight", "E4E328E8-6D7B-4EE8-AE90-9B88F69D4545")


class Builder:
    """Writes the objects into out, a SimObjects/GroundVehicles folder. asobo: the GroundVehicles of MSFS (or None)."""

    def __init__(self, out, asobo=None):
        self.out, self.asobo = Path(out), asobo and Path(asobo)

    def sim_cfg(self, folder, variants, radius=1.5, extra=""):
        blocks = "".join(f"[fltsim.{i}]\ntitle={t}\nmodel={m}\ntexture={x}\n\n" for i, (t, m, x) in enumerate(variants))
        write(self.out / folder / "sim.cfg", SIM_CFG.format(fltsim=blocks, radius=radius, extra=extra))

    def asobo_vehicle(self, src_name, folder, title, texture_dir, wheel, order, extra_anims, extra_beh, flash=None):
        src = self.asobo / src_name
        name = folder.replace("-", "_")
        xml = next((src / "model").glob("*.xml")).read_text(encoding="utf-8")
        cfg = (src / "sim.cfg").read_text(encoding="utf-8", errors="replace")
        dst = self.out / folder
        anim = next((src / "animation").glob("*.gltf"))
        copy_model(anim, dst / "animation" / f"{name}_anim.gltf")
        lods = []
        for i, (size, f) in enumerate(re.findall(r'(?i)minSize="([\d.]+)" ModelFile="([^"]+)"', xml)):
            copy_model(src / "model" / f, dst / "model" / f"{name}_LOD{i}.gltf",
                       (lambda g, d: add_flashers(g, *flash)) if flash and i < 3 else None)
            lods.append((size, f"{name}_LOD{i}.gltf", f"{name}_anim.gltf"))
        anims = "".join(f'\t<Animation name="{n}" guid="{g}" type="Standard"/>\n' for n, g in (*WHEELS, GYRO, *extra_anims))
        lamp = lambda var, code: tpl("ASOBO_GT_Update", FREQUENCY=1, UPDATE_CODE=f"{code} (&gt;A:LIGHT {var} INTENSITY, percent over 100)")
        beh = comp("Wheels", tpl("ASOBO_Wheel_Roll", ANIM_NAME="Wheel_Rotation", WHEEL_RADIUS=wheel)
                   + tpl("ASOBO_Wheel_Turn", ANIM_NAME="Wheel_Orientation", ORDER_MULTIPLIER=order, PERCENT_PER_SECOND=50), False)
        beh += comp("Gyro", loop_anim("Gyrolight", 100, 100), False)
        for var, code in (("GYROLIGHT", "1"), ("HEADLIGHT", NIGHT), ("BACKLIGHT", NIGHT)):
            beh += comp("Lamp_" + var, lamp(var, code), False)
        write(dst / "model" / f"{name}.xml", model_xml(name, lods, beh + extra_beh, anims, ("Asobo\\Misc\\GroundVehicles.xml",)))
        write(dst / "model" / "model.CFG", f"[models]\nnormal={name}.xml\n")
        for d in ([src / "TEXTURE"] + ([src / texture_dir] if texture_dir else [])):
            for f in d.iterdir():
                if ".DDS" in f.name.upper():
                    (dst / "texture").mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, dst / "texture" / f.name)
        lights = cfg[cfg.index("[LIGHTS]"):]
        self.sim_cfg(folder, [(title, "", "")], extra="\n" + lights.strip() + "\n")

    # ---------------------------------------------------------------- everything
    def jobs(self):
        """[(kind of vehicle in engine.py, function)]."""
        out = []
        if self.asobo:
            cannon = comp("Cannon_Aim", tpl("ASOBO_GT_Anim_Code", ANIM_NAME="Cannon", ANIM_LENGTH=100, ANIM_LAG=35,
                                            ANIM_CODE=f"{STATE} 1 &lt; if{{ 50 }} els{{ {STATE} 1 - 100 min }}"), False)
            lift = comp("Stairs", tpl("ASOBO_GT_Anim_Code", ANIM_NAME="Elevation", ANIM_LENGTH=100, ANIM_CODE=f"{STATE} 100 min 0 max")
                        + tpl("ASOBO_GT_Anim_Code", ANIM_NAME="Deployment", ANIM_LENGTH=100, ANIM_CODE=f"{STATE} 100 - 100 min 0 max"), False)
            a = self.asobo_vehicle
            out += [
                ("crash", lambda: a("ASO_Firetruck02", "mx-crash-tender", "MX Crash Tender", None, 0.528, -1, [("Cannon", "CB0FA303-8E26-41B0-999D-053DEB1375EA")], cannon)),
                ("stairs", lambda: a("ASO_Boarding_Stairs", "mx-stairs", "MX Stairs", None, 0.395, 1,
                                     [("Elevation", "B1A32A06-E07E-4A22-BC66-F84909212551"), ("Deployment", "7E3277FA-2C54-4BA1-8906-9D5DAC4C9B59")], lift)),
                ("ops", lambda: a("ASO_Operation_Truck", "mx-airport-ops", "MX Airport Ops", "texture.Yellow", 0.364, -1, [], "")),
            ]
        return out

    def build(self, progress=lambda done, of: None):
        """Makes everything there is a source for. Returns {"made": kinds, "failed": reasons}."""
        made, failed, jobs = set(), [], self.jobs()
        for i, (kind, job) in enumerate(jobs):
            progress(i, len(jobs))
            try:
                job()
                made.add(kind)
            except (OSError, ValueError, KeyError, AttributeError, StopIteration, IndexError, struct.error) as ex:
                failed.append(f"{kind}: {type(ex).__name__} {ex}")
        return {"made": sorted(made), "failed": failed}


# ---------------------------------------------------------------- what is installed on this PC
def simulators():
    """[(2020 or 2024, packages folder)] of every MSFS installed here."""
    local, roaming, out = os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", ""), []
    for year, p in ((2020, Path(local) / "Packages" / "Microsoft.FlightSimulator_8wekyb3d8bbwe" / "LocalCache"), (2020, Path(roaming) / "Microsoft Flight Simulator"),
                    (2024, Path(local) / "Packages" / "Microsoft.Limitless_8wekyb3d8bbwe" / "LocalCache"), (2024, Path(roaming) / "Microsoft Flight Simulator 2024")):
        cfg = p / "UserCfg.opt"
        if cfg.is_file():
            m = re.search(r'InstalledPackagesPath\s+"([^"]+)"', cfg.read_text(encoding="utf-8", errors="ignore"))
            if m and Path(m.group(1)).is_dir():
                out.append((year, Path(m.group(1))))
    return out


def community(root):
    """The Community folder that is really used. Some keep it elsewhere (MSFS 2024 allows it): this program lies in it, so the vehicles belong beside it."""
    usual = root / "Community"
    own = Path(sys.executable).resolve().parents[2] if getattr(sys, "frozen", False) else None
    if own and (own / OWN / "manifest.json").is_file() and not (usual / OWN).exists() and not any((r / "Community" / OWN).exists() for _, r in simulators()):
        return own
    try:
        return Path(os.path.realpath(usual))        # a link to another drive: work in the real folder, not through the link
    except OSError:
        return usual


def passengers(root):
    """Titles of GSX's walking passengers with their frame ranges, read from its own sim.cfg files. Nothing is copied."""
    out = []
    for cfg in (c for d in dict.fromkeys((root / "Community", community(root))) for c in d.glob("fsdreamteam-passengers*/SimObjects/GroundVehicles/*/sim.cfg")) if root else ():
        import motion
        try:
            text = cfg.read_text(errors="replace")
        except OSError:
            continue
        for block in re.split(r"(?i)\[fltsim\.\d+\]", text)[1:]:
            row = motion.passenger(block)
            if row:
                out.append(row)
    return out


def seated(root):
    """GSX has each of its passengers sitting, too: {title: (title of that one, None, how far ahead of its middle the back is, how high the seat and the head are)}. Only those whose
    file says clearly where they are, and no children."""
    out = {}
    for cfg in (c for d in dict.fromkeys((root / "Community", community(root))) for c in d.glob("fsdreamteam-passengers*/SimObjects/GroundVehicles/*/sim.cfg")) if root else ():
        try:
            text = cfg.read_text(errors="replace")
        except OSError:
            continue
        for t, model in re.findall(r"(?im)^\s*title\s*=\s*(\S+_SEATED)\s*$\s*^\s*model\s*=\s*(\S+)\s*$", text):
            try:
                g = json.loads(min((cfg.parent / f"model.{model}").glob("*.gltf"), key=lambda f: f.name).read_text(encoding="utf-8"))
                body = max((g["accessors"][p["attributes"]["POSITION"]] for m in g["meshes"] for p in m["primitives"]), key=lambda a: a["count"])
                (_, y, z), (_, top, front) = body["min"], body["max"]
            except (OSError, ValueError, KeyError):
                continue
            if y < 0.1 and 1.25 < top < 1.6 and 0.6 < front - z < 1.15:
                out[t[:-7]] = (t, None, round(z, 3), 0.38, round(top, 2))
    return out


def sim_running():
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, errors="replace", creationflags=0x08000000).stdout.lower()
    except OSError:
        return False
    return "flightsimulator" in out


class Garage:
    """The package that is made on this PC, in the Community folders: see the top of this file. For the version to share."""
    NAME = "msfs-emergency-vehicles"

    def __init__(self, version=""):
        self.version, self.busy, self.error, self.part = version, False, "", 0
        self.look()

    def look(self):
        sims = simulators()
        base = next((d for _, r in sims for d in r.glob("Official*/*/asobo-simobjects-vehicles*/SimObjects/GroundVehicles") if (d / "ASO_Boarding_Stairs").is_dir()), None)
        self.sims = [{"year": y, "root": r, "gsx": bool(passengers(r)) or any(any(d.glob("fsdreamteam-gsx-pro*")) for d in (r / "Community", community(r))), "base": base, "made": self.mark(r)}
                     for y, r in sims]
        return self

    def mark(self, root):
        try:
            return json.loads((community(root) / self.NAME / MARK).read_text(encoding="utf-8"))
        except (OSError, ValueError) as ex:
            d = community(root) / self.NAME / "SimObjects" / "GroundVehicles"
            try:
                there = {p.name.split("-", 1)[1] for p in d.iterdir()}
            except OSError as why:
                if not isinstance(why, FileNotFoundError):
                    log.warning("vehicles: %s", why)
                return None
            log.warning("vehicles: the note about them cannot be read (%s), going by the folders", ex)
            if not there & {"crash-tender", "stairs", "airport-ops", "passengers", "ambulance"}:
                return None
            return {"made": [k for k, n in (("crash", "crash-tender"), ("stairs", "stairs"), ("ops", "airport-ops")) if n in there],
                    "failed": [], "version": self.version, "content": 1}

    def made(self, year=None):
        """What was made for this simulator (or for any of them, while none is connected). Made by an older version, it has other names: not usable."""
        return next((s["made"] for s in self.sims if s["made"] and s["made"].get("content", 1) >= CONTENT and year in (None, s["year"])), None)

    def dressed(self, year=None):
        """{"cuffed": [...]}: the passengers made for this simulator."""
        s = next((s for s in self.sims if s["made"] and year in (None, s["year"])), None)
        if not s:
            return {"cuffed": [], "motion": {}}
        out = community(s["root"]) / self.NAME / "SimObjects" / "GroundVehicles"
        src = dressed.source(s["root"], community(s["root"]))
        return {**dressed.known(out), "motion": retarget.known(src, out)}

    def ready(self):
        """Where there is something to make them from."""
        return [s for s in self.sims if s["base"] or s["gsx"]]

    def snapshot(self):
        return {"busy": self.busy, "part": self.part, "error": self.error, "ready": bool(self.ready()),
                "sims": [{"year": s["year"], "gsx": s["gsx"], "base": bool(s["base"]), "made": bool(s["made"]),
                          "old": bool(s["made"] and s["made"].get("version") != self.version),
                          "motion": self.moves(s), "lacks": self.lacks(s),
                          "remake": bool(s["made"] and s["made"].get("content", 1) < CONTENT)} for s in self.sims]}

    @staticmethod
    def moves(s):
        """How many passengers of GSX got our own movements when the extras were made. None: that was before there were any (4.1.1)."""
        return ((s["made"] or {}).get("passengers") or {}).get("known", {}).get("motion")

    def lacks(self, s):
        """The extras still work, but making them once more brings the new movements: worth telling."""
        info = (s["made"] or {}).get("passengers") or {}
        return bool(s["made"] and s["gsx"] and s["made"].get("content", 1) >= CONTENT
                    and (self.moves(s) is None or info.get("motion_revision") != retarget.REVISION))

    def make(self):
        """Takes some seconds. Raises ValueError with a sentence for the user."""
        self.look()
        if not self.ready():
            raise ValueError("Neither MSFS's own vehicles nor GSX were found on this PC: there is nothing to make them from")
        if sim_running():
            raise ValueError("Close the simulator first: it only finds new objects when it starts")
        first = None
        for s in self.ready():
            to = community(s["root"]) / self.NAME
            if to.exists() and not (to / MARK).exists() and not self.mark(s["root"]):
                raise ValueError(f"{to} was not made by this program; move it away first")
            new = to.with_name(self.NAME + ".new")          # in the same place: moved from another drive it would keep the wrong permissions
            if new.exists():
                shutil.rmtree(new)
            try:
                if first:
                    shutil.copytree(first, new)
                else:
                    self.fill(new, s)
                self.dress(new, s)                      # GSX's passengers are different files in each simulator
                if to.exists():
                    shutil.rmtree(to)
                shutil.move(new, to)
            finally:
                if new.exists():
                    shutil.rmtree(new, ignore_errors=True)
            if not self.mark(s["root"]):
                raise ValueError(f"The extras were made, but {to} is not there or cannot be read (really {os.path.realpath(to)}). An add-on manager or antivirus program may have moved it")
            first = first or to
        self.look()

    def fill(self, new, s):
        out = new / "SimObjects" / "GroundVehicles"
        out.mkdir(parents=True)

        def progress(done, of):
            self.part = round(60 * done / of)
        r = Builder(out, s["base"]).build(progress)
        if s["base"] and not r["made"]:
            raise ValueError("MSFS's own vehicles are different from what is expected: " + "; ".join(r["failed"][:3]))
        (new / MARK).write_text(json.dumps({**r, "version": self.version, "content": CONTENT}, indent=1), encoding="utf-8")

    def dress(self, new, s):
        """Passengers in handcuffs, from the ones of GSX. Without them the mod uses GSX's as they are. Finishes the package."""
        out = new / "SimObjects" / "GroundVehicles"
        self.part = 60
        shutil.rmtree(out / dressed.FOLDER, ignore_errors=True)
        # A previous simulator's locally bound motions cannot be reused.
        shutil.rmtree(out / retarget.FOLDER, ignore_errors=True)
        src, lost = dressed.source(s["root"], community(s["root"])), []
        try:
            lost = dressed.make(src, out, strip, write, SIM_CFG, guid) if src else ["GSX's walking passengers were not found"]
        except OSError as ex:
            lost = [f"passengers: {ex}"]
        if lost:
            log.warning("passengers: %s", "; ".join(lost))
        note = json.loads((new / MARK).read_text(encoding="utf-8"))
        def progress(i, total):
            self.part = 66 + round(33*i/total)
        try:
            bound, skipped = retarget.make(src, out, write, SIM_CFG, guid, progress)
        except OSError as ex:
            bound, skipped = {}, [str(ex)]
        if skipped:
            log.warning("motion: %s", "; ".join(skipped))
        note["passengers"] = {"motion_revision": retarget.REVISION, "known": {**{k: len(v) for k,v in dressed.known(out).items()}, "motion": len(bound)}, "failed": lost+skipped}
        (new / MARK).write_text(json.dumps(note, indent=1), encoding="utf-8")
        layout(new, "MSFS Emergency vehicles", self.version)

    def remove(self):
        if sim_running():
            raise ValueError("Close the simulator first")
        for s in self.sims:
            to = community(s["root"]) / self.NAME
            if (to / MARK).exists():
                shutil.rmtree(to)
        self.look()


def layout(folder, title, version):
    """layout.json and manifest.json of a package."""
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p.name not in ("layout.json", "manifest.json", MARK))
    (folder / "layout.json").write_text(json.dumps({"content": [{"path": p.relative_to(folder).as_posix(), "size": p.stat().st_size,
                                                                 "date": int(p.stat().st_mtime * 10_000_000) + 116444736000000000} for p in files]}, indent=1))
    total = sum(p.stat().st_size for p in files) + (folder / "layout.json").stat().st_size
    (folder / "manifest.json").write_text(json.dumps({
        "dependencies": [], "content_type": "SIMOBJECT", "title": title, "manufacturer": "", "creator": "Made on this PC, do not share", "package_version": version,
        "minimum_game_version": "1.35.21", "release_notes": {"neutral": {"LastUpdate": "", "OlderHistory": ""}}, "total_package_size": f"{total:020d}"}, indent=2))
