"""Short crew cues on the existing evacuation and cabin clocks."""
import geo
import motion


def clip(person,key,side):
    return person.kind.get(key+("L" if side<0 else "R"))


def play(person,frames,t):
    person.obj.frame=motion.sample(frames,min(1.,t*30/max(1,frames[1]-frames[0])))
    return t*30<frames[1]-frames[0]


def check_exit(mate,dt):
    # No extra actors at unsafe doors. The nearest usable station redirects
    # the stream before inspecting its own slide.
    if mate.ev.sea.on or mate.checked:
        return False
    mate.elapsed+=dt
    if mate.redirect:
        seq=clip(mate,"block",mate.exit.side)
        if seq and play(mate,seq,mate.elapsed):
            return True
        mate.redirect=False
        mate.elapsed=0.
    seq=clip(mate,"inspect",mate.exit.side)
    if seq and play(mate,seq,mate.elapsed):
        return True
    mate.checked=True
    return False


def signal(mate,p):
    if mate and not isinstance(mate,tuple) and not mate.leaving:
        mate.cue=clip(mate,"urge" if p.pause else "send",mate.exit.side)
        mate.elapsed=0.


def last(p,dt):
    if p.final_signal:
        p.signal_time+=dt
        return play(p,p.final_signal,p.signal_time)
    return False


def assembly(p):
    ev=p.ev
    if getattr(p,"duty",None) in ("captain","loadmaster"):
        # Face the nearest stationary response lead, without crossing traffic.
        targets=[m for u in ev.e.units if not u.moving and not u.leaving and
                 u.kind in ("command","engine","crash","hazmat","ops")
                 for m in u.crew if not m.prop and not m.obj.dead and not m.way
                 and m.wait<=0 and not getattr(m,"access",None)]
        if targets:
            lead=min(targets,key=lambda m:geo.dist(p.obj.pos,m.obj.pos))
            p.face=geo.heading(p.obj.pos,lead.obj.pos)
        key="manifest" if p.duty=="loadmaster" else "brief"
        if p.since<5. and key in p.kind:
            p.idle=p.kind[key]
            return True
    if p.role=="cabin" and "count" in p.kind:
        arrivals=ev.spots[p.exit.side].get("arrived",0)
        if arrivals!=getattr(p,"tally",0):
            p.tally=arrivals
            p.count_until=p.since+1.55
        if p.since<getattr(p,"count_until",0):
            p.idle=p.kind["count"]
            return True
    if p.idle in [p.kind.get(k) for k in ("brief","manifest","count")]:
        p.idle=p.kind["idle"]
    return False


def handover(scene,dt):
    attendant,elapsed=scene.handoff
    elapsed+=dt
    scene.handoff=attendant,elapsed
    if elapsed<0:
        return
    if not getattr(attendant,"yielded",False):
        attendant.yielded=True
        attendant.obj.alt=None
        attendant.go([scene.spot(scene.row+.14,.54*scene.s)])
        attendant.face=geo.heading(attendant.obj.pos,scene.spot(0)[:2])
    if not attendant.way:
        seq=clip(attendant,"handover",scene.s)
        if seq and play(attendant,seq,max(0.,elapsed-.85)):
            return
        scene.handoff=None
        attendant.idle=attendant.kind.get("talk",attendant.kind["idle"])


def bridge(scene):
    # Pilot profile for the final section of the bridge, relative to L1.
    # No extrapolation to other scenery or an unconfirmed jetway state.
    e=scene.e
    if (scene.way!="jetway" or e.craft.key!="A320" or scene.s!=-1
        or not e.airport or e.airport.icao!="LFPG" or e.jetway.now()!="docked"):
        return []
    gate=e.at_stand()
    if not gate or gate.name!="Gate K 44":
        return []
    return [(*e.w(scene.f+f,scene.r+scene.s*r),scene.spot(0)[2]+dh)
            for f,r,dh in ((0,-.35,0),(0,.2,0),(.05,1.,0),(.26,2.,-.05))]

