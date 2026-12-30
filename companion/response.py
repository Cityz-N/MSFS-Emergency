"""Shared index for the responder animations in build/field_moves.py."""
import math
import re
import geo

ROLES = {"ENGINEER": ("halt","point","radio","wave","pickup","case","hold","carry"),
         "ENGINEER2": ("halt","point","radio","wave"),
         "ROAD": ("sort",),
         "HAZMAT": ("scan","mark","radio"),
         "FIRE": ("feed","brace","retrieve","over"),
         "MEDIC": ("lift","support","prepare"),
         "MEDIC2": ("lift","support","prepare"),
         "DOCTOR": ("lift","point"), "DOCTOR2": ("lift","point")}


def role(p):
    t = p.obj.title
    if t.startswith("MX Doctor"):
        return "DOCTOR"
    if t.startswith("MX Paramedic"):
        return "MEDIC"
    if t.startswith("MX Firefighter"):
        return "FIRE"
    if t.startswith("MX Hazmat"):
        return "HAZMAT"
    return "ENGINEER"


def pose(p, action, phase):
    return 9 + 10*ROLES[role(p)].index(action) + .4*max(0.,min(1.,phase))


def act(p, action, phase):
    p.field_action = pose(p,action,phase)


def apply(p):
    if getattr(p,"field_action",None) is not None:
        p.obj.state,p.field_action = p.field_action,None


def observe(e,oid,title,pos):
    # SimConnect's nearby vehicle list is read only. Ignore unrelated aircraft,
    # baggage tractors when checking tow ownership, and stale sightings.
    if not re.search("fsdt|gsx|couatl",title,re.I):
        return
    if re.search(r"(?:^|[_ ])(?:man|woman|operator|driver|crew|passenger|manhole)\d*(?:$|[_ ])",title,re.I):
        return
    tow = bool(re.search("push.?back|towbar|mototok|goldhofer|trepel|schopf|tpx|lektro",title,re.I))
    if tow or re.search("cater|fuel|stair|loader|bus|baggage|deic|belt|tug|truck|van",title,re.I):
        e.service_sightings[oid] = (pos,e.clock,tow)
        was = e.service_still.get(oid)
        if not was or geo.dist(was[0],pos)>1.:
            e.service_still[oid] = (pos,e.clock)


def external(e):
    return [q for q,t,tow in e.service_sightings.values() if e.clock-t<=2.5]


STILL = 4.              # seconds at one place, then it is parked: ours look for a way around it
PATIENCE = 12.          # seconds that a vehicle of ours waits for one that does not move, if there is no way around
ON_FOOT = 6.            # and somebody who walks


def parked(e):
    """Those that stand there, perhaps for minutes: a caterer, a belt loader."""
    return [e.service_sightings[k][0] for k,(_,since) in e.service_still.items()
            if e.clock-since>=STILL and k in e.service_sightings and e.clock-e.service_sightings[k][1]<=2.5]


def in_way(e,u,left):
    """Metres to a service vehicle on the next part of its way, or None."""
    horizon=min(left, max(9.,u.v*u.v/5+6))
    near=None
    for q in external(e):
        if geo.dist(q,u.pos)>horizon+5:
            continue
        d=next((d for d in range(1,int(horizon)+1,2) if geo.dist(u.path.at(u.s+d),q)<3.1),None)
        if d is not None and (near is None or d<near):
            near=d
    return near


def guides(e,dt):
    from people import Person
    tug=e.tug
    active = e.config["crew"] and tug.step in ("hook","on","down") and not e.gsx_paused and "DEPARTURE" not in e.service_status
    if active:
        nose=e.w(e.craft.nose_gear,0)
        active=not any(tow and geo.dist(q,nose)<12 for q,t,tow in e.service_sightings.values() if e.clock-t<2.5)
    fast = abs(tug.v)>2.35
    if not active or fast:
        for p in e.guides.values():
            p.obj.dead=True
        e.guides.clear()
        return
    le,sweep,_,_=e.craft.wing_shape
    spots=[(0,e.craft.nose_gear,3.3)]
    if not tug.long and e.config.get("wing_walkers",True):
        spots.extend((s,le-sweep+1.5,s*(e.craft.span/2+1.7)) for s in (-1,1))
    for k in list(e.guides):
        if not any(k==s for s,*_ in spots):
            e.guides.pop(k).obj.dead=True
    for s,f,r in spots:
        q=e.w(f,r)
        if any(geo.dist(q,x)<2.8 for x in external(e)) or any(not u.hidden and u is not tug.u and geo.dist(q,u.pos)<u.spec["len"]/2+1 for u in e.units):
            if s in e.guides:
                e.guides.pop(s).obj.dead=True
            continue
        p=e.guides.get(s)
        if not p:
            p=e.guides[s]=Person("MX Ops Agent",q,e.hdg)
            p.directed=True
            e.people.append(p)
        if tug.step=="down":
            p.clearance=min(2.,getattr(p,"clearance",0.)+dt*1.25)
            q=e.w(f, r+math.copysign(p.clearance,r))
        d=geo.dist(p.obj.pos,q)
        if d>.003:
            p.obj.hdg=geo.heading(p.obj.pos,q)
            p.gait.phase+=d/1.41
            p.obj.state=11+.4*(p.gait.phase%1)
        else:
            p.obj.hdg=geo.heading(q,nose)
            p.obj.state=pose(p,"halt" if s else "radio", .45+.07*math.sin(e.clock*2))
        if s==0:
            # Only the tug's nose guide wears the boom headset.
            p.obj.state+=100
        p.obj.pos=q


