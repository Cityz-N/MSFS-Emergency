"""Two more sorts of passengers, made on this PC from the ones GSX brings: in handcuffs, and with a life vest on.

GSX's files are only read. The people keep their look (the textures are not even copied: the new models point to GSX's own); what is ours
are the arms' movement, the handcuffs and the vests. Like the vehicles, the result is for this PC only, never to be shared.

    in handcuffs     every movement of the original, with the hands behind the back
    with a vest      every movement of the original, then 60 frames afloat in the water, 15 of sitting down on the floor of a raft and 24 of going under and
                     coming up again. The depth is in the movement: the simulator does not let anything be below the water's surface.
"""
from __future__ import annotations

import json
import math
import re
import struct
from bisect import bisect_right
from pathlib import Path

FOLDER = "mx-passengers"
CUFFED = ("CASUAL_M_0026", "CASUAL_M_0028", "CASUAL_M_0031", "CASUAL_M_0016", "CASUAL_M_0020", "CASUAL_M_0030", "CASUAL_F_0027")
VESTED = ("CASUAL_M_0027", "CASUAL_M_0028", "CASUAL_M_0031", "CASUAL_M_0016", "CASUAL_F_0027", "CASUAL_F_0028", "CASUAL_F_0036", "CASUAL_F_0039", "BUSINESS_M_0027", "BUSINESS_F_0008")
DOWN = 15                                       # frames of sitting down
SWIM = 60                                       # frames of the movement in the water; the last one is like the first
PLUNGE, DIP = 24, 8                             # frames of going into the water, and how many of them go down; then up to where they float
ARM = ("Clavicle", "Upperarm", "Forearm", "Hand")
LEG = ("Thigh", "Calf", "Foot")
YELLOW, DARK, STEEL = (0.95, 0.62, 0.02), (0.03, 0.03, 0.035), (0.55, 0.56, 0.58)


# ---------------------------------------------------------------- turning things
def mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz


def inv(q):
    return -q[0], -q[1], -q[2], q[3]


def rot(q, v):
    x, y, z, w = q
    tx, ty, tz = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return v[0] + w * tx + y * tz - z * ty, v[1] + w * ty + z * tx - x * tz, v[2] + w * tz + x * ty - y * tx


def add(a, b, k=1.0):
    return a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def unit(v):
    n = math.sqrt(dot(v, v)) or 1.0
    return v[0] / n, v[1] / n, v[2] / n


def norm4(q):
    n = math.sqrt(sum(x * x for x in q)) or 1.0
    return tuple(x / n for x in q)


def onto(a, b):
    """The shortest turn from direction a to direction b."""
    a, b = unit(a), unit(b)
    c = dot(a, b)
    if c < -0.9999:
        return (*unit(cross(a, (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0))), 0.0)
    return norm4((*cross(a, b), 1.0 + c))


def about(axis, deg):
    s = math.sin(math.radians(deg) / 2)
    return (*(x * s for x in unit(axis)), math.cos(math.radians(deg) / 2))


# ---------------------------------------------------------------- a model with its movement
SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
CODE = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
MANY = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def rows(g, data, i):
    """An accessor as a list of tuples."""
    a = g["accessors"][i]
    v, n, c = g["bufferViews"][a["bufferView"]], MANY[a["type"]], a["componentType"]
    at, step = v.get("byteOffset", 0) + a.get("byteOffset", 0), v.get("byteStride") or SIZE[c] * n
    f = struct.Struct(f"<{n}{CODE[c]}")
    out = [f.unpack_from(data, at + k * step) for k in range(a["count"])]
    if c == 5122 and a["type"] == "VEC4":       # turns kept as whole numbers
        out = [tuple(x / 32767 for x in r) for r in out]
    return out


