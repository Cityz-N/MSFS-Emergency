"""One clock for the two performers and the patrol car on the apron."""
import math

import geo
import vehicle_access as access
import motion
from people import Obj

CAB, REAR, OUTSIDE = 1, 2, 4
DOOR_TIME = 1.55       # ES_RearLeft/Right travel 100 units at 70 per second
GAP = 1.02


def ease(t):
    t = min(1., max(0., t))
    return t*t*(3-2*t)


def turn(person, heading, dt):
    o = person.obj
    o.hdg = (o.hdg + max(-205*dt, min(205*dt, geo.turn(o.hdg, heading)))) % 360


def circle(at, start, end, radius):
    """Walk around the stationary passenger instead of cutting through them."""
    bearing = geo.heading(at, start)
    angle = geo.turn(bearing, end)
    count = max(1, math.ceil(abs(angle)/32))
    return [geo.step(at, bearing+angle*i/count, radius) for i in range(1,count+1)]


def restrain(p, m, time, dt):
    # The officer stands at the left shoulder. There is room for the forward leg.
    p.directed = m.directed = True
    h = geo.heading(p.obj.pos, m.obj.pos)
    turn(p, h+119, dt)
    turn(m, h+166+27*ease((time-3.)/.9), dt)
    u = min(1., max(0., (time-.85)/6.7))
    p.obj.frame = motion.sample(p.kind["detain"],u)
    m.obj.state = 8 + .4*u
    if u*201 >= 108 and not getattr(p,"cuffs",None) and p.kind.get("bands"):
        p.cuffs = Obj("MX Handcuffs",p.obj.pos,p.obj.hdg)
        p.cuffs.on = p.obj
    return u >= 1.


def handcuffs(p):
    """Attach the steel to the baked wrist midpoint, including during a pause."""
    if not p or p.obj.dead or not getattr(p,"cuffs",None):
        return []
    o,c = p.obj,p.cuffs
    frame = o.frame
    kind = getattr(o,"motion_fallback",None)
    if kind:
        import retarget
        frame = retarget.fallback_frame(kind,frame)
    else:
        kind = p.kind
    bands = kind["bands"]
    i = math.floor(frame)
    a = bands.get(str(i))
    if not a:
        return []
    b = bands.get(str(i+1),a)
    x,y,z = [v+(w-v)*(frame-i) for v,w in zip(a,b)]
    c.pos = geo.to_world(o.pos,o.hdg,z,-x)
    c.hdg,c.h = o.hdg,o.h+o.lift+y
    c.alt = None if o.alt is None else o.alt+(y+o.lift)*3.28084
    return [c]


def bind(p):
    """Keep wrist constraints active while the gait chooses a clip by terrain."""
    k = p.kind
    if not getattr(p,"cuffs",None):
        p.cuffs = Obj("MX Handcuffs",p.obj.pos,p.obj.hdg)
    p.cuffs.on = p.obj
    p.kind = dict(k,walk=k["bound_walk"],idle=k["bound_idle"],board=k["bound_board"],
                  down=k.get("bound_down"),steep=k.get("bound_steep"),
                  walks=None,idles=None,short=None,bent=None)
    p.frames,p.idle = p.kind["walk"],p.kind["idle"]
    p.gait.chosen = p.gait.idle = None
    p.obj.frame = p.idle[0]


