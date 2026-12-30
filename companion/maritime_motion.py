"""Motion shared by the ditching actors, launch and medical helicopter."""
import math
import geo

TRANSFER=160/30  # seconds from the grounded stretcher to taut slings


def smooth(t):
    t=min(1.,max(0.,t))
    return t*t*(3-2*t)


def cable(m):
    if m.phase in ("attach","detach"):
        t=min(1.,m.time/TRANSFER)
        # 3 empty, 4 occupied. The animation keeps the wheels at ground level.
        return 60*(m.load+2)+round(50*(t if m.phase=="attach" else 1-t),2)
    return 60*m.load+round(m.pct/2,2)


def float_action(p):
    # Finish each gesture before choosing the next one. Use the same elapsed
    # immersion time when a swimmer is redirected to a different boat.
    e=p.ev.e
    if not getattr(p,"stroke",None) or p.obj.frame>=p.kind[p.stroke][1]-.001:
        n=p.obj.id
        tired=min(1.,p.wet/(65+9*(n%7)))
        near=any(b.obj and not b.obj.dead and b.phase!="leaving" and
                 geo.dist(p.obj.pos,b.obj.pos)<32 for b in e.rescue.boats)
        k=(n+getattr(p,"cycles",0))%6
        p.cycles=getattr(p,"cycles",0)+1
        p.stroke=("signal" if near and k in (0,3) else "scan" if k==1 else
                  "flail2" if tired>.65 or k in (2,4) else "flail0")
        p.stroke_rate=30*(1-.28*tired) if p.stroke!="signal" else 32
        p.obj.frame=float(p.kind[p.stroke][0])
    a,b=p.kind[p.stroke]
    p.obj.frame=min(b,max(a,p.obj.frame)+p.stroke_rate*p.dt)


def raft(p):
    x=p.exit
    if not p.chair or not x.obj:
        return
    a,b=p.kind["brace"+str(p.chair[3])]
    # The raft's actual bob and pitch drive a counter-lean. Do not accumulate
    # motion in p.high, which also anchors the subsequent climb.
    bob=x.obj.h-x.lie
    roll=max(-1.,min(1.,x.obj.pitch*1.3+bob*10))
    p.obj.frame=a+(b-a)*(.5+.5*roll)
    p.obj.h=max(0.,p.high+max(-.06,min(.06,bob-.008*x.obj.pitch*p.chair[0])))


def deck(boat,dt):
    o=boat.obj
    rate=geo.turn(o.hdg,boat.t.e.hdg+boat.dir)/max(.01,dt)
    turn=max(-2.,min(2.,rate*boat.v*.013))
    wave=math.sin(boat.t.e.clock*1.33+boat.wait)*min(1.,boat.v/4)
    want=turn+wave if boat.phase!="there" else 0.
    o.bank+=max(-dt*3,min(dt*3,want-o.bank))
    if boat.phase=="there":
        o.bank=0.
    # Occupancy lives in the integer part. Keep away from the .5 threshold.
    return round(.15+.05*o.bank,3)


def climb_station(m,p,f,r):
    # The two sides of the launch mirror each other. Match the climber's
    # frame, including a paused climb, instead of running a repeating pull.
    side=1 if r>0 else -1
    offset=1 if m.k==0 else -1
    key=p.boarding
    a,b=p.kind[key]
    u=max(0.,min(1.,(p.obj.frame-a)/(b-a)))
    hand="L" if side*offset<0 else "R"
    action=("haul" if key=="climb" else "assist")+hand
    start,end=m.kind[action]
    # The climber comes over the rail, the helper gives ground toward the
    # centreline. z is the measured shoulder travel plus the helper's reach.
    if key=="climb":
        z=1.48+.50*smooth((u*84-43)/13)+.18*smooth((u*84-56)/10)
    else:
        z=1.17+.66*smooth((u*72-14)/18)+.30*smooth((u*72-32)/15)
    target=(max(-4.76,min(-2.51,f+.55*offset)),side*max(.12,min(1.16,abs(r)-z)))
    return target,90.*side,action,start+(end-start)*u

