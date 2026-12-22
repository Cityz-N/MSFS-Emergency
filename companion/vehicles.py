"""Makes the vehicles and people from files that are already on this PC: the HPG H145 Action Pack, and MSFS's own crash tender,
stairs and airport truck. Those files are only read. Meshes and textures stay their makers'; titles, behaviours (lights, walk
cycles, cannon, stairs) and roof flashers are ours. What comes out holds their content: it is for this PC only, never to be shared.

Every object is driven by one settable variable, WAGON FRONT LINK ORIENTATION ("state" below):
    people       0 stand, 1 walk, 2 run (policeman); crew adds 10 x load: 1 bag, 2 patient lying, 3 patient packed
    injured      0 on the back, 1 packed in a soft stretcher, 2 on the side
    crash tender 0 cannon ahead, 1..101 cannon full left .. full right
    stairs       0..100 tilt up, 100..200 extend
"""
from __future__ import annotations

import filecmp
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

CONTENT = 10    # raise it when what is made changes (models, water): vehicles made with a lower number have to be made again. 9: 2.0.0, lighter water and fire, rafts, passengers in handcuffs and with life vests. 10: 2.0.1, fire and smoke with a third of the surface
WATER = Path(__file__).resolve().parent / "data" / "water"        # our own water, fire and slides, ready made: only in the version to share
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


PLAIN = {"hair": (0.05, 0.03, 0.02), "clothes": (0.75, 0.75, 0.72)}          # instead of a texture that is not on this PC