class Pickup:
    def __init__(self, p, m, u, more=False):
        self.more = more
        self.p, self.m, self.car = p, m, u
        p.directed = m.directed = False
        if getattr(p,"cuffs",None):
            bind(p)
        p.frames, p.idle, p.speed, p.face = p.kind["walk"], p.kind["idle"], 1.14, None
        m.speed, m.face = 1.55, None
        self.stage, self.t, self.seated = "align", 0., False
        f,r = geo.to_local(u.pos, u.hdg, p.obj.pos)
        self.side = 1 if r >= 0 else -1
        opposite = bool(u.riders and u.riders[0][2]*self.side>0)
        if opposite:
            self.side *= -1
        self.wait = self.at(-2.10, 1.57)
        self.hinge, self.width = u.spec.get("hinge", (-.16, .90))
        self.arm = u.spec.get("handle_arm", .79)
        self.bench = u.spec.get("bench", -.78)
        self.handle = self.at(self.hinge - self.arm - .09, self.width + .64)
        self.path = []
        if opposite:
            rear = -u.spec["len"]/2-1.1
            self.path.extend([self.at(rear,-2.16),self.at(rear,2.16)])
        elif abs(r)<1.9 and abs(f)>u.spec["len"]/2:
            self.path.append(self.at(math.copysign(u.spec["len"]/2+.85, f), 2.16))
        if f>-.85 and not opposite:
            self.path.append(self.at(-1.10, 2.30))
        self.path.append(self.wait)
        # Start from behind even when the arresting officer approached head-on.
        h = geo.heading(p.obj.pos,self.path[0])
        p.face = h
        m.go(circle(p.obj.pos,m.obj.pos,h+180,GAP))
        self.trail = []

    def at(self,f,r):
        return geo.to_world(self.car.pos,self.car.hdg,f,r*self.side)

    def advance(self, stage):
        self.stage, self.t = stage, 0.

    def follow(self):
        # Trace the actual path, including any hold for passing traffic. Never
        # give the officer the passenger's current position as a waypoint.
        p,m = self.p,self.m
        if geo.dist(self.trail[-1],p.obj.pos)>.015:
            self.trail.append(p.obj.pos)
        length = 0.
        target = self.trail[0]
        for i in range(len(self.trail)-1,0,-1):
            a,b = self.trail[i],self.trail[i-1]
            d = geo.dist(a,b)
            if length+d>=GAP:
                target = geo.lerp(a,b,(GAP-length)/d)
                self.trail = self.trail[i-1:]
                break
            length += d
        gap = geo.dist(p.obj.pos,m.obj.pos)
        # The chord of a tight turn can be shorter than its arc.
        if gap<.84 or geo.dist(target,m.obj.pos)<.025:
            m.way = []
        else:
            m.speed = min(1.70, p.speed + max(0.,gap-GAP)*1.5)
            m.way = [(*target,0.)]
        p.hold = gap>1.55
        m.face = geo.heading(m.obj.pos,p.obj.pos)

    def officer_door(self, progress):
        m = self.m
        m.directed = True
        # Follow the handle about the actual hinge, keeping the officer
        # outside its sweep. The extended left hand is left of centre.
        a = math.radians(83 * progress)
        f = self.hinge - self.arm*math.cos(a) + .05*math.sin(a)
        r = self.width + self.arm*math.sin(a) + .05*math.cos(a)
        m.obj.pos = self.at(f-.09-.20*progress, r+.59-.06*progress)
        m.obj.hdg = (geo.heading(m.obj.pos,self.at(f,r))+21) % 360
        m.obj.state = 9 + .4*(.30+.40*progress)

    def tick(self,dt,traffic):
        p,m,u = self.p,self.m,self.car
        self.t += dt
        stage,t = self.stage,self.t
        if stage=="align":
            if not m.way:
                self.trail = [m.obj.pos,p.obj.pos]
                p.face = None
                p.go(self.path)
                self.advance("escort")
        elif stage=="escort":
            self.follow()
            if not p.way and not traffic and geo.dist(m.obj.pos,p.obj.pos)<1.55:
                p.hold = False
                p.face = geo.heading(p.obj.pos,self.handle)
                m.speed, m.face = 1.20, u.hdg-90*self.side
                route = []
                if geo.seg_point(p.obj.pos,m.obj.pos,self.handle)[0]<.90:
                    route = circle(p.obj.pos,m.obj.pos,u.hdg+48*self.side,1.05)
                m.go([*route, self.handle])
                self.advance("handle")
        elif stage=="handle":
            if not m.way:
                m.directed = True
                self.advance("reach")
        elif stage=="reach":
            turn(m,geo.heading(self.handle,self.at(self.hinge-self.arm,self.width+.05))+21,dt)
            m.obj.state = 9 + .12*ease(t/.65)
            if t>=.65:
                u.rear_side = self.side
                u.flag(REAR)
                self.advance("opening")
        elif stage=="opening":
            self.officer_door(min(1.,t/DOOR_TIME))
            if t>=DOOR_TIME:
                p.speed, p.face = .83, u.hdg+90*self.side
                p.go([self.at(-1.05,1.35)])
                self.advance("approach")
        elif stage=="approach":
            if not p.way and not traffic and abs(geo.turn(p.obj.hdg,p.face))<6:
                p.directed = True
                self.advance("boarding")
        elif stage=="boarding":
            # Back into the opening, duck under the frame, then swing legs inside.
            k = min(1.,t/2.1)
            p.obj.frame = motion.sample(p.kind["board"],k)
            # Stay behind the open leaf until the hips clear the sill.
            p.obj.pos = self.at(-1.05+.36*ease(k/.51)+(self.bench+.69)*ease((k-.67)/.33),
                                1.35-.93*ease((k-.22)/.58))
            p.obj.hdg = (u.hdg+90*self.side*(1-ease((k-.66)/.32)))%360
            p.obj.h = .035*ease((k-.44)/.5)
            if k>=1:
                if getattr(p,"cuffs",None) or getattr(p,"keep_seat",False):
                    # Retain this pose on the rear seat. A regular seated twin
                    # would immediately release the wrists on both models.
                    rider = Obj(p.obj.title,p.obj.pos,u.hdg,p.obj.h)
                    rider.frame,rider.on = p.obj.frame,u.obj
                    if hasattr(p.obj,"motion_fallback"):
                        import retarget
                        rider.frame = retarget.fallback_frame(p.obj.motion_fallback,rider.frame)
                    if len(u.riders)<2:
                        u.riders.append((rider,self.bench,.42*self.side,0))
                    if getattr(p,"cuffs",None):
                        p.cuffs.dead = True
                else:
                    u.take_in(False,p.twin if p.twin and p.twin[4]<=1.48 else None)
                p.obj.dead = self.seated = True
                u.flag(REAR,False)
                self.advance("closing")
        elif stage=="closing":
            self.officer_door(1-min(1.,t/DOOR_TIME))
            if t>=DOOR_TIME:
                u.rear_side = 0
                self.advance("release")
        elif stage=="release":
            m.obj.state = 9+.12*(1-ease(t/.45))
            if t>=.45:
                m.directed = False
                if self.more:
                    return True
                m.face = u.hdg-90*self.side
                m.go([self.at(-.80,2.17),self.at(u.spec.get("cab",.14),2.12)])
                u.flag(CAB)
                self.advance("front")
        elif stage=="front":
            if not m.way and t>=DOOR_TIME:
                m.go([access.cab(u,self.side)])
                self.advance("return")
        elif stage=="return":
            if not m.way:
                m.directed=True
                self.advance("sit")
        elif stage=="sit":
            access.sample(m,u,self.side,max(0.,1-t/1.65),enter=True)
            if t>=1.65:
                m.directed=False
                m.obj.on=None
                m.obj.dead=True
                u.flag(CAB|OUTSIDE,False)
                self.advance("shut")
        elif stage=="shut":
            return t>=DOOR_TIME
        return False

    def skip(self):
        """Nothing moved for a long time: go straight to the next state that can finish."""
        p,m,u = self.p,self.m,self.car
        m.way,m.done = [],None
        if not self.seated:
            p.way,p.done,p.hold = [],None,False
            p.directed = m.directed = True
            m.obj.pos = self.handle
            u.rear_side = self.side
            u.flag(REAR)
            self.advance("boarding")
            self.t = 2.1
        elif self.stage in ("closing","release"):
            u.rear_side = 0
            self.advance("release")
            self.t = .45
        else:
            m.obj.dead = True
            u.flag(CAB|OUTSIDE,False)
            self.advance("shut")

    def cancel(self):
        self.p.directed = self.m.directed = self.p.hold = False
        self.car.rear_side = 0
        self.car.flag(CAB|REAR,False)
