"""Door-relative entry and exit. Each doorway admits only one person at a time."""
import math
import geo
import motion

CAB,REAR,OUTSIDE=1,2,4
# Stage at the working doors. Model-specific cab offsets take precedence.
# Forward, stand-off, seat lateral offset, floor height, profile.
CABS={"police":(.14,1.79,.39,.12,0),"command":(.14,1.79,.39,.12,0),
      "ops":(.60,1.70,.47,.21,0),"engineer":(.43,1.88,.47,.46,1),
      "ambulance":(1.50,1.94,.52,.55,1),"tv":(1.50,1.94,.52,.55,1),
      "engine":(2.15,2.13,.64,1.01,2),"hazmat":(2.15,2.13,.64,1.01,2),
      "crash":(2.25,2.17,.71,1.08,2)}
DURATION=(1.68,1.9,2.28,1.43)


def ease(t):
    t=min(1.,max(0.,t))
    return t*t*(3-2*t)


def cab(u,side):
    f,r,*_=CABS[u.kind]
    return geo.to_world(u.pos,u.hdg,u.spec.get("cab",f),math.copysign(u.spec.get("cab_side",r),side))


def sample(p,u,side,t,rear=False,enter=False):
    """t runs from seated to standing. Reverse travel for entry."""
    f,wide,seat,floor,level=CABS[u.kind]
    f,wide=u.spec.get("cab",f),u.spec.get("cab_side",wide)
    if "cab" in u.spec:
        floor*=.87 if u.kind=="ambulance" else 1.06 if level==2 else 1
    o=p.obj
    if rear:
        level=3
        f=-u.spec["len"]/2+.57-1.52*ease(t)
        right=side*.19
        heading=u.hdg+180
        floor=.55 if u.kind=="ambulance" else .45
        height=floor*(1-ease((t-.35)/.48))
    else:
        out=ease((t-.16)/.78)
        right=side*(seat+(wide-seat)*out)
        heading=u.hdg+side*90*ease((t-.1)/.47)
        height=floor*(1-ease((t-.36)/.49))
        if level==2:
            height=floor*(1-.5*ease((t-.26)/.25)-.5*ease((t-.53)/.33))
    if enter:
        heading-=side*180*ease((t-.12)/.5)
    o.pos=geo.to_world(u.pos,u.hdg,f,right)
    o.on,o.alt,o.h,o.lift,o.hdg=u.obj,None,height,0.,heading%360
    o.state=200+2*level+(side>0)+.4*t


def active(u):
    u.crossings=[a for a in getattr(u,"crossings",()) if not a.p.obj.dead and getattr(a.p,"access",None) is a]
    return u.crossings


def approach(u,a,b):
    """Keep the walk between a side door and the rear staging point outside."""
    fa,ra=geo.to_local(u.pos,u.hdg,a)
    fb,rb=geo.to_local(u.pos,u.hdg,b)
    half=u.spec["len"]/2
    if abs(fa)>half and abs(fb)<half:
        corners=[(fa,rb)]
    elif abs(fb)>half and abs(fa)<half:
        corners=[(fb,ra)]
    elif ra*rb<0 and abs(fa)<half and abs(fb)<half:
        end=math.copysign(half+.9,fa+fb)
        corners=[(end,ra),(end,rb)]
    else:
        corners=[]
    return [geo.to_world(u.pos,u.hdg,f,r) for f,r in corners]+[b]


class Crossing:
    def __init__(self,u,p,side,rear,done):
        self.u,self.p,self.side,self.rear,self.done=u,p,side,rear,done
        self.key=0 if rear else side
        self.elapsed=0.
        self.start=p.obj.pos
        self.heading=p.obj.hdg
        self.duration=DURATION[3 if rear else CABS[u.kind][-1]]
        self.bit=REAR if rear else CAB
        self.delay=.82 if done and not u.flags&self.bit else 0.
        self.passenger=bool(p.frames)
        if self.passenger:
            self.duration=1.22 if rear else 1.55
        p.access=self
        active(u).append(self)
        u.flag(self.bit)

    def tick(self,dt):
        p,u=self.p,self.u
        p.field_action=None
        if p.obj.dead or u.obj.dead or u.moving:
            p.access=None
            p.obj.on=None
            if not p.obj.dead:
                p.obj.h=0.
                if self.done:
                    self.done()
            return
        if p.wait>0:
            p.wait=max(0.,p.wait-dt)
        if next((a for a in active(u) if a.key==self.key),None) is not self:
            if not self.done:
                p.wait=max(p.wait,.01)
            return
        if p.wait>0:
            return
        u.flag(OUTSIDE|self.bit)
        self.elapsed+=dt
        if self.elapsed<self.delay:
            return
        progress=min(1.,(self.elapsed-self.delay)/self.duration)
        t=1-progress if self.done else progress
        if self.passenger:
            passenger(p,u,self.side,self.rear,progress)
        else:
            sample(p,u,self.side,t,self.rear,bool(self.done))
        if self.done:
            blend=ease(progress/.26)
            p.obj.pos=geo.lerp(self.start,p.obj.pos,blend)
            p.obj.hdg=(self.heading+geo.turn(self.heading,p.obj.hdg)*blend)%360
        if progress<1:
            return
        p.access=None
        p.obj.on=None
        p.obj.h=p.obj.lift=0.
        if not any(a.bit==self.bit for a in active(u)) and self.bit==CAB:
            u.flag(CAB,False)
        if self.done:
            self.done()
        else:
            p.obj.state=p.stand+10*p.load+p.shift
            if geo.dist(p.obj.pos,self.start)>.32 and p.way:
                p.way[:0]=[(*q,0.) for q in approach(u,p.obj.pos,self.start)]


