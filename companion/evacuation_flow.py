"""Evacuation staging on land. No scheduled callbacks or extra SimObjects."""
import math
import geo
import motion

def ease(x):
    x=max(0.,min(1.,x))
    return x*x*(3-2*x)


def release(p,lane):
    # Stable per passenger, including when a previously seen model is reused.
    ev,x=p.ev,p.exit
    seed=(p.order*37+int(abs(x.f)*3))%101
    p.pause=(.32+.25*seed/100) if seed<23 and not p.role and not p.post else 0.
    p.drop=max(0.,x.sill-x.land)
    if not x.model and p.drop<.82 and p.kind.get("stepL"):
        p.low="stepL" if x.side<0 else "stepR"
    if x.model and not p.role and not p.post and p.kind.get("stumble"):
        if seed<(22 if p.drop>3.5 else 12):
            p.landing="stumble"
        elif seed<64:
            p.wants_help=True
    # Reserve time for the landing before dispatch. No hovering on a chute.
    lane["last"]=p
    return p.pause+(.46 if p.landing=="stumble" or p.wants_help else 0.)


def clear(x,lane):
    prev=lane.get("last")
    if not prev or prev.obj.dead:
        return True
    if prev.phase in ("door","jump"):
        return False
    if prev.phase=="down":              # on the stairs, or in the jetway: not on the heels of the one before
        return prev.gait.moved>=1.1
    if prev.phase=="slide":
        return prev.s>=min(2.4,x.long)
    if prev.phase=="up":
        return prev.t>.55 or x.long>3.5
    return True


def select_helper(p):
    if p.post or p.ev.packing:
        return
    helpers=[h for h in p.ev.folk if h.exit is p.exit and h.phase=="help"
             and not h.way and not h.obj.dead and not h.partner
             and (not p.off or p.off*h.post>0)]
    if not helpers:
        return
    h=min(helpers,key=lambda h:geo.dist(p.obj.pos,h.obj.pos))
    h.partner=p
    h.station=h.obj.pos
    h.reset_time=0.
    if p.wants_help and p.kind.get("steady"):
        # Turn towards the landing, not the passenger still high on the slide.
        aim=geo.heading(h.station,p.ev.e.w(*p.exit.foot(h.post)[1]))
        if abs(geo.turn(h.obj.hdg,aim))<85:
            p.helper=h
            p.landing="steady"
            h.face=aim


def mark(rows,u,index):
    # Each rig can have a different sample interval.
    at=min(1.,max(0.,u))*(len(rows)-1)
    i=min(len(rows)-2,int(at))
    return [a+(b-a)*(at-i) for a,b in zip(rows[i][index],rows[i+1][index])]


def assist(h,dt):
    p=h.partner
    if not p:
        return
    o=h.obj
    if p.phase not in ("slide","up","jump") or p.obj.dead:
        h.reset_time+=dt
        u=ease(h.reset_time/.32)
        o.pos=geo.lerp(o.pos,h.station,u)
        o.frame=motion.sample(h.kind["help"],.8+.2*u)
        if u>=1:
            h.partner=None
            o.pos=h.station
            h.face=geo.heading(o.pos,h.ev.e.w(*h.exit.foot(h.post)[1]))
        return
    if p.phase=="slide":
        phase=.28*ease(1-(p.exit.long-p.s)/1.5)
    elif p.phase=="jump":
        phase=.28*ease((p.t-.45)/.55)
    else:
        phase=.28+.52*p.t
    if p.landing=="steady":
        if p.phase=="up":
            return
    else:
        h.face=geo.heading(o.pos,p.obj.pos)
    o.frame=motion.sample(h.kind["help"],phase)


def contact(h,p,dt):
    # Apply both actors' markers at the end of the passenger's tick.
    o=h.obj
    phase=.28+.52*p.t
    if p.phase=="up":
        # The forearm rises during the same portion of the helper's pull.
        left=h.post*p.exit.side>0
        grips=p.kind.get("grips",{}).get("steady")
        if not grips:
            grips=p.ev.e.cast.folk[0].get("grips",{}).get("steady")
        hands=h.kind.get("grips",{}).get("help")
        if hands and grips:
            x,y,z=mark(grips,p.t,1 if left else 2)
            target=geo.to_world(p.obj.pos,p.obj.hdg,z,-x)
            index=2 if left else 1
            phase=.36+.31*ease((p.t-.12)/.65)
            if .28<p.t<.78:
                phase=min((i/100 for i in range(40,71)),key=lambda t:abs(mark(hands,t,index)[1]-y))
            a,_,b=mark(hands,phase,index)
            bearing=geo.heading(h.station,target)
            heading=bearing+math.degrees(math.atan2(a,b))
            want=geo.to_world(target,o.hdg,-b,a)
            weight=ease((p.t-.08)/.24)*ease((1-p.t)/.24)
            dest=geo.lerp(h.station,want,weight)
            o.pos=geo.lerp(o.pos,dest,min(1.,dt*1.65/max(.001,geo.dist(dest,o.pos))))
            h.face=heading%360
            if p.t>.78:
                phase=.67+.13*ease((p.t-.78)/.22)
    o.frame=motion.sample(h.kind["help"],phase)