class Body:
    """The bones of one passenger and how they move."""

    def __init__(self, g, data, a, adata):
        self.nodes = g["nodes"]
        self.at = {n.get("name"): i for i, n in enumerate(self.nodes)}
        self.up = {c: i for i, n in enumerate(self.nodes) for c in n.get("children", [])}
        self.tracks, self.end = {}, 0.0
        self.anim, self.adata = a, adata
        for x in a["animations"]:
            for c in x["channels"]:
                i, path = self.at.get(a["nodes"][c["target"]["node"]].get("name")), c["target"]["path"]
                s = x["samplers"][c["sampler"]]
                times = [t[0] for t in rows(a, adata, s["input"])]
                self.end = max(self.end, times[-1])
                if i is not None and path != "scale":
                    self.tracks[i, path] = (times, rows(a, adata, s["output"]))
        self.last = round(self.end * 30)
        self.set = {}                           # (bone, frame) -> its turn, worked out here
        self.low = {}                           # frame -> how many metres lower than usual the whole body is

    def value(self, i, path, t):
        got = self.tracks.get((i, path))
        if not got:
            return tuple(self.nodes[i].get(path, (0, 0, 0, 1) if path == "rotation" else (0, 0, 0)))
        times, vals = got
        k = bisect_right(times, t)
        if k == 0:
            return vals[0]
        if k >= len(times):
            return vals[-1]
        a, b, m = vals[k - 1], vals[k], (t - times[k - 1]) / max(1e-6, times[k] - times[k - 1])
        if path == "rotation" and sum(x * y for x, y in zip(a, b)) < 0:
            b = tuple(-x for x in b)
        return tuple(x + (y - x) * m for x, y in zip(a, b))

    def bone(self, name):
        return self.at["CC_Base_" + name]

    def world(self, i, frame, memo):
        """(turn, place) of a bone in that frame."""
        if i not in memo:
            t = min(frame, self.last) / 30
            q, p = self.set.get((i, frame)) or norm4(self.value(i, "rotation", t)), self.value(i, "translation", t)
            if i in self.up:
                uq, u = self.world(self.up[i], frame, memo)
                q, p = mul(uq, q), add(u, rot(uq, p))
            memo[i] = (q, p)
        return memo[i]

    def limb(self, a, b, c, frame, rest, goal, pole, memo):
        """Turns the bones a, b (thigh and calf, or both halves of an arm) so that c, the hand or the foot, comes to `goal`, with the knee or the elbow
        towards `pole`. rest: their turns before that, in their parents. Keeps the new turns in self.set."""
        ia, ib, ic = self.bone(a), self.bone(b), self.bone(c)
        uq, _ = self.world(self.up[ia], frame, memo)
        memo.pop(ia, None)
        start = add(self.world(self.up[ia], frame, memo)[1], rot(uq, self.value(ia, "translation", 0)))
        tb, tc = self.value(ib, "translation", 0), self.value(ic, "translation", 0)
        l1, l2 = math.sqrt(dot(tb, tb)), math.sqrt(dot(tc, tc))
        to = add(goal, start, -1)
        d = math.sqrt(dot(to, to))
        way, d = unit(to), max(abs(l1 - l2) + 0.02, min(l1 + l2 - 0.004, d))
        k = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
        side = unit(add(pole, way, -dot(pole, way)))
        mid, end = add(add(start, way, k), side, math.sqrt(max(0.0, l1 * l1 - k * k))), add(start, way, d)
        q = mul(uq, rest[a])
        q = mul(onto(rot(q, tb), add(mid, start, -1)), q)
        self.set[ia, frame] = norm4(mul(inv(uq), q))
        r = mul(q, rest[b])
        r = mul(onto(rot(r, tc), add(end, mid, -1)), r)
        self.set[ib, frame] = norm4(mul(inv(q), r))
        self.set[ic, frame] = rest[c]
        for i in (ia, ib, ic):
            memo.pop(i, None)
        return end, r

    def rest(self, names, frame=0):
        return {n: norm4(self.value(self.bone(n), "rotation", frame / 30)) for n in names}

    # ------------------------------------------------ writing it down
    def movement(self, frames, name="FSDT_Passenger"):
        """The original movement with our turns in it: (gltf, bin). frames: how many there are now."""
        a = json.loads(json.dumps(self.anim))
        blob = bytearray(self.adata)

        def view(raw, label):
            while len(blob) % 4:
                blob.append(0)
            a["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw), "name": label})
            blob.extend(raw)
            return len(a["bufferViews"]) - 1
        times = [k / 30 for k in range(frames + 1)]
        a["accessors"].append({"bufferView": view(struct.pack(f"<{len(times)}f", *times), "ourTimes"), "componentType": 5126, "count": len(times), "type": "SCALAR", "min": [0.0], "max": [times[-1]]})
        clock = len(a["accessors"]) - 1
        ours = sorted({i for i, _ in self.set})
        by = {n.get("name"): i for i, n in enumerate(a["nodes"])}
        x = a["animations"][0]
        for i in ours:
            node, vals, old = by[self.nodes[i]["name"]], [], None
            for k in range(frames + 1):
                q = self.set.get((i, k)) or norm4(self.value(i, "rotation", min(k, self.last) / 30))
                if old and sum(m * n for m, n in zip(q, old)) < 0:
                    q = tuple(-m for m in q)
                old = q
                vals += q
            a["accessors"].append({"bufferView": view(struct.pack(f"<{len(vals)}f", *vals), "ourTurns"), "componentType": 5126, "count": len(times), "type": "VEC4"})
            x["samplers"].append({"input": clock, "output": len(a["accessors"]) - 1, "interpolation": "LINEAR"})
            for c in x["channels"]:
                if c["target"]["node"] == node and c["target"]["path"] == "rotation":
                    c["sampler"] = len(x["samplers"]) - 1
                    break
            else:
                x["channels"].append({"sampler": len(x["samplers"]) - 1, "target": {"node": node, "path": "rotation"}})
        if self.low:
            i = self.bone("Hip")
            vals = [v for k in range(frames + 1) for x0, y0, z0 in [self.value(i, "translation", min(k, self.last) / 30)] for v in (x0, y0 - self.low.get(k, 0.0), z0)]
            a["accessors"].append({"bufferView": view(struct.pack(f"<{len(vals)}f", *vals), "ourPlaces"), "componentType": 5126, "count": len(times), "type": "VEC3"})
            x["samplers"].append({"input": clock, "output": len(a["accessors"]) - 1, "interpolation": "LINEAR"})
            node = by[self.nodes[i]["name"]]
            x["channels"] = [c for c in x["channels"] if (c["target"]["node"], c["target"]["path"]) != (node, "translation")] + [{"sampler": len(x["samplers"]) - 1, "target": {"node": node, "path": "translation"}}]
        a["buffers"][0]["byteLength"] = len(blob)
        return a, bytes(blob)


# ---------------------------------------------------------------- how they hold their arms
def shape(g, data, joints):
    """The simplest version of the body, as it was modelled: [(place, normal, bone names by weight, raw bone numbers and weights)]."""
    out = []
    names = [g["nodes"][j].get("name", "") for j in joints]
    for m in g["meshes"]:
        for p in m["primitives"]:
            at = p["attributes"]
            if "WEIGHTS_0" not in at or g["accessors"][at["WEIGHTS_0"]]["type"] != "VEC4":
                continue
            for q, j, w in zip(rows(g, data, at["POSITION"]), rows(g, data, at["JOINTS_0"]), rows(g, data, at["WEIGHTS_0"])):
                k = max(range(4), key=lambda i: w[i])
                out.append((q, names[j[k]], j, w))
    return out


def behind_the_back(b, body):
    """Both hands together behind the back, in every frame."""
    rest = b.rest([f"{s}_{n}" for s in "LR" for n in ARM])
    spine, hips = b.bone("Spine01"), b.bone("Pelvis")
    m = {}
    sq, sp = b.world(spine, 0, m)
    hp = b.world(hips, 0, m)[1]
    shoulders = [b.world(b.bone(s + "_Upperarm"), 0, m)[1] for s in "LR"]
    reach = sum(math.sqrt(dot(t, t)) for t in (b.value(b.bone("L_Forearm"), "translation", 0), b.value(b.bone("L_Hand"), "translation", 0)))
    high = max(hp[1] + 0.02, (shoulders[0][1] + shoulders[1][1]) / 2 - reach * 0.93)
    back = min((q[2] for q, n, _, _ in body if abs(q[1] - high) < 0.09 and abs(q[0] - hp[0]) < 0.13 and not re.search("Arm|arm|Hand|Mid|Index|Ring|Pinky|Thumb", n)), default=hp[2] - 0.13)
    goals = {}
    for s, q in zip("LR", shoulders):
        out = math.copysign(1, q[0] - hp[0])
        goals[s] = (rot(inv(sq), add((hp[0] + out * 0.052, high, back - 0.055), sp, -1)), (out * 0.55, 0.05, -1.0))
    for k in range(b.last + 1):
        memo = {}
        for s in "LR":
            b.set[b.bone(s + "_Clavicle"), k] = rest[s + "_Clavicle"]
            uq, u = b.world(spine, k, memo)
            goal, pole = goals[s]
            b.limb(s + "_Upperarm", s + "_Forearm", s + "_Hand", k, rest, add(u, rot(uq, goal)), rot(mul(uq, inv(sq)), pole), memo)


def afloat(b):
    """After the original movement: SWIM frames upright in the water, the arms spread on it; then DOWN frames of sitting down on the floor, the knees up.
    Returns the metres from the feet's level to the seat of the one who sits, and to the water line of the one who floats."""
    rest = b.rest([f"{s}_{n}" for s in "LR" for n in ARM + LEG], b.last)
    m = {}
    hips = b.world(b.bone("Pelvis"), b.last, m)[1]
    for k in range(SWIM + 1):
        f, t = b.last + 1 + k, 2 * math.pi * k / SWIM
        memo = {}
        for s in "LR":
            q = b.world(b.bone(s + "_Upperarm"), f, memo)[1]
            out, late = math.copysign(1, q[0] - hips[0]), 0.0 if s == "L" else 0.6
            sway = math.sin(t + late)
            b.limb(s + "_Upperarm", s + "_Forearm", s + "_Hand", f, rest, (q[0] + out * (0.30 + 0.05 * sway), q[1] - 0.10 + 0.03 * math.cos(t + late), q[2] + 0.30 - 0.05 * sway), (out, -0.6, -0.3), memo)
            h = b.world(b.bone(s + "_Thigh"), f, memo)[1]
            b.limb(s + "_Thigh", s + "_Calf", s + "_Foot", f, rest, (h[0] + out * 0.06, h[1] - 0.74, h[2] + 0.10 * math.sin(t + (0 if s == "L" else math.pi))), (out * 0.2, 0.0, 1.0), memo)
    f, memo = b.last + SWIM + 2 + DOWN, {}
    for s in "LR":
        h = b.world(b.bone(s + "_Thigh"), f, memo)[1]
        out = math.copysign(1, h[0] - hips[0])
        b.limb(s + "_Thigh", s + "_Calf", s + "_Foot", f, rest, (h[0] + out * 0.05, h[1] + 0.03, h[2] + 0.66), (out * 0.15, 1.0, 0.0), memo)
        knee = b.world(b.bone(s + "_Calf"), f, memo)[1]
        b.limb(s + "_Upperarm", s + "_Forearm", s + "_Hand", f, rest, add(knee, (-out * 0.02, 0.06, -0.10)), (out, -0.5, -0.4), memo)
    for i, q in [(i, q) for (i, k), q in b.set.items() if k == f]:
        a = norm4(b.value(i, "rotation", b.end))
        q = q if sum(x * y for x, y in zip(a, q)) > 0 else tuple(-x for x in q)
        for k in range(DOWN):
            t = k / DOWN
            t = t * t * (3 - 2 * t)
            b.set[i, f - DOWN + k] = norm4(tuple(x + (y - x) * t for x, y in zip(a, q)))
    seat, line = hips[1] - 0.15, b.world(b.bone("L_Upperarm"), b.last + 1, {})[1][1] - 0.04
    under = b.last + SWIM + 2 + DOWN + 2
    for (i, k), q in [q for q in b.set.items() if q[0][1] == b.last + 1]:
        for n in range(PLUNGE + 1):
            b.set[i, under + n] = q
    smooth = lambda t: t * t * (3 - 2 * t)
    b.low = {b.last + 1 + k: line + 0.04 * math.sin(2 * math.pi * k / SWIM) for k in range(SWIM + 1)}
    b.low |= {f - DOWN + k: seat * smooth(k / DOWN) for k in range(DOWN + 1)}
    b.low |= {under + n: (line + 0.25) * n / DIP if n <= DIP else line + 0.25 * (1 - smooth((n - DIP) / (PLUNGE - DIP))) for n in range(PLUNGE + 1)}
    return seat, line


# ---------------------------------------------------------------- what they wear
class Cloth:
    """A mesh that moves with the bones."""

    def __init__(self):
        self.p, self.n, self.b, self.i = [], [], [], []

    def tube(self, points, radii, bones, around=8, flat=None):
        """Along points; radii: (across, thick) at each; bones: (raw numbers, raw weights) at each; flat: which way is thick, at each point."""
        first = len(self.p)
        for k, c in enumerate(points):
            d = unit(add(points[min(k + 1, len(points) - 1)], points[max(k - 1, 0)], -1))
            t = unit(add(flat[k], d, -dot(flat[k], d))) if flat else unit(cross(d, (0.0, 1.0, 0.0) if abs(d[1]) < 0.9 else (1.0, 0.0, 0.0)))
            x = cross(t, d)
            for j in range(around):
                a = 2 * math.pi * j / around
                self.p.append(add(add(c, x, radii[k][0] * math.cos(a)), t, radii[k][1] * math.sin(a)))
                self.n.append(unit(add(tuple(v * math.cos(a) / max(0.01, radii[k][0]) for v in x), t, math.sin(a) / max(0.01, radii[k][1]))))
                self.b.append(bones[k])
        for k in range(len(points) - 1):
            for j in range(around):
                a, b = first + k * around + j, first + k * around + (j + 1) % around
                self.i += [a, b, b + around, a, b + around, a + around]
        for k, turn in ((0, 1), (len(points) - 1, -1)):         # closed ends
            a = first + k * around
            for j in range(1, around - 1):
                self.i += [a, a + j + 1, a + j][::turn]


def vest(b, body, joints):
    """(yellow, dark): the inflated vest around the neck and down the chest, and its strap."""
    trunk = [x for x in body if re.search("Waist|Spine|Ribs|Neck|Breast|Clavicle|Pelvis|Hip$", x[1])]
    # the places of the bones as the body was modelled
    neck, waist, m = b.bind["NeckTwist01"], b.bind["Waist"], (0.0, 0.0, 0.0)
    top, low = neck[1] - 0.045, waist[1] + 0.03

    def front(x, y, sign=1):
        near = [q[2] * sign for q, _, _, _ in trunk if abs(q[0] - x) < 0.065 and abs(q[1] - y) < 0.055]
        return max(near) * sign if near else neck[2] + sign * 0.09

    def like(q):
        x = min(trunk, key=lambda v: (v[0][0] - q[0]) ** 2 + (v[0][1] - q[1]) ** 2 + (v[0][2] - q[2]) ** 2)
        return x[2], x[3]
    half, cx = [], neck[0]
    for k in range(6):                          # up the chest
        y = low + (top - low) * k / 5
        half.append(((0.088 - 0.008 * (k == 5), y, None), (0.074 - 0.004 * k, 0.050 + 0.008 * math.sin(math.pi * k / 5)), (0.0, 0.0, 1.0)))
    pts = [((cx + x, y, max(front(cx + x, y), front(cx - x, y)) + r[1] * 0.75), r, f) for (x, y, _), r, f in half]
    depth = [p[0][2] for p in pts]              # no dents where the body has them
    pts = [((p[0], p[1], (depth[max(0, k - 1)] + 2 * z + depth[min(5, k + 1)]) / 4 if 0 < k < 5 else z), r, f) for k, ((p, r, f), z) in enumerate(zip(pts, depth))]
    back = front(cx, neck[1] + 0.05, -1)
    pts += [((cx + 0.105, neck[1] + 0.035, neck[2] + 0.055), (0.052, 0.050), (0.5, 0.8, 0.3)), ((cx + 0.105, neck[1] + 0.075, neck[2] - 0.015), (0.050, 0.046), (0.8, 0.6, 0.0)),
            ((cx + 0.062, neck[1] + 0.085, min(neck[2] - 0.05, back - 0.012)), (0.052, 0.042), (0.4, 0.4, -0.8))]
    pts += [((cx, neck[1] + 0.085, back - 0.035), (0.052, 0.042), (0.0, 0.4, -0.9))]
    line = pts + [((2 * cx - p[0], p[1], p[2]), r, (-f[0], f[1], f[2])) for p, r, f in pts[-2::-1]]
    air = Cloth()
    end = lambda p, r, f, up: ((p[0], p[1] + up, p[2] - 0.004), (r[0] * 0.55, r[1] * 0.5), f)          # rounded ends
    line = [end(*line[0], -0.035), *line, end(*line[-1], -0.035)]
    air.tube([x[0] for x in line], [x[1] for x in line], [like(x[0]) for x in line], 9, [x[2] for x in line])
    strap, y = Cloth(), low + 0.055
    ring = []
    for k in range(17):
        a = 2 * math.pi * k / 16
        d = (math.sin(a), math.cos(a))
        far = max((q[0] - cx) * d[0] + (q[2] - waist[2]) * d[1] for q, _, _, _ in trunk if abs(q[1] - y) < 0.05)
        ring.append((cx + d[0] * (far + 0.006), y, waist[2] + d[1] * (far + 0.006)))
    strap.tube(ring, [(0.017, 0.006)] * 17, [like(q) for q in ring], 6, [unit((q[0] - cx, 0.0, q[2] - waist[2])) for q in ring])
    return [(air, "ES_VEST", YELLOW, 0.0, 0.55), (strap, "ES_STRAP", DARK, 0.0, 0.8)]


def cuffs(b, joints):
    """Two rings around the wrists and what holds them together, put on in the first frame and handed to the bones of the hands."""
    out, memo = Cloth(), {}
    at = {s: b.world(b.bone(s + "_Hand"), 0, memo) for s in "LR"}
    full = 65535

    def bound(s, p):
        """A place in the first frame, as if the hand had not moved since the body was modelled."""
        q, o = at[s]
        bq, bo = b.turned[s + "_Hand"]
        return add(bo, rot(bq, rot(inv(q), add(p, o, -1))))
    for s, o in (("L", "R"), ("R", "L")):
        num = joints.index(b.bone(s + "_Hand"))
        bones = ((num, 0, 0, 0), (full, 0, 0, 0))
        elbow, hand, other = b.world(b.bone(s + "_Forearm"), 0, memo)[1], at[s][1], at[o][1]
        axis = unit(add(hand, elbow, -1))
        mid = add(hand, axis, -0.022)
        x = unit(cross(axis, (0.0, 1.0, 0.0) if abs(axis[1]) < 0.9 else (1.0, 0.0, 0.0)))
        y = cross(axis, x)
        ring = [add(add(mid, x, 0.0365 * math.cos(a)), y, 0.0365 * math.sin(a)) for a in (2 * math.pi * k / 14 for k in range(15))]
        out.tube([bound(s, q) for q in ring], [(0.0095, 0.0045)] * 15, [bones] * 15, 6, [add(bound(s, add(q, add(q, mid, -1))), bound(s, q), -1) for q in ring])
        link = unit(add(other, hand, -1))
        far = math.sqrt(dot(add(other, hand, -1), add(other, hand, -1))) / 2
        out.tube([bound(s, add(mid, link, k)) for k in (0.034, max(0.040, far + 0.003))], [(0.008, 0.006)] * 2, [bones] * 2, 5)
    return [(out, "ES_HANDCUFFS", STEEL, 1.0, 0.35)]


def wear(g, data, things, layout):
    """Adds the meshes to a model, as parts of the first skinned mesh. layout: how a vertex of the body is stored."""
    blob = bytearray(data)

    def view(raw, **kw):
        while len(blob) % 4:
            blob.append(0)
        g["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw), **kw})
        blob.extend(raw)
        return len(g["bufferViews"]) - 1
    host = next(n for n in g["nodes"] if "skin" in n and "mesh" in n)
    for c, name, colour, metal, rough in things:
        raw = bytearray()
        small = lambda v: max(-127, min(127, round(v * 127)))
        for p, n, (j, w) in zip(c.p, c.n, c.b):
            t = unit(cross((0.0, 1.0, 0.0), n)) if abs(n[1]) < 0.95 else (1.0, 0.0, 0.0)
            raw += struct.pack("<3f4b4b4h4H4H4b", *p, *map(small, t), 127, *map(small, n), 0, 0, 0, 0, 0, *j, *w, 127, 127, 127, 127)
        v = view(bytes(raw), byteStride=48, target=34962, name="BufferViewVertex4Blend")
        i = view(struct.pack(f"<{len(c.i)}H", *c.i), target=34963, name="BufferViewIndex")
        first = len(g["accessors"])
        for key, (at, kind, form, extra) in layout.items():
            a = {"bufferView": v, "byteOffset": at, "componentType": kind, "count": len(c.p), "type": form, **extra}
            if key == "POSITION":
                a.update(min=[min(p[k] for p in c.p) for k in range(3)], max=[max(p[k] for p in c.p) for k in range(3)])
            g["accessors"].append(a)
        g["accessors"].append({"bufferView": i, "componentType": 5123, "count": len(c.i), "type": "SCALAR"})
        g["materials"].append({"name": name, "doubleSided": True, "pbrMetallicRoughness": {"baseColorFactor": [*colour, 1.0], "metallicFactor": metal, "roughnessFactor": rough}})
        g["meshes"].append({"name": name, "primitives": [{"attributes": {k: first + n for n, k in enumerate(layout)}, "indices": first + len(layout), "material": len(g["materials"]) - 1, "mode": 4,
                                                          "extras": {"ASOBO_primitive": {"PrimitiveCount": len(c.i) // 3, "VertexType": "BLEND4", "VertexVersion": 2}}}]})
        g["nodes"].append({"name": name, "mesh": len(g["meshes"]) - 1, "skin": host["skin"], **({"extensions": {"ASOBO_unique_id": {"id": name}}} if "ASOBO_unique_id" in g.get("extensionsUsed", []) else {})})
        g["scenes"][g.get("scene", 0)]["nodes"].append(len(g["nodes"]) - 1)
    g["buffers"][0]["byteLength"] = len(blob)
    return bytes(blob)


# ---------------------------------------------------------------- everything together
LAYOUT = {"POSITION": (0, 5126, "VEC3", {}), "TANGENT": (12, 5120, "VEC4", {}), "NORMAL": (16, 5120, "VEC4", {}), "TEXCOORD_0": (20, 5122, "VEC2", {}), "TEXCOORD_1": (24, 5122, "VEC2", {}),
          "JOINTS_0": (28, 5123, "VEC4", {}), "WEIGHTS_0": (36, 5123, "VEC4", {"normalized": True}), "COLOR_0": (44, 5120, "VEC4", {})}


def source(root, community):
    """GSX's folder of walking passengers in this simulator."""
    for d in dict.fromkeys((root / "Community", community)):
        for c in d.glob("fsdreamteam-passengers*/SimObjects/GroundVehicles/FSDT_Passengers"):
            if (c / "sim.cfg").exists():
                return c
    return None


def turned(m):
    """The turn in a matrix of a bone, given as 16 numbers column by column."""
    a, b, c = m[0:3], m[4:7], m[8:11]
    t = a[0] + b[1] + c[2]
    if t > 0:
        s = math.sqrt(t + 1) * 2
        return (b[2] - c[1]) / s, (c[0] - a[2]) / s, (a[1] - b[0]) / s, s / 4
    k = max(range(3), key=lambda i: (a, b, c)[i][i])
    r = lambda i, j: (a, b, c)[j][i]
    i, j, l = k, (k + 1) % 3, (k + 2) % 3
    s = math.sqrt(1 + r(i, i) - r(j, j) - r(l, l)) * 2
    q = [0.0, 0.0, 0.0, (r(l, j) - r(j, l)) / s]
    q[i], q[j], q[l] = s / 4, (r(i, j) + r(j, i)) / s, (r(i, l) + r(l, i)) / s
    return tuple(q)


def dress(src, out, who, kind, strip):
    """Writes the model and the movement of one of them. kind: "cuffed" or "vest". Returns its frames."""
    find = lambda name: next((d for d in src.iterdir() if d.name.lower() == name.lower()), None)
    model, move = find("model." + who), find("animation." + who)
    xml = next(model.glob("*.xml")).read_text(encoding="utf-8", errors="replace")
    lods = re.findall(r'(?i)minSize="([\d.]+)"\s+ModelFile="([^"]+)"', xml)
    files = list(dict.fromkeys(f for _, f in lods))
    a = next(move.glob("*.gltf"))
    anim, adata = json.loads(a.read_text(encoding="utf-8")), a.with_suffix(".bin").read_bytes()
    models = {}
    for f in files:
        g = json.loads((model / f).read_text(encoding="utf-8"))
        g.pop("animations", None)
        models[f] = strip(g, (model / f).with_suffix(".bin").read_bytes(), [n["name"] for n in g["nodes"] if "mesh" in n])
    g, data = models[files[min(2, len(files) - 1)]]            # the body as it is seen from some way off: enough to measure it
    joints = g["skins"][0]["joints"]
    b = Body(g, data, anim, adata)
    b.bind, b.turned = {}, {}
    for j, m in zip(joints, rows(g, data, g["skins"][0]["inverseBindMatrices"])):
        q = norm4(turned(m))
        name = g["nodes"][j].get("name", "").replace("CC_Base_", "")
        b.bind[name], b.turned[name] = rot(inv(q), tuple(-x for x in m[12:15])), (inv(q), rot(inv(q), tuple(-x for x in m[12:15])))
    body = shape(g, data, joints)
    seat = line = 0.0
    if kind == "cuffed":
        behind_the_back(b, body)
        things, frames = cuffs(b, joints), b.last
    else:
        seat, line = afloat(b)
        things, frames = vest(b, body, joints), b.last + SWIM + 2 + DOWN + 2 + PLUNGE
    names = [g["nodes"][j].get("name") for j in joints]
    to, tag = out / f"model.{kind}_{who}", f"es_{kind}_{who}".lower()
    to.mkdir(parents=True, exist_ok=True)
    row = []
    for i, (size, f) in enumerate(lods):
        if f in models:
            g, data = models.pop(f)
            mine = [g["nodes"][j].get("name") for j in g["skins"][0]["joints"]]
            if mine != names:                   # this version numbers its bones differently
                same = {k: mine.index(n) for k, n in enumerate(names) if n in mine}
                fit = [(c, *rest) for c, *rest in things]
                for c, *_ in fit:
                    c.old = c.b
                    c.b = [(tuple(same.get(k, 0) for k in j), w) for j, w in c.b]
            data = wear(g, data, things, LAYOUT)
            if mine != names:
                for c, *_ in things:
                    c.b = c.old
            name = f"{tag}_LOD{i}"
            g["buffers"][0]["uri"] = name + ".bin"
            (to / f"{name}.gltf").write_text(json.dumps(g, separators=(",", ":")), encoding="utf-8")
            (to / f"{name}.bin").write_bytes(data)
            row.append((size, name + ".gltf"))
    anim, adata = b.movement(frames)
    anim["buffers"][0]["uri"] = tag + "_anim.bin"
    (to / f"{tag}_anim.gltf").write_text(json.dumps(anim, separators=(",", ":")), encoding="utf-8")
    (to / f"{tag}_anim.bin").write_bytes(adata)
    guid = re.search(r'<Animation name="FSDT_Passenger" guid="([^"]+)"', xml).group(1)
    return {"last": b.last, "frames": frames, "seat": round(seat, 3), "line": round(line, 3), "lods": row, "tag": tag, "guid": guid}


def make(src, out, strip, write, sim_cfg, guid):
    """Everybody. src: GSX's folder, out: SimObjects/GroundVehicles of our package. The rest are vehicles.py's helpers. Returns what could not be made."""
    text, blocks, lost = (src / "sim.cfg").read_text(errors="replace"), [], []
    walks = {}
    for block in re.split(r"(?i)\[fltsim\.\d+\]", text)[1:]:
        get = lambda k: (re.search(rf"(?im)^\s*{k}\s*=\s*(.+?)\s*$", block) or [None, ""])[1].strip('"')
        w = re.search(r"(?im)^\s*couatl\.anim_jetwaypassenger_walk\.0\s*=\s*(\d+)\s+(\d+)", block)
        i = re.search(r"(?im)^\s*couatl\.anim_\w*(?:idle|stand)\w*(?:\.\d+)?\s*=\s*(\d+)\s+(\d+)", block)
        if w and get("model"):
            walks[get("model").upper()] = (get("texture"), w.groups(), i.groups() if i else w.groups())
    for kind, title, people in (("cuffed", "MX Cuffed", CUFFED), ("vest", "MX Vest", VESTED)):
        for who in people:
            try:
                texture, walk, idle = walks[who]
                r = dress(src, out / FOLDER, who, kind, strip)
            except (OSError, ValueError, KeyError, StopIteration, IndexError, AttributeError, TypeError, struct.error) as ex:
                lost.append(f"passenger {who}: {type(ex).__name__} {ex}")
                continue
            tag, to = r["tag"], out / FOLDER / f"model.{kind}_{who}"
            lines = "".join(f'\t\t<LOD minSize="{s}" ModelFile="{f}">\n\t\t\t<MergeModel>{tag}_anim.gltf</MergeModel>\n\t\t</LOD>\n' for s, f in r["lods"])
            write(to / f"{tag}.xml", f'<?xml version="1.0" encoding="utf-8"?>\n<ModelInfo version="1.1" guid="{guid(tag)}">\n\t<LODS>\n{lines}\t</LODS>\n'
                  f'\t<Animation name="FSDT_Passenger" guid="{r["guid"]}" type="Sim"/>\n\t<Behaviors>\n\t\t<Include ModelBehaviorFile="Asobo\\Generic.xml"/>\n\t\t<Component ID="FSDT_Passenger">\n'
                  f'\t\t\t<UseTemplate Name="ASOBO_GT_Anim_Code">\n\t\t\t\t<ANIM_LENGTH>{r["frames"]}</ANIM_LENGTH>\n\t\t\t\t<ANIM_NAME>FSDT_Passenger</ANIM_NAME>\n'
                  '\t\t\t\t<ANIM_CODE>(A:VELOCITY BODY Y,m/s)</ANIM_CODE>\n\t\t\t</UseTemplate>\n\t\t</Component>\n\t</Behaviors>\n</ModelInfo>\n')
            write(to / "model.CFG", f"[models]\nnormal={tag}.xml\n")
            write(out / FOLDER / f"texture.{texture}" / "texture.CFG", f"[fltsim]\nfallback.1=..\\..\\{src.name}\\texture.{texture}\nfallback.2=..\\..\\{src.name}\\texture\n")
            extra = f"emergency.walk={walk[0]} {walk[1]}\nemergency.idle={idle[0]} {idle[1]}\n"
            if kind == "vest":
                extra += f"emergency.swim={r['last'] + 1} {r['last'] + SWIM}\nemergency.float={r['line']}\nemergency.sit={r['last'] + SWIM + 2} {r['last'] + SWIM + 2 + DOWN} {r['seat']}\n"
                extra += f"emergency.plunge={r['last'] + SWIM + 4 + DOWN} {r['last'] + SWIM + 4 + DOWN + PLUNGE}\n"
            blocks.append(f"[fltsim.{len(blocks)}]\ntitle={title} {who}\nmodel={kind}_{who}\ntexture={texture}\n{extra}\n")
    if blocks:
        write(out / FOLDER / "sim.cfg", sim_cfg.format(fltsim="".join(blocks), radius=0.3, extra=""))
    return lost


def known(folder):
    """{"cuffed": [...], "vest": [...]} from the sim.cfg made above: titles and frames, as vehicles.passengers gives them for GSX's own."""
    out = {"cuffed": [], "vest": []}
    try:
        text = (folder / FOLDER / "sim.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for block in re.split(r"\[fltsim\.\d+\]", text)[1:]:
        got = dict(re.findall(r"(?m)^(?:emergency\.)?(\w+)\s*=\s*(.*?)\s*$", block.split("[General]")[0]))
        pair = lambda k: tuple(int(x) for x in got[k].split()) if k in got else None
        row = {"title": got["title"], "walk": pair("walk"), "idle": pair("idle"), "stoop": None, "swim": pair("swim")}
        if "sit" in got:
            a, b, seat = got["sit"].split()
            row["sit"], row["float"], row["plunge"] = (int(a), int(b), float(seat)), float(got.get("float", 1.35)), pair("plunge")
            if not row["plunge"]:                   # made by an older version, without the depth: they would stand on the water
                row["swim"] = row["sit"] = None
        out["vest" if "sit" in got else "cuffed"].append(row)
    return out
