"""One clock per transfer. All participants remain owned by the medical job."""
import math
import geo
import response
from people import Person, Stretcher


def ease(t):
    t=min(1.,max(0.,t))
    return t*t*(3-2*t)


def chair(e,m):
    route=e.stair_way(m)
    if m["exit"]!="jetway" or any(abs(q[2])>.01 for q in route):
        e.end_medical("Wheelchair service needs a level route",m["id"])
        return
    bed=Stretcher(route[-1],m["amb"].hdg,.95)
    bed.load=6
    m["people"].append(bed)
    e.people.append(bed)
    e.rear_out(m,m["amb"],bed)
    m["step"]=6
    def change(board):
        if m not in e.jobs:
            return
        bed.face=geo.heading(route[0],route[1]) if board else m["amb"].hdg
        m["stage"]="Helping the passenger into the wheelchair" if board else "Helping the passenger into the ambulance"
        m["chair_move"]=(bed,e.clock,board)
    def fetch():
        m["stage"]="Taking the wheelchair to the jetway"
        bed.load,bed.face=6,None
        bed.go(route[-2::-1],lambda:change(True))
    def depart():
        bed.face=None
        bed.load=3
        m["stage"]="Wheeling the passenger to the ambulance"
        bed.go(route[1:],lambda:change(False))
    m["chair_actions"]=(fetch,depart)
    fetch()


def ground(e,m,p,bed,finish):
    patient=m["patient"].obj
    at,h=patient.pos,patient.hdg
    side=min((90,-90),key=lambda s:geo.dist(geo.step(at,h+s,1.35),m["back"]))
    near=geo.step(at,h+side,1.35)
    d=m["doctor"]
    p.withdraw([geo.step(at,h+side,.66)])
    d.withdraw([geo.step(at,h-side,.66)])
    def begin():
        if m not in e.jobs:
            return
        bed.face=(h+180)%360
        p.face,d.face=(h-side)%360,(h+side)%360
        m["stage"]="Transferring the patient to the stretcher"
        m["transfer"]=(e.clock,at,near,p,d,bed,finish)
    bed.go([near],begin)


def walking(e,m,p,way,crew):
    """Meet on the level apron. On a narrow flight keep single file."""
    end=way[-1]
    last=next((i for i in range(len(way)-2,-1,-1) if len(way[i])>2 and way[i][2]>.05),-1)
    join=len(way)-2
    if join<0 or join<=last or geo.dist(way[join][:2],end[:2])<3:
        return False
    start=way[join][:2]
    h=geo.heading(start,end[:2])
    offset=geo.step((0,0),h+90,.70)
    def beside(q):
        return q[0]+offset[0],q[1]+offset[1]
    if any(e.craft.clearance(e.l(beside(q)))<.7 or (e.ac["engines"] and e.engine_zone(e.l(beside(q)))) for q in way[join:]):
        return False
    pair=set()
    def meet(who):
        if m not in e.jobs:
            return
        pair.add(who)
        who.face=h
        if len(pair)==2:
            m["stage"]="A short rest before walking to the ambulance"
            e.after(1.6,start_walk)
    def start_walk():
        if m not in e.jobs:
            return
        m["stage"]="Supporting the passenger to the ambulance"
        m["support"]=(p,crew,start,end[:2],offset,e.clock)
        p.directed=crew.directed=True
        p.obj.hdg=crew.obj.hdg=h
    p.go(way[:join+1],lambda:meet(p))
    def follow():
        if m in e.jobs:
            crew.speed=.93
            crew.go([*way[:join],beside(start)],lambda:meet(crew))
    e.after(4.0,follow)
    return True


def tick(e,m):
    if m.get("kit"):
        t=e.clock-m["kit_time"]
        m["kit"].state=ease((t-2.8)/1.2)
        p,d=m["medic"],m["doctor"]
        if 2<t<6 and not p.way:
            p.face=geo.heading(p.obj.pos,m["kit"].pos)
            response.act(p,"prepare",.35+.25*ease((t-2)/4))
        elif t>=6:
            o=m["patient"].obj
            p.face=geo.heading(p.obj.pos,geo.step(o.pos,o.hdg,-.35))
            if 7<t<10 and not d.way:
                response.act(d,"point",(t-7)/3)
    if "chair_move" in m:
        p,start,board=m["chair_move"]
        elapsed=e.clock-start
        alpha=ease((elapsed-1.3)/2.5)
        p.field_action=70+.4*(alpha if board else 1-alpha)
        if elapsed>=3.9:
            del m["chair_move"]
            if not board:
                m["left"]-=1
                m["amb"].take_in(False)
                if not m["left"]:
                    e.med_loaded(m,p,False)
                    return
            m["chair_actions"][int(board)]()
    if "support" in m:
        p,crew,a,b,offset,start=m["support"]
        dist=geo.dist(a,b)
        travel=min(dist,(e.clock-start)*.79)
        p.obj.pos=geo.lerp(a,b,travel/dist)
        crew.obj.pos=tuple(v+w for v,w in zip(p.obj.pos,offset))
        phase=travel/1.12%1
        clip=p.kind.get("assisted",p.frames)
        p.obj.frame=clip[0]+phase*(clip[1]-clip[0])
        response.act(crew,"support",phase)
        if travel>=dist:
            del m["support"]
            p.directed=crew.directed=False
            e.med_loaded(m,p,False)
            e.after(1.,lambda:e.med_loaded(m,crew,False))
    if "transfer" in m:
        start,a,b,p,d,bed,finish=m["transfer"]
        t=e.clock-start
        patient=m["patient"]
        patient.stand=1 if t>2 else patient.stand
        # The patient and both carriers move on the same lateral track.
        u=ease((t-4)/2.3)
        patient.obj.pos=geo.lerp(a,b,u)
        patient.obj.h=.79*ease((t-3)/1.4)-.08*ease((t-6.3)/.65)
        for actor,sign in ((p,1),(d,-1)):
            if t>=1.4 and not actor.way:
                actor.obj.pos=geo.lerp(a,b,u+sign*.49)
                response.act(actor,"lift",min(.99,(t-1.4)/3.45))
        if t>=7.0:
            del m["transfer"]
            bed.face=None
            p.face=d.face=None
            finish()
    for bed,(start,stretcher) in list(m.get("loading",{}).items()):
        t=e.clock-start
        if t>=1.3:
            bed.field_action=40+.4*ease((t-1.3)/3.3)
        if t>4.7:
            del m["loading"][bed]
            bed.face=None
            e.med_loaded(m,bed,stretcher,True)

