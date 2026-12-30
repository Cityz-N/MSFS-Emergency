"""Locally bind the mod's original motion to installed GSX SimObjects.

The output contains animation channels and model references only. The mesh, skin,
materials, textures and native GSX animations stay with the original package.
The simulator matches tracks to ASOBO_unique_id, independently of joint order.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from functools import lru_cache

from passengers import add, dot, inv, mul, norm4, onto, rot, unit

FOLDER = "mx-motion"
REVISION = 6
IDENTITY = (0.,0.,0.,1.)
ZERO = (0.,0.,0.)
SIDES = "LR"
STAIRS = ("up","high","down","steep")


@lru_cache(maxsize=1)
def library():
    return json.loads((Path(__file__).parent/"data"/"retarget.json").read_text(encoding="utf-8"))


def length(v):
    return math.sqrt(dot(v,v))


def scaled(v,s):
    return tuple(x*s for x in v)


def between(a,b):
    return add(b,a,-1.)


def identifiers(names):
    """Match complete chains only. No positional guesses based on skin indices."""
    if "CC_Base_Hip" in names or "Hip" in names:
        prefix = "CC_Base_" if "CC_Base_Hip" in names else ""
        kind = "CC_Base" if prefix else "Hip"
        core = ("Hip","Waist","Spine02","Head")
        parts = ("Thigh","Calf","Foot","Upperarm","Forearm","Hand")
        labels = ("L_","R_")
    elif "mixamorig_Hips" in names:
        prefix,kind = "mixamorig_","Mixamo"
        core = ("Hips","Spine","Spine2","Head")
        parts = ("UpLeg","Leg","Foot","Arm","ForeArm","Hand")
        labels = ("Left","Right")
    else:
        prefix = next((k[:-6] for k in names if re.fullmatch(r"fig\d+_Pelvis",k)),None)
        if not prefix:
            raise ValueError("unrecognized skeleton")
        kind = "fig"
        core = ("Pelvis","Spine1","Spine3","Head")
        parts = ("Thigh","Calf","Foot","UpperArm","Forearm","Hand")
        labels = ("L_","R_")
    match = dict(zip(("hips","spine","chest","head"),core))
    for side,label in zip(SIDES,labels):
        for key,part in zip(("leg","shin","foot","arm","fore","hand"),parts):
            match[key+side] = label+part
    return kind, {k:names[prefix+v] for k,v in match.items()}


def restraint(shoulders, lengths, chest):
    """Two arm IK targets and the midpoint of the linked steel bands.
    Keep the spacing fixed in metres regardless of the passenger's height.
    """
    reach = min(sum(pair) for pair in lengths.values())
    centre = scaled(add(shoulders["L"], shoulders["R"]), .5)
    back = min(.218, reach*.405)
    lower = min(reach*.785, min(math.sqrt(max(.01, (sum(lengths[side])-.009)**2
                        - (abs(pt[0]-centre[0])-.057)**2 - back**2))
                        for side,pt in shoulders.items()))
    mid = add(centre,rot(chest,(0.,-lower,-back)))
    arms = {}
    bands = []
    for side, sign in zip(SIDES,(1,-1)):
        origin = shoulders[side]
        goal = add(mid,rot(chest,(sign*.057,0.,0.)))
        a,b = lengths[side]
        way = between(origin,goal)
        d = min(a+b-.0001,max(abs(a-b)+.001,length(way)))
        way = unit(way)
        along = (a*a+d*d-b*b)/(2*d)
        pole = rot(chest,(sign*.53,0.,-1.))
        out = unit(add(pole,way,-dot(pole,way)))
        elbow = add(scaled(way,along),out,math.sqrt(max(0.,a*a-along*along)))
        fore = unit(between(elbow,scaled(way,d)))
        arms[side] = unit(elbow),fore
        bands.append(add(add(origin,elbow),fore,b-.016))
    return arms,[round(x,5) for x in scaled(add(*bands),.5)]


class Rig:
    def __init__(self,model):
        nodes = model["nodes"]
        self.nodes = nodes
        self.parents = {j:i for i,n in enumerate(nodes) for j in n.get("children",[])}
        names = {n.get("name",""):i for i,n in enumerate(nodes)}
        self.kind,self.j = identifiers(names)
        self.rest,self.ids,self.roots = {},{},{}
        def bind(i,depth=0):
            if depth>64:
                raise ValueError("cyclic joint hierarchy")
            if i not in self.rest:
                n = nodes[i]
                if "matrix" in n:
                    raise ValueError("matrix driven joint")
                u = self.parents.get(i)
                q,p,s = bind(u,depth+1) if u is not None else (IDENTITY,ZERO,1.)
                self.roots[i] = self.roots[u] if u is not None else i
                scale = n.get("scale",(1.,1.,1.))
                if min(scale)<=0 or max(scale)/min(scale)>1.005:
                    raise ValueError("non-uniform joint scale")
                self.ids[i] = n.get("extensions",{}).get("ASOBO_unique_id",{}).get("id",n["name"])
                self.rest[i] = (norm4(mul(q,n.get("rotation",IDENTITY))),
                                add(p,rot(q,n.get("translation",ZERO)),s),s*scale[0])
            return self.rest[i]
        for i in self.j.values():
            bind(i)
        self.home = {k:self.rest[i][1] for k,i in self.j.items()}
        self.pivot = self.home["hips"]
        self.ratio = self.pivot[1]/library()["height"]
        if not .72<self.ratio<1.32:
            raise ValueError("unsupported skeleton height")
        self.base = {}
        self.sole = {}
        for side in SIDES:
            for start,end in (("arm","fore"),("fore","hand"),("leg","shin"),("shin","foot")):
                k = start+side
                v = between(self.home[k], self.home[end+side])
                if not .12<length(v)<.65:
                    raise ValueError("invalid limb length")
                self.base[k] = (unit(v),length(v))
            self.sole[side] = min(.14,max(.045,self.home["foot"+side][1]))
        self.top = self.j["hips"]
        self.detached = {i for i in self.roots.values() if i!=self.roots[self.top]}
        self.legs = {side:self.ancestor(self.j["leg"+side]) for side in SIDES}
        if self.home["head"][1] < self.pivot[1]+.3:
            raise ValueError("head below shoulders")

    def ancestor(self,i):
        while i in self.parents:
            i=self.parents[i]
            if i in (self.top,self.j["chest"],self.j["spine"]):
                return i
        return i

    def pose(self,src,stairs,grip=False):
        # World-space reference deltas are converted into local rotations below.
        delta = {self.j[k]:src[k] for k in ("hips","spine","chest","head")}
        offset = scaled(src["root"],self.ratio)
        if stairs:
            # Keep horizontal travel and tread rise in metres, even on shorter rigs.
            offset = tuple(src["root"])
        pivot = add(self.pivot,offset)
        hip,goal = {},{}
        for side in SIDES:
            rel = between(self.pivot,self.home["leg"+side])
            hip[side] = add(pivot,rot(src["hips"],rel))
            x,y,z = src["ankle"+side]
            goal[side] = (x*self.ratio, self.sole[side]+y*(1 if stairs else self.ratio),
                          z*(1 if stairs else self.ratio))
        # Different femur lengths need a different pelvis height over the planted knee.
        if src.get("kneel"):
            w = src["kneel"]
            data = library()
            low = data["frames"][data["clips"]["detain"][0]+31]
            thigh = self.base["legR"][1]
            expected = .078 - low["legR"][1]*thigh
            adjustment = (0.,(expected-self.home["legR"][1]-low["root"][1]*self.ratio)*w,0.)
            pivot = add(pivot,adjustment)
            hip = {side:add(pt,adjustment) for side,pt in hip.items()}
            # Solve from the supported knee back to the ankle. Keep the rear toe
            # on its original plane, allowing the heel to travel in depth.
            knee = add(hip["R"],src["legR"],thigh)
            shin = self.base["shinR"][1]
            dy = goal["R"][1]-knee[1]
            dx = goal["R"][0]-knee[0]
            rear = knee[2]-math.sqrt(max(0.,shin*shin-dy*dy-dx*dx))
            goal["R"] = add(goal["R"],(0.,0.,rear-goal["R"][2]),w)
        # Lower the pelvis until both legs can reach their goals without stretching.
        drop = 0.
        for side in SIDES:
            x,y,z = between(goal[side],hip[side])
            reach = self.base["leg"+side][1]+self.base["shin"+side][1]-.001
            drop = max(drop,y-math.sqrt(max(0.,reach*reach-x*x-z*z)))
        if drop>.23:
            raise ValueError("unreachable ankle")
        pivot = add(pivot,(0,-drop,0))
        for side in SIDES:
            def aim(bone,direction):
                key=bone+side
                delta[self.j[key]]=onto(self.base[key][0],direction)
            start = add(hip[side],(0,-drop,0))
            v = between(start,goal[side])
            way = unit(v)
            a,b = self.base["leg"+side][1],self.base["shin"+side][1]
            d = max(abs(a-b)+.001,min(a+b-.0001,length(v)))
            along = (a*a+d*d-b*b)/(2*d)
            pole = (.045 if side=="L" else -.045,0.,1.)
            lateral = unit(add(pole,way,-dot(pole,way)))
            knee = add(scaled(way,along),lateral,math.sqrt(max(0.,a*a-along*along)))
            aim("leg",knee)
            aim("shin",between(knee,scaled(way,d)))
            delta[self.j["foot"+side]]=src["foot"+side]
            for k in ("arm","fore"):
                aim(k,src[k+side])
        # Optimized models can split the pelvis, torso and neck into several roots.
        # Move detached roots with the same pivot as their anatomical parent.
        positions = {self.top:pivot}
        for i in self.detached:
            y=self.rest[i][1][1]-self.pivot[1]
            q=src["hips"] if y<.13 else src["spine"] if y<.42 else src["chest"]
            delta.setdefault(i,q)
            positions[i]=add(pivot,rot(q,between(self.pivot,self.rest[i][1])))
        self.band = None
        if src.get("bound") or grip:
            def world(i):
                if i in positions:
                    return positions[i]
                parent = self.parents[i]
                ancestor = parent
                while ancestor is not None and ancestor not in delta:
                    ancestor = self.parents.get(ancestor)
                return add(world(parent),rot(delta.get(ancestor,IDENTITY),
                                              between(self.rest[parent][1],self.rest[i][1])))
            if grip:
                # Model-space forearm targets at 70% of elbow-to-wrist reach.
                def marker(side):
                    a,b=(world(self.j[j+side]) for j in ("fore","hand"))
                    return [round(x+.7*(y-x),5) for x,y in zip(a,b)]
                self.grips.append([len(self.grips)/(self.end-self.start),marker("L"),marker("R")])
        if src.get("bound"):
            shoulders = {s:world(self.j["arm"+s]) for s in SIDES}
            lengths = {s:(self.base["arm"+s][1],self.base["fore"+s][1]) for s in SIDES}
            directions,self.band = restraint(shoulders,lengths,src["chest"])
            for side,(arm,fore) in directions.items():
                aim("arm",arm)
                aim("fore",fore)
        for side in SIDES:
            # Unless the wrists are linked, the hands inherit the forearms.
            if self.band:
                fingers = rot(src["chest"],(.015 if side=="L" else -.015,-1.,-.1))
                delta[self.j["hand"+side]]=onto(self.base["fore"+side][0],fingers)
            else:
                delta[self.j["hand"+side]]=delta[self.j["fore"+side]]
        tracks={}
        for i,q in delta.items():
            parent=self.parents.get(i)
            ancestor=parent
            while ancestor is not None and ancestor not in delta:
                ancestor=self.parents.get(ancestor)
            pq,pp,ps=self.rest[parent] if parent is not None else (IDENTITY,ZERO,1.)
            world=mul(delta.get(ancestor,IDENTITY),pq)
            tracks[i,"rotation"]=norm4(mul(inv(world),mul(q,self.rest[i][0])))
            if i in positions:
                tracks[i,"translation"]=scaled(rot(inv(world),between(pp,positions[i])),1/ps)
        return tracks

    def bake(self):
        data=library()
        stairs={f for k in (*STAIRS,"bound_down","bound_steep") for f in range(data["clips"][k][0],data["clips"][k][1]+1)}
        self.bands = {}
        self.grips=[]
        self.start,self.end=data["clips"]["steady"]
        curves={}
        for f,source in enumerate(data["frames"]):
            for key,v in self.pose(source,f in stairs,self.start<=f<=self.end).items():
                line=curves.setdefault(key,[])
                if len(v)==4 and line and sum(a*b for a,b in zip(line[-1],v))<0:
                    v=tuple(-x for x in v)
                if not all(map(math.isfinite,v)):
                    raise ValueError("invalid track")
                line.append(v)
            if self.band:
                self.bands[str(f)] = self.band
        return curves


def animation(rig,curves,name):
    """Animation-only glTF. No geometry, original timeline or skin data."""
    n=len(library()["frames"])
    nodes,accessors,views,channels,samplers=[],[],[],[],[]
    buf=bytearray()
    def array(values,width):
        start=len(buf)
        pack=struct.Struct("<"+"f"*width).pack
        for v in values:
            buf.extend(pack(*v))
        views.append(dict(buffer=0,byteOffset=start,byteLength=len(buf)-start))
        accessors.append(dict(bufferView=len(views)-1,componentType=5126,count=n,
                              type={1:"SCALAR",3:"VEC3",4:"VEC4"}[width]))
        return len(accessors)-1
    array(((i/30.,) for i in range(n)),1)
    accessors[0].update(min=[0.],max=[(n-1)/30.])
    indices={}
    for (i,path),values in sorted(curves.items()):
        uid=rig.ids[i]
        if i not in indices:
            indices[i]=len(nodes)
            nodes.append(dict(name=rig.nodes[i]["name"],extensions={"ASOBO_unique_id":{"id":uid}}))
        target=dict(node=indices[i],path=path,extensions={"ASOBO_animation_retargeting":{"id":uid}})
        channels.append(dict(sampler=len(samplers),target=target))
        samplers.append(dict(input=0,output=array(values,len(values[0])),interpolation="LINEAR"))
    asset=dict(version="2.0",generator="Emergency motion",extensions={"ASOBO_asset_optimized":{"MajorVersion":4,"MinorVersion":4}})
    return dict(asset=asset,extensionsUsed=["ASOBO_unique_id","ASOBO_animation_retargeting","ASOBO_asset_optimized"],
                nodes=nodes,scene=0,scenes=[dict(nodes=list(range(len(nodes))))],animations=[dict(name=name,channels=channels,samplers=samplers)],
                accessors=accessors,bufferViews=views,buffers=[dict(uri="animation.bin",byteLength=len(buf))]),buf


def filehash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe(value):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",value):
        raise ValueError("unexpected asset name")
    return value


def resolve(src,model):
    folder=src/("model."+safe(model))
    xml=next(folder.glob("*.xml"))
    lods=[]
    for item in ET.parse(xml).iter("LOD"):
        f=item.attrib["ModelFile"]
        if not re.fullmatch(r"[\w-]+\.gltf",f,re.I):
            raise ValueError("unexpected LOD name")
        size=float(next(v for k,v in item.attrib.items() if k.lower()=="minsize"))
        if not math.isfinite(size) or size<0:
            raise ValueError("invalid LOD")
        lods.append((size,folder/f))
    if not lods:
        raise ValueError("missing LODs")
    return lods


def signature(src,model):
    # A changed rig must never consume the previous installation's joint tracks.
    lods=resolve(src,model)
    h=hashlib.sha256()
    for size,path in lods:
        h.update(f"{size}/{path.name}/{path.stat().st_size}/{path.stat().st_mtime_ns}".encode())
        if not path.with_suffix(".bin").is_file():
            raise ValueError("missing model buffer")
    h.update(lods[0][1].read_bytes())
    return h.hexdigest()


def build_one(src,base,model,texture,write,guid):
    model,texture=safe(model),safe(texture)
    lods=resolve(src,model)
    rig=Rig(json.loads(lods[0][1].read_text(encoding="utf-8-sig")))
    curves=rig.bake()
    required={rig.ids[i] for i,path in curves}
    name="ES_MOVE_"+model.upper()
    anim,buf=animation(rig,curves,name)
    body=base/("model."+model)
    moves=base/("animation."+model)
    lines=[]
    for size,path in lods:
        doc=json.loads(path.read_text(encoding="utf-8-sig"))
        available={n.get("extensions",{}).get("ASOBO_unique_id",{}).get("id",n.get("name")) for n in doc["nodes"]}
        if not required<=available:
            raise ValueError("incompatible joint IDs at "+path.name)
        ref=f"..\\..\\{safe(src.name)}\\model.{model}\\{path.name}"
        lines.append(f'    <LOD minSize="{size:g}" ModelFile="{ref}"><AnimationFileList><AnimationFile>animation.gltf</AnimationFile></AnimationFileList></LOD>')
    rows="\n".join(lines)
    last=len(library()["frames"])-1
    xml=f"""<?xml version="1.0" encoding="utf-8"?>