def exit_vehicle(u,p,side=None,rear=False):
    if u.kind not in CABS or p.obj.dead or p.obj.title=="MX Medics":
        return
    f,r=geo.to_local(u.pos,u.hdg,p.obj.pos)
    rear=rear or (u.kind=="engineer" and f<-u.spec["len"]/2)
    Crossing(u,p,side or (1 if r>=0 else -1),rear,None)


def enter(u,p,done,rear=False):
    if p.obj.dead or u.obj.dead or u.moving or u.kind not in CABS:
        done()
        return
    f,r=geo.to_local(u.pos,u.hdg,p.obj.pos)
    rear=rear or (u.kind=="engineer" and f<-u.spec["len"]/2)
    side=1 if r>=0 else -1
    point=geo.to_world(u.pos,u.hdg,-u.spec["len"]/2-.95,.19*side) if rear else cab(u,side)
    if geo.dist(p.obj.pos,point)>.52:
        p.go(approach(u,p.obj.pos,point),lambda:Crossing(u,p,side,rear,done))
    else:
        Crossing(u,p,side,rear,done)


def passenger(p,u,side,rear,t):
    """Ground to deck, then a short turn into the aisle."""
    bus=u.kind=="bus"
    if bus:
        f=2.91-.53*ease((t-.64)/.36)
        r=1.83-1.55*ease((t-.12)/.86)
        h=.425*ease((t-.26)/.37)
        yaw=-90-90*ease((t-.64)/.36)
        name="bus_step"
    elif rear:
        f=-u.spec["len"]/2-.95+1.58*ease(t)
        r=.19*side
        h=.55*ease((t-.25)/.46)
        yaw=0
        name="van_step"
    else:
        f=u.spec.get("cab",CABS[u.kind][0])
        r=side*(u.spec.get("cab_side",CABS[u.kind][1])*(1-ease(t))+.57*ease(t))
        h=.49*ease((t-.14)/.28)+.51*ease((t-.53)/.32)
        yaw=-90*side*(1-ease((t-.72)/.28))
        name="truck_step"
    o=p.obj
    o.pos=geo.to_world(u.pos,u.hdg,f,r)
    o.hdg,o.on,o.h,o.alt,o.lift=(u.hdg+yaw)%360,u.obj,h,None,0.
    k=getattr(p,"kind",None) or {}
    clip=k.get(name) or k.get("up") or k.get("short") or p.frames
    if clip:
        o.frame=motion.sample(clip,t)


def queue(ev,bus):
    return sorted((p for p in ev.folk if p.phase=="bus" and p.bus is bus and not p.obj.dead),
                  key=lambda p:p.ticket)


def line(bus,index):
    return geo.to_world(bus.pos,bus.hdg,2.91-.85*index,1.83+min(1.1,index*.86))


def board(ev,bus,dt):
    people=queue(ev,bus)
    for i,p in enumerate(people):
        point=line(bus,i)
        if p.way:
            p.way[-1]=(*point,0.)
            continue
        if p.board_time is None and geo.dist(point,p.obj.pos)>.06:
            p.go([point])
            continue
        p.face=(bus.hdg-90)%360
        if i or abs(bus.v)>.03 or not bus.flags&REAR:
            continue
        if p.board_time is None:
            p.board_time=0.
            p.board_heading=p.obj.hdg
            p.directed=True
        p.board_time+=dt
        t=min(1.,p.board_time/1.12)
        passenger(p,bus,1,False,t)
        p.obj.hdg=(p.board_heading+geo.turn(p.board_heading,p.obj.hdg)*ease(t/.22))%360
        if t>=1:
            twin=p.kind.get("sits")
            if twin and twin[4]-twin[3]<1.55 and len(bus.riders)<len(bus.seats or ()):
                bus.take_in(False,twin)
            else:
                bus.take_in()
            p.obj.dead=True