def place(ev,p,g,n,limit):
    # Trios on either side of a clear approach aisle. Reserve a slot while
    # still running so the rolling crowd budget never double-books it.
    used={q.slot for q in ev.folk if q.exit.side==p.exit.side and q.phase in ("run","wait")}
    p.slot=next(i for i in range(limit+1) if i not in used)
    group,member=divmod(p.slot,3)
    side=1 if group%2 else -1
    row,column=divmod(group//2,3)
    heading=geo.heading(g["at"],ev.e.pos)
    center=geo.to_world(g["at"],heading,(row-2)*2.65,side*(1.85+column*2.52))
    p.center=center
    angle=heading+120*member+group*47
    return geo.step(center,angle,.62)


def reaction(p):
    e=p.ev.e
    if p.ev.packing or p.speaks or p.way or p.role:
        return
    if p.gesture:
        name,start,span=p.gesture
        if e.clock-start<span:
            p.obj.frame=motion.sample(p.kind[name],(e.clock-start)/span)
            return
        p.gesture=None
        p.face=geo.heading(p.obj.pos,p.center)
    if p.since<p.next_reaction:
        return
    p.next_reaction=p.since+9+(p.order%7)
    buddy=next((q for q in p.ev.folk if q is not p and q.phase=="wait" and not q.way
                and not q.obj.dead and not q.role and q.center==p.center
                and geo.dist(q.obj.pos,p.obj.pos)<1.25),None)
    smoke=e.fires.thick()
    for fire in e.fires.outside():
        if fire.out is not None:
            continue
        pos=e.fires.place(fire)
        if pos and geo.dist(pos[0],p.obj.pos)<80 and abs(geo.turn(geo.heading(pos[0],p.obj.pos),e.wind_to))<32:
            smoke=True
            break
    if smoke and p.order%3!=1:
        name="shield"
    elif p.since<5 and p.order%3!=0:
        name="breath"
    elif buddy and not buddy.gesture and p.order%3==0:
        name="comfort"
        p.face=geo.heading(p.obj.pos,buddy.obj.pos)
        buddy.face=geo.heading(buddy.obj.pos,p.obj.pos)
        buddy.next_reaction=buddy.since+3
    else:
        name="glance"
        p.face=geo.heading(p.obj.pos,e.pos)
    if p.kind.get(name):
        p.gesture=(name,e.clock,(p.kind[name][1]-p.kind[name][0])/30)


def traffic(ev,dt):
    # A local grid, rebuilt at 8 Hz. Limit each yield so a blocked crossing
    # cannot prevent boarding or evacuation completion.
    if ev.e.clock<ev.check_at:
        return
    ev.check_at=ev.e.clock+.125
    grid={}
    for p in ev.folk:
        p.pace=1.
        if p.phase not in ("run","bus","away") or not p.way or p.obj.dead:
            continue
        a=p.obj.pos
        key=math.floor(a[0]/2),math.floor(a[1]/2)
        grid.setdefault(key,[]).append(p)
    for (i,j),people in grid.items():
        around=[q for x in (i-1,i,i+1) for y in (j-1,j,j+1) for q in grid.get((x,y),())]
        for p in people:
            a=p.obj.pos
            if p.phase=="run" and p.gait.moved<1.6:
                continue
            h=geo.heading(a,p.way[0])
            next_pos=geo.step(a,h,min(1.45,geo.dist(a,p.way[0])))
            for q in around:
                if p is q:
                    continue
                b=q.obj.pos
                along,lateral=geo.to_local(a,h,b)
                if not 0<along<1.65:
                    continue
                angle=geo.heading(b,q.way[0])
                if abs(geo.turn(h,angle))<50:
                    if abs(lateral)<.59:
                        p.pace=min(p.pace,max(.18,min(1.,(along-.48)*1.25))*q.speed/p.speed)
                elif q.order<p.order and (geo.seg_cross(a,next_pos,b,geo.step(b,angle,1.35)) or abs(lateral)<.48):
                    p.pace=min(p.pace,.24)
            for x in ev.e.lines.all:
                if x.hose and x.outlet and geo.seg_cross(a,next_pos,x.outlet,x.man.obj.pos):
                    p.pace=min(p.pace,.62)
                    break