class Textures:
    """Finds textures by name in the HPG packages and copies them (with their .json) next to the model, or into a folder that many models share."""

    def __init__(self, roots):
        self.index, self.shared = {}, {}
        for r in roots:
            for d, _, files in os.walk(r):
                for f in files:
                    if f.upper().endswith(".DDS"):
                        self.index.setdefault(f.upper(), []).append(Path(d) / f)
        self.missing = []

    def find(self, name, prefer=()):
        return next((p / name for p in prefer if (p / name).exists()), None) or next(iter(self.index.get(name.upper(), [])), None)

    def copy(self, gltf: dict, dest: Path, prefer=(), share=None):
        dest.mkdir(parents=True, exist_ok=True)
        if share:
            share.mkdir(parents=True, exist_ok=True)
            write(dest / "texture.CFG", f"[fltsim]\nfallback.1=..\\..\\{share.parent.name}\\texture\n")
        for im in gltf.get("images", []):
            name = im["uri"].upper()
            found, to = self.find(name, prefer), dest
            if not found:
                self.missing.append(f"{dest.parent.name}: {name}")
                continue
            if share:
                first = self.shared.setdefault(name, found)
                if first == found or filecmp.cmp(first, found, False):
                    to = share
            if (to / name).exists():
                continue
            shutil.copyfile(found, to / name)
            side = found.with_name(found.name + ".json")
            if side.exists():
                shutil.copyfile(side, to / (name + ".json"))

    def plain(self, g, prefer=()):
        """Materials whose textures are not on this PC (some belong to the H145 itself) get a plain colour."""
        names = [g["images"][t["extensions"]["MSFT_texture_dds"]["source"]]["uri"] for t in g.get("textures", [])]
        lost, out = {i for i, n in enumerate(names) if not self.find(n, prefer)}, []
        for m in g.get("materials", []):
            if lost & set(used(m)):
                colour = next((c for k, c in PLAIN.items() if k in m["name"].lower()), (0.3, 0.3, 0.3))
                glass = m.get("alphaMode") == "BLEND" and "hair" not in m["name"].lower()
                m = {"name": m["name"], **({"alphaMode": "BLEND"} if glass else {}), **({"doubleSided": True} if m.get("doubleSided") else {}),
                     "pbrMetallicRoughness": {"baseColorFactor": [*colour, 0.15 if glass else 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.2 if glass else 0.7}}
            out.append(m)
        if lost:
            renumber(g, g, out)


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
    """Writes the objects into out/SimObjects/GroundVehicles style folders. hpg: its Simobjects/Airplanes, asobo: GroundVehicles of MSFS (or None)."""

    def __init__(self, out, hpg, asobo, more=()):
        self.out, self.hpg, self.asobo, self.tex = Path(out), Path(hpg), asobo and Path(asobo), Textures([hpg, *more])
        self.shared = self.out / "me-shared" / "texture"

    def sim_cfg(self, folder, variants, radius=1.5, extra=""):
        blocks = "".join(f"[fltsim.{i}]\ntitle={t}\nmodel={m}\ntexture={x}\n\n" for i, (t, m, x) in enumerate(variants))
        write(self.out / folder / "sim.cfg", SIM_CFG.format(fltsim=blocks, radius=radius, extra=extra))

    def hpg_vehicle(self, short, folder, title, lights_node, spots, colours, textures=("",), lamps=None):
        src = self.hpg / f"hpg-airbus-h145-{short}"
        name = folder.replace("-", "_")
        g = copy_model(src / "model" / "H145_GenericVehicle.gltf", self.out / folder / "model" / f"{name}.gltf",
                       lambda g, d: add_flashers(g, spots, colours))
        beh = comp(lights_node, tpl("ASOBO_GT_Material_Emissive_Code", EMISSIVE_CODE=lamps or FLASH)) if lights_node else ""
        write(self.out / folder / "model" / f"{name}.xml", model_xml(name, [(0, f"{name}.gltf", None)], beh))
        write(self.out / folder / "model" / "model.CFG", f"[models]\nnormal={name}.xml\n")
        self.tex.copy(g, self.out / folder / "texture", [src / "texture"])
        variants = []
        for t in textures:
            variants.append((title + (f" {t.title()}" if t else ""), "", t))
            if t:
                d = self.out / folder / f"texture.{t}"
                d.mkdir(parents=True, exist_ok=True)
                for f in (src / f"texture.{t}").iterdir():
                    if f.suffix.upper() in (".DDS", ".JSON") and "thumb" not in f.name.lower():
                        shutil.copyfile(f, d / f.name.upper().replace(".DDS.JSON", ".DDS.json"))
                write(d / "texture.CFG", "[fltsim]\nfallback.1=..\\texture\n")
        self.sim_cfg(folder, variants)

    def person(self, short, model_dir, folder, title, texture_dirs):
        src = self.hpg / f"hpg-airbus-h145-{short}"
        name = folder.replace("-", "_")
        xml = (src / model_dir / "H145_Human.xml").read_text(encoding="utf-8")
        lods = re.findall(r'minSize="([\d.]+)" ModelFile="([^"]+)"', xml)
        out_lods = []
        prefer = [self.hpg / t for t in texture_dirs]
        for i, (size, f) in enumerate(lods):
            gg = copy_model(src / model_dir / f, self.out / folder / "model" / f"{name}_LOD{i}.gltf", lambda g, d: self.tex.plain(g, prefer))
            self.tex.copy(gg, self.out / folder / "texture", prefer, self.shared)
            out_lods.append((size, f"{name}_LOD{i}.gltf", None))
        body = re.search(r"<Behaviors>(.*)</Behaviors>", xml, re.S).group(1)
        body = re.sub(r"\s*<Include [^>]*/>", "", body)
        body = body.replace("(A:GENERAL ENG THROTTLE LEVER POSITION:1, percent) near", f"{STATE} near 10 %")
        body = body.replace("(A:SPOILERS LEFT POSITION, percent) near", f"{STATE} near 10 / flr")
        # HPG's own code steps these frames through variables; let them run by themselves instead
        body, n = re.subn(r"<ANIM_LAG>0</ANIM_LAG>\s*<ANIM_CODE>(?:\(L:\w+, number\)|30 \(A:ANIMATION DELTA TIME, seconds\)[^<]*)</ANIM_CODE>",
                          "<ANIM_DELTA>1</ANIM_DELTA><ANIM_WRAP>1</ANIM_WRAP>"
                          "<ANIM_CODE>(A:ANIMATION DELTA TIME,seconds) 30 *</ANIM_CODE>", body)
        if "(L:" in body or "THROTTLE" in body or not n:
            raise ValueError(f"{short}: unexpected behaviour code in {src / model_dir}")
        write(self.out / folder / "model" / f"{name}.xml", model_xml(name, out_lods, body + "\n"))
        write(self.out / folder / "model" / "model.CFG", f"[models]\nnormal={name}.xml\n")
        self.sim_cfg(folder, [(title, "", "")], radius=0.3)

    def figure(self, short, model, folder, title, keep, behaviours, texture_dirs, drop=(), edit=None, size=2.5, radius=0.3):
        """One person or thing cut out of a model that holds several."""
        src, name = self.hpg / f"hpg-airbus-h145-{short}" / model, folder.replace("-", "_")
        g, data = strip(json.loads(src.read_text(encoding="utf-8")), src.with_suffix(".bin").read_bytes(), keep, drop)
        prefer = [self.hpg / f"hpg-airbus-h145-{t}" for t in texture_dirs]
        self.tex.plain(g, prefer)
        if edit:
            edit(g)
        g["asset"]["extensions"]["ASOBO_asset_optimized"].update(BoundingBoxMin=[-size, -0.3, -size], BoundingBoxMax=[size, size, size])
        g["buffers"][0]["uri"] = f"{name}.bin"
        to = self.out / folder / "model"
        to.mkdir(parents=True, exist_ok=True)
        (to / f"{name}.gltf").write_text(json.dumps(g, separators=(",", ":")), encoding="utf-8")
        (to / f"{name}.bin").write_bytes(data)
        write(to / f"{name}.xml", model_xml(name, [(0, f"{name}.gltf", None)], behaviours))
        write(to / "model.CFG", f"[models]\nnormal={name}.xml\n")
        self.tex.copy(g, self.out / folder / "texture", prefer, self.shared)
        self.sim_cfg(folder, [(title, "", "")], radius=radius)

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
        """[(what it is for, function)]. "what" is a kind of vehicle in engine.py, or "people"."""
        v, p, f = self.hpg_vehicle, self.person, self.figure
        seen = lambda n: tpl("ASOBO_GT_Visibility_Code", VISIBILITY_CODE=f"{STATE} near {n} ==")
        night = tpl("ASOBO_GT_Visibility_Code", VISIBILITY_CODE=NIGHT)            # the work light is only put up in the dark

        def lamp(g):
            for n in g["nodes"]:
                if "ASOBO_macro_light" in n.get("extensions", {}):
                    n["extensions"]["ASOBO_macro_light"]["day_night_cycle"] = True          # on at night only
        out = [
            ("engine", lambda: v("firetruck", "me-fire-engine", "ME Fire Engine", "PROP_FIRETRUCK_STREET_LIGHTS",
                                 [(0.5, 2.62, 3.33), (-0.5, 2.62, 3.33), (0.99, 2.5, -4.05), (-0.99, 2.5, -4.05)], [BLUE, RED], ("", "YELLOW", "BLUE"))),
            ("ambulance", lambda: v("ambulance", "me-ambulance", "ME Ambulance", "PROP_AMBULANCE_LIGHTS",
                                    [(0.5, 2.5, 1.05), (-0.5, 2.5, 1.05), (1.1, 2.5, -3.2), (-1.1, 2.5, -3.2)], [BLUE, BLUE])),
            ("police", lambda: v("police-car", "me-police", "ME Police Car", "PROP_POLICECAR_LIGHTS", [(0.41, 1.95, -1.1), (-0.41, 1.95, -1.1)], [BLUE, RED])),
            ("command", lambda: v("car-raptor", "me-command", "ME Command Car", None, [(0.45, 1.93, -0.3), (-0.45, 1.93, -0.3)], [BLUE, RED])),
            ("bus", lambda: v("citybus", "me-bus", "ME Passenger Bus", None, [], [AMBER])),
            ("engineer", lambda: v("van", "me-service-van", "ME Service Van", "postvan_lights", [(0.45, 2.12, 0.5), (-0.45, 2.12, 0.5)], [AMBER], lamps=f"{NIGHT} if{{ 200 }} els{{ 0 }}")),
            ("people", lambda: p("policeman", "model", "me-policeman", "ME Policeman", ["hpg-airbus-h145-policeman/texture"])),
            ("people", lambda: p("human-ff-1", "model.FIREMAN", "me-firefighter", "ME Firefighter",
                                 ["hpg-airbus-h145-human-ff-1/texture.FIREMAN1", "hpg-airbus-h145-human-ff-1/texture", "hpg-airbus-h145-fire/texture"])),
            ("people", lambda: p("human-ff-1", "model", "me-paramedic", "ME Paramedic",
                                 ["hpg-airbus-h145-human-ff-1/texture.MEDIC", "hpg-airbus-h145-human-ff-1/texture", "hpg-airbus-h145-ems/texture"])),
            ("people", lambda: p("human-ff-1", "model.HARDHAT", "me-engineer", "ME Engineer", ["hpg-airbus-h145-human-ff-1/texture", "hpg-airbus-h145-fire/texture"])),
            ("people", lambda: p("human-ff-2", "model", "me-engineer-2", "ME Engineer 2", ["hpg-airbus-h145-human-ff-2/texture", "hpg-airbus-h145-fire/texture"])),
            ("people", lambda: p("medic", "model", "me-medics", "ME Medics",
                                 ["hpg-airbus-h145-medic/texture", "hpg-airbus-h145-human-ff-1/texture.MEDIC", "hpg-airbus-h145-ems/texture"])),
            ("people", lambda: f("crew", "model/H145_Human.gltf", "me-medic-kneeling", "ME Medic Kneeling", ["HEMS_CROUCHING_AXIS"],
                                 comp("HEMS_CROUCHING_ARMATURE", loop_anim("HEMS_CROUCHING_ARMATURE", 299)), ["ems/texture", "human-ff-1/texture.MEDIC"], drop=["HEMS_CROUCHING_AXIS_MEDKIT_BAG_BACKPACK", "HEMS_CROUCHING_HARNESS"])),
            ("people", lambda: f("injured-human", "model/H145_Human.gltf", "me-injured", "ME Injured", ["FALLEN_PATIENT_1_AXIS", "FALLEN_PATIENT_2_AXIS", "FALLEN_PATIENT_SOFT_STRETCHER_AXIS"],
                                 comp("FALLEN_PATIENT_2_AXIS", seen(0)) + comp("FALLEN_PATIENT_SOFT_STRETCHER_AXIS", seen(1)) + comp("FALLEN_PATIENT_1_AXIS", seen(2))
                                 + comp("FALLEN_PATIENT_1_ARMATURE", loop_anim("FALLEN_PATIENT_1_ARMATURE", 46)) + comp("FALLEN_PATIENT_2_ARMATURE", loop_anim("FALLEN_PATIENT_2_ARMATURE", 171)),
                                 ["injured-human/texture", "ems/texture"], drop=["HEAD_CLOSED_EYES"])),
            ("people", lambda: f("medkitbag", "model/H145_Object.gltf", "me-medical-bag", "ME Medical Bag", ["MEDKITBAG_STANDING"], "", ["medkitbag/texture"], size=1.0)),
            ("people", lambda: f("fireext", "model/H145_GenericVehicle.gltf", "me-extinguisher", "ME Extinguisher", ["Fire_Extinguisher_1"], "", ["fireext/texture"], size=1.0)),
            ("people", lambda: f("worklight", "model/H145_Object.gltf", "me-work-light", "ME Work Light", ["WORKLIGHT_EMITTER", "Industrial Light Glass", "WORKLIGHT_LIGHT_2"],
                                 comp("WORKLIGHT_EMITTER", tpl("ASOBO_GT_Material_Emissive_Code", EMISSIVE_CODE=f"{NIGHT} if{{ 400 }} els{{ 0 }}") + night)
                                 + comp("Industrial Light Glass", night) + comp("WORKLIGHT_LIGHT_2", night), ["worklight/texture"], edit=lamp, size=3.0)),
        ]
        if self.asobo:
            cannon = comp("Cannon_Aim", tpl("ASOBO_GT_Anim_Code", ANIM_NAME="Cannon", ANIM_LENGTH=100, ANIM_LAG=35,
                                            ANIM_CODE=f"{STATE} 1 &lt; if{{ 50 }} els{{ {STATE} 1 - 100 min }}"), False)
            lift = comp("Stairs", tpl("ASOBO_GT_Anim_Code", ANIM_NAME="Elevation", ANIM_LENGTH=100, ANIM_CODE=f"{STATE} 100 min 0 max")
                        + tpl("ASOBO_GT_Anim_Code", ANIM_NAME="Deployment", ANIM_LENGTH=100, ANIM_CODE=f"{STATE} 100 - 100 min 0 max"), False)
            a = self.asobo_vehicle
            out += [
                ("crash", lambda: a("ASO_Firetruck02", "me-crash-tender", "ME Crash Tender", None, 0.528, -1, [("Cannon", "CB0FA303-8E26-41B0-999D-053DEB1375EA")], cannon)),
                ("stairs", lambda: a("ASO_Boarding_Stairs", "me-stairs", "ME Stairs", None, 0.395, 1,
                                     [("Elevation", "B1A32A06-E07E-4A22-BC66-F84909212551"), ("Deployment", "7E3277FA-2C54-4BA1-8906-9D5DAC4C9B59")], lift)),
                ("ops", lambda: a("ASO_Operation_Truck", "me-airport-ops", "ME Airport Ops", "texture.Yellow", 0.364, -1, [], "")),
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
        return {"made": sorted(made), "failed": failed + [f"texture {t}" for t in self.tex.missing]}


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


def action_pack(folder):
    """(its Simobjects/Airplanes, build number) if the folder is the H145 Action Pack, or holds it."""
    folder = Path(folder)
    try:
        for d in (folder, *(x for x in folder.iterdir() if x.is_dir())):
            a = d / "Simobjects" / "Airplanes"
            if (a / "hpg-airbus-h145-firetruck").is_dir() and (a / "hpg-airbus-h145-medic").is_dir():
                return a, max([int(m.group(1)) for f in d.glob("Version_*.txt") if (m := re.match(r"Version_(\d+)", f.name))], default=0)
    except OSError:
        pass
    return None


def passengers(root):
    """Titles of GSX's walking passengers with their frame ranges, read from its own sim.cfg files. Nothing is copied."""
    out = []
    for cfg in (c for d in dict.fromkeys((root / "Community", community(root))) for c in d.glob("fsdreamteam-passengers*/SimObjects/GroundVehicles/*/sim.cfg")) if root else ():
        text = cfg.read_text(errors="replace")
        for block in re.split(r"(?i)\[fltsim\.\d+\]", text)[1:]:
            t = re.search(r"(?im)^\s*title\s*=\s*(.+?)\s*$", block)
            w = re.search(r"(?im)^\s*couatl\.anim_jetwaypassenger_walk\.0\s*=\s*(\d+)\s+(\d+)", block)
            i = re.search(r"(?im)^\s*couatl\.anim_\w*(?:idle|stand)\w*(?:\.\d+)?\s*=\s*(\d+)\s+(\d+)", block)
            b = re.search(r"(?im)^\s*couatl\.anim_\w+\.\d+\s*=\s*(\d+)\s+(\d+)[^\n]*stoop_inside", block)        # bent at the hips: how they sit on a slide
            if t and w:
                out.append({"title": t.group(1).strip('"'), "walk": (int(w.group(1)), int(w.group(2))),
                            "idle": (int(i.group(1)), int(i.group(2))) if i else None,
                            "stoop": (int(b.group(1)) + int(b.group(2))) // 2 if b else None})
    return out


def sim_running():
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, errors="replace", creationflags=0x08000000).stdout.lower()
    except OSError:
        return False
    return "flightsimulator" in out


class Garage:
    """The vehicles package in the Community folders, for the version that does not bring the vehicles itself."""
    NAME = "msfs-emergency-vehicles"

    def __init__(self, folder="", version=""):
        self.folder, self.version, self.busy, self.error, self.part = folder, version, False, "", 0
        self.look()

    def look(self):
        sims, pack = simulators(), action_pack(self.folder) if self.folder else None
        packs = {y: action_pack(community(r)) or action_pack(r / "Community") for y, r in sims}
        other = pack or next((p for p in packs.values() if p), None)
        base = next((d for _, r in sims for d in r.glob("Official*/*/asobo-simobjects-vehicles*/SimObjects/GroundVehicles") if (d / "ASO_Boarding_Stairs").is_dir()), None)
        self.sims = []
        for y, r in sims:
            p = packs[y] or other
            self.sims.append({"year": y, "root": r, "pack": p, "gsx": bool(passengers(r)) or any(any(d.glob("fsdreamteam-gsx-pro*")) for d in (r / "Community", community(r))), "base": base, "made": self.mark(r)})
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
            if "ambulance" not in there and "fire-engine" not in there and "paramedic" not in there:
                return None
            return {"made": ["ambulance", "bus", "command", "engine", "engineer", "people", "police"] + [k for k, n in (("crash", "crash-tender"), ("stairs", "stairs"), ("ops", "airport-ops")) if n in there],
                    "failed": [], "version": self.version, "content": 1}

    def made(self, year=None):
        """What was made for this simulator (or for any of them, while none is connected)."""
        return next((s["made"] for s in self.sims if s["made"] and year in (None, s["year"])), None)

    def dressed(self, year=None):
        """{"cuffed": [...], "vest": [...]}: the passengers made for this simulator."""
        s = next((s for s in self.sims if s["made"] and year in (None, s["year"])), None)
        return dressed.known(community(s["root"]) / self.NAME / "SimObjects" / "GroundVehicles") if s else {"cuffed": [], "vest": []}

    def ready(self):
        return [s for s in self.sims if s["pack"] and s["gsx"]]

    def snapshot(self):
        return {"busy": self.busy, "part": self.part, "error": self.error, "folder": self.folder, "ready": bool(self.ready()),
                "sims": [{"year": s["year"], "build": s["pack"][1] if s["pack"] else None, "gsx": s["gsx"], "base": bool(s["base"]), "made": bool(s["made"]),
                          "old": bool(s["made"] and s["made"].get("version") != self.version),
                          "remake": bool(s["made"] and s["made"].get("content", 1) < CONTENT)} for s in self.sims]}

    def make(self):
        """Takes a minute. Raises ValueError with a sentence for the user."""
        self.look()
        if not self.ready():
            raise ValueError("The H145 Action Pack and GSX were not both found")
        if sim_running():
            raise ValueError("Close the simulator first: it only finds new vehicles when it starts")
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
                raise ValueError(f"The vehicles were made, but {to} is not there or cannot be read (really {os.path.realpath(to)}). An add-on manager or antivirus program may have moved it")
            first = first or to
        self.look()

    def fill(self, new, s):
        out = new / "SimObjects" / "GroundVehicles"
        out.mkdir(parents=True)
        pack = s["pack"][0]

        def progress(done, of):
            self.part = round(100 * done / of)
        r = Builder(out, pack, s["base"]).build(progress)            # the Action Pack only, not other HPG aircraft: the same people for everybody
        need = {"people", "engine", "ambulance", "police"}
        if not need <= set(r["made"]):
            raise ValueError("This build of the Action Pack is different from what is expected: " + "; ".join(r["failed"][:3]))
        if WATER.is_dir():
            for d in WATER.iterdir():
                shutil.copytree(d, out / d.name)
        (new / MARK).write_text(json.dumps({**r, "version": self.version, "content": CONTENT, "build": s["pack"][1]}, indent=1), encoding="utf-8")

    def dress(self, new, s):
        """Passengers in handcuffs and with life vests, from the ones of GSX. Without them the mod uses GSX's as they are. Finishes the package."""
        out = new / "SimObjects" / "GroundVehicles"
        shutil.rmtree(out / dressed.FOLDER, ignore_errors=True)
        src, lost = dressed.source(s["root"], community(s["root"])), []
        try:
            lost = dressed.make(src, out, strip, write, SIM_CFG, guid) if src else ["GSX's walking passengers were not found"]
        except OSError as ex:
            lost = [f"passengers: {ex}"]
        if lost:
            log.warning("passengers: %s", "; ".join(lost))
        note = json.loads((new / MARK).read_text(encoding="utf-8"))
        note["passengers"] = {"known": {k: len(v) for k, v in dressed.known(out).items()}, "failed": lost}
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