<ModelInfo version="1.1" guid="{guid(name)}">
  <LODS>
{rows}
  </LODS>
  <Animation name="{name}" guid="{guid(name+'_motion').strip('{}')}" type="Sim"/>
  <Behaviors>
    <Include ModelBehaviorFile="Asobo\\Generic.xml"/>
    <Component ID="{name}">
      <UseTemplate Name="ASOBO_GT_Anim_Code">
        <ANIM_NAME>{name}</ANIM_NAME>
        <ANIM_LENGTH>{last}</ANIM_LENGTH>
        <ANIM_CODE>(A:VELOCITY BODY Y,m/s)</ANIM_CODE>
      </UseTemplate>
    </Component>
  </Behaviors>
</ModelInfo>
"""
    write(body/"motion.xml",xml)
    write(body/"model.CFG","[models]\nnormal=motion.xml\n")
    write(moves/"animation.gltf",json.dumps(anim,separators=(",",":")))
    (moves/"animation.bin").write_bytes(buf)
    write(base/("texture."+texture)/"texture.CFG",
          f"[fltsim]\nfallback.1=..\\..\\{src.name}\\texture.{texture}\nfallback.2=..\\..\\{src.name}\\texture\n")
    return dict(model=model,rig=rig.kind,texture=texture,source=signature(src,model),bands=rig.bands,grips=rig.grips,
                files={p.relative_to(base).as_posix():filehash(p) for p in
                       (body/"motion.xml",body/"model.CFG",moves/"animation.gltf",moves/"animation.bin",
                        base/("texture."+texture)/"texture.CFG")})


def make(src,out,write,sim_cfg,guid,progress=None):
    """Generate only movement and references in the local extras package."""
    import motion
    base=out/FOLDER
    choices=[]
    if not src:
        return {},[]
    for block in re.split(r"(?i)\[fltsim\.\d+\]",(src/"sim.cfg").read_text(errors="replace"))[1:]:
        g=motion.passenger(block)
        if not g or g["staff"] or g["trolley"] or not g["stoop"]:
            continue
        fields={k.lower():v.strip().strip('"') for k,v in re.findall(r"(?im)^[ \t]*(model|texture)\s*=\s*([^\r\n]+)",block)}
        choices.append((g["title"],fields))
    rows,blocks,lost={},[],[]
    for i,(title,fields) in enumerate(choices):
        try:
            row=build_one(src,base,fields["model"],fields["texture"],write,guid)
            who=row["model"]
            row["title"]="MX Motion "+who
            rows[title]=row
            blocks.append(f'[fltsim.{len(blocks)}]\ntitle={row["title"]}\nmodel={who}\nanimation={who}\ntexture={row["texture"]}\n')
        except (OSError,ValueError,TypeError,KeyError,IndexError,StopIteration,ArithmeticError,ET.ParseError,struct.error) as ex:
            lost.append(f"{title}: {type(ex).__name__} {ex}")
        if progress:
            progress(i+1,len(choices))
    if rows:
        write(base/"sim.cfg",sim_cfg.format(fltsim="\n".join(blocks),radius=.3,extra=""))
        write(base/"motion.json",json.dumps(dict(revision=REVISION,config=filehash(base/"sim.cfg"),rows=rows),indent=1))
    return rows,lost


class Bindings(dict):
    """The first motion library has no apron restraint or car entry tracks."""


def known(src,out):
    base=out/FOLDER
    if not src:
        return {}
    try:
        index=json.loads((base/"motion.json").read_text(encoding="utf-8"))
        if index["revision"] not in (1,2,3,4,5,REVISION) or filehash(base/"sim.cfg")!=index["config"]:
            return {}
        rows=index["rows"]
        if not isinstance(rows,dict):
            return {}
    except (OSError,ValueError,TypeError,KeyError):
        return {}
    ready=Bindings()
    ready.revision=index["revision"]
    ready.bands={}
    ready.grips={}
    for title,row in rows.items():
        try:
            if row["title"]!="MX Motion "+safe(row["model"]) or signature(src,row["model"])!=row["source"]:
                continue
            if len(row["files"])!=5 or not all((base/k).resolve().is_relative_to(base.resolve()) and filehash(base/k)==v for k,v in row["files"].items()):
                continue
            if ready.revision>=2:
                bands=row.get("bands",{})
                if not isinstance(bands,dict) or not all(str(f) in bands and len(bands[str(f)])==3
                    and all(isinstance(n,(float,int)) and abs(n)<3 for n in bands[str(f)])
                    for f,pose in enumerate(library()["frames"]) if pose.get("bound") and (ready.revision>=3 or f<library()["clips"]["secure"][0])):
                    continue
                ready.bands[title]=bands
            if ready.revision>=5:
                markers=row.get("grips",[])
                lo,hi=library()["clips"]["steady"]
                if (isinstance(markers,list) and len(markers)==hi-lo+1 and all(
                    isinstance(r,list) and len(r)==3 and all(isinstance(v,list) and len(v)==3
                    and all(isinstance(t,(float,int)) and abs(t)<3 for t in v) for v in r[1:]) for r in markers)):
                    ready.grips[title]={"steady":markers}
            ready[title]=row["title"]
        except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,StopIteration,ET.ParseError):
            continue
    return ready


def attach(guests,ready):
    """Keep the original record for normal walks, seats, and legacy extras."""
    if not ready:
        return
    data=library()
    clips={k:tuple(v) for k,v in data["clips"].items()}
    if getattr(ready,"revision",REVISION)<6:
        for key in ("bus_step","van_step","truck_step"):
            clips.pop(key,None)
    if getattr(ready,"revision",REVISION)<5:
        for key in ("hesitate","stumble","steady","stepL","stepR","breath","shield","glance","comfort"):
            clips.pop(key,None)
    if getattr(ready,"revision",REVISION)<4:
        for key in ("limp","guarded","assisted"):
            clips.pop(key,None)
    if getattr(ready,"revision",REVISION)<3:
        for key in ("secure","bound_down","bound_steep"):
            clips.pop(key,None)
    if getattr(ready,"revision",REVISION)<2:
        for key in ("detain","board","bound_walk","bound_idle","bound_board"):
            clips.pop(key,None)
    for g in guests:
        title=ready.get(g["title"])
        if not title or g.get("staff") or g.get("trolley"):
            continue
        k=dict(clips,title=title,source=g["title"],sits=g.get("sits"),stride=data["stride"],cycles=1,
               walks=[clips[n] for n in ("walk","easy","brisk")],idles=[clips["idle"],clips["rest"]],
               short=clips["walk"],stoop=clips["ride"][0],retargeted=True)
        for action in ("start","stop"):
            k[action]=(*k[action],30)
        k["bands"]=getattr(ready,"bands",{}).get(g["title"],{})
        if g["title"] in getattr(ready,"grips",{}):
            k["grips"]=ready.grips[g["title"]]
        g["motion"]=k


def choose(pool):
    """Prefer verified emergency rigs. Older installations keep their native cast."""
    return [g["motion"] for g in pool if g.get("motion")] or pool


def fallback_frame(actor,frame):
    """Translate a rejected variant's timeline into the bundled actor's clips."""
    for k,(a,b) in library()["clips"].items():
        if a<=frame<=b:
            to=actor.get(k) or actor["idle" if k=="rest" else "walk"]
            return to[0]+(to[1]-to[0])*(frame-a)/max(1,b-a)
    return actor["idle"][0]


def retry(engine,obj):
    if not obj.title.startswith("MX Motion "):
        return False
    actor=engine.cast.folk[obj.id % len(engine.cast.folk)]
    for guest in engine.gsx:
        if guest.get("motion",{}).get("title")==obj.title:
            guest.pop("motion",None)
    obj.title=actor["title"]
    obj.motion_fallback=actor
    obj.failed=False
    return True