def tick(e,dt):
    for service,at in list(e.service_status.items()):
        if not 0<=e.clock-at<=2.5:
            del e.service_status[service]
    for oid,(_,t,_) in list(e.service_sightings.items()):
        if not 0<=e.clock-t<=2.5:
            del e.service_sightings[oid]
    for oid in [k for k in e.service_still if k not in e.service_sightings]:
        del e.service_still[oid]
    if e.guides or e.tug.step:
        guides(e,dt)
    command=None
    for u in e.units:
        if u.kind=="command" and not u.moving and not u.leaving and u.crew:
            command=u
        if u.kind=="hazmat":
            spill=next((x for x in e.fires.all.values() if x.team is u and x.covered is not None and x.covered<x.closes),None)
            if spill:
                for i,p in enumerate(p for p in u.crew if not p.prop):
                    if not p.way:
                        left=spill.closes-spill.covered
                        if getattr(p,"spill_id",None)!=id(spill):
                            p.spill_id,p.reached=id(spill),spill.covered
                        elapsed=spill.covered-p.reached
                        if i and left<=7:
                            act(p,"radio",(7-left)/7)
                        else:
                            # Approach and withdraw through the ends of the crouch clip.
                            middle=.5+.09*math.sin(elapsed*1.7)
                            until=left-(7 if i else 0)
                            phase=middle*min(1.,elapsed/1.8)
                            act(p,"mark" if i else "scan",1-(1-phase)*min(1.,until/2))
    if command:
        lead=command.crew[0]
        if not lead.way and not lead.prop:
            teams=[u for u in e.units if u.kind in ("engine","hazmat","ambulance","crash")
                   and not u.leaving and not u.hidden and not u.obj.dead]
            # Prefer the same incident and keep the assignment while it is valid.
            target=min(teams,key=lambda u:(command.event is not None and u.event!=command.event,
                       u.moving, u is not getattr(lead,"assigned",None),geo.dist(lead.obj.pos,u.pos)),default=None)
            lead.assigned=target
            focus=(target.obj.id if target else None, bool(e.rescue.on),
                   len(e.rescue.search),len(e.rescue.medical))
            if getattr(lead,"brief",None)!=focus:
                lead.brief,lead.since=focus,e.clock
            lead.face=geo.heading(lead.obj.pos,target.pos if target else e.pos)
            t=(e.clock-lead.since)%13
            if t<4:
                act(lead,"radio",t/4)
            elif t<8:
                act(lead,"point",(t-4)/4)
            else:
                lead.stand=2.
    for u in e.units:
        if u.kind not in ("ops","engineer"):
            continue
        for p in u.crew:
            if p.prop or p.wait>0 or not p.obj.title.startswith(("MX Ops","MX Engineer")):
                continue
            if p.way and e.service_status and not p.hold:
                # Anticipate crossings on the profile-based inspection route.
                a=p.obj.pos
                b=geo.lerp(a,p.way[0][:2],min(1.,3/max(.01,geo.dist(a,p.way[0][:2]))))
                near=any(geo.dist(q,a)>2 and geo.seg_point(q,a,b)[0]<1.9 for q in external(e))
                # One that stays there does not hold them up for its whole service.
                p.kept=getattr(p,"kept",0.)+dt if near else 0.
                p.hold=near and p.kept<ON_FOOT
            if hasattr(p,"signal_face"):
                if p.way or getattr(p,"ack",0)<=e.clock or p.driver.obj.dead:
                    if not p.way:
                        p.face=p.signal_face
                    del p.signal_face,p.driver
                else:
                    p.face=geo.heading(p.obj.pos,p.driver.pos)
                    if getattr(p,"signalling",-1)>e.clock:
                        p.face=(p.face+18*math.sin(2.4*e.clock))%360
            if p.hold or getattr(p,"signalling",-1)>e.clock:
                act(p,"halt",.5)
                p.ack=e.clock+1.3
            elif getattr(p,"ack",0)>e.clock:
                act(p,"wave",1-(p.ack-e.clock)/1.3)

