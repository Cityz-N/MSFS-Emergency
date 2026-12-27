"""Clip selection and distance-based playback for both editions. No GSX dependency."""
import re
from bisect import bisect_right

import geo


def passenger(block):
    fields = {k.lower():v.strip().strip('"') for k,v in re.findall(r"(?im)^[ \t]*([\w.]+)[ \t]*=[ \t]*([^\r\n]+)",block)}
    title = fields.get("title","")
    def clips(key):
        line=fields.get("couatl.anim_jetwaypassenger_"+key,"")
        out=[]
        for item in line.split('|'):
            m=re.match(r"\s*(\d{1,6})\s+(\d{1,6})(?:\s+(\d{1,3}))?",item)
            if m:
                a,b,hz=int(m[1]),int(m[2]),int(m[3] or 30)
                if 0<=a<=b and 1<=hz<=120:
                    out.append((a,b,hz))
        return out
    def number(key,default,lo,hi):
        try:
            v=float(fields.get('couatl.'+key,default))
            if lo<=v<=hi:
                return v
        except ValueError:
            pass
        return default
    walks=[c for c in clips('walk.0') or clips('walk') if c[1]>c[0]]
    if not title or not walks:
        return None
    idle=clips('idle') or clips('stand') or [(walks[0][0],walks[0][0],30)]
    def one(name):
        return next(iter(clips(name)),None)
    stoop=one('walk.3')
    role=(title+' '+fields.get('couatl.type','')).upper()
    model=fields.get('model',title.split('_Passenger_')[-1]).upper()
    return dict(title=title,walk=walks[0][:2],idle=idle[0][:2],walks=walks,idles=idle,
                start=one('idle_walk'),stop=one('walk_idle'),short=one('walk.1'),
                bend=one('walk.1_walk.3'),bent=stoop,straight=one('walk.3_walk.1'),
                stoop=(stoop[0]+stoop[1])//2 if stoop else None,
                stride=number('step_length',1.22,.55,2.1),cycles=number('step_cycles',3,1,8),
                staff=any(s in role for s in ('PILOT','LOADMASTER','ATTENDANT')),
                trolley=model in ('CASUAL_M_0006','RP_38','RP_40','PILOT_01'))


def sample(clip,u):
    return clip[0]+(clip[1]-clip[0])*min(1.,max(0.,u))


class Tread(tuple):
    """XYZ waypoint with a reference to the measured flight for both directions."""


def stair_path(points,treads,origin,axis):
    # Centre positions of usable treads. Reject the false 2 cm lip at the foot.
    centres=[]
    for i,(z,h) in enumerate(treads):
        w=treads[i+1][0]-z if i+1<len(treads) else .25
        if w>=.10:
            centres.append((z+min(w,.27)*.5,h))
    profile=([z for z,_ in centres],centres,origin,axis)
    for pt in points:
        q=Tread(pt)
        q.profile=profile
        yield q


def contact(q,pos,delta):
    zs,centres,origin,axis=q.profile
    z=(pos[0]-origin[0])*axis[0]+(pos[1]-origin[1])*axis[1]
    j=bisect_right(zs,z)-1
    if not 0<=j<len(zs)-1:
        return None
    a,h=centres[j]
    b,k=centres[j+1]
    if not (.115<=k-h<=.205 and .185<=b-a<=.34):
        return None
    u=(z-a)/(b-a)
    up=delta[0]*axis[0]+delta[1]*axis[1]>0
    fast=k-h>.161
    cycle=((j+u)*(.5 if up else -.5))%1
    return (("up","high") if up else ("down","steep"))[fast], cycle, h+(k-h)*u


class Gait:
    def __init__(self,title,seed):
        self.seed=seed
        self.phase=(seed*.61803398875)%1
        self.stride=(27 if title in ('MX Doctor 2','MX Paramedic 2','MX Reporter') else 26)*1.35/30
        self.moved=0.
        self.trip=0
        self.idle=None
        self.chosen=None
        self.duration=0.
        self.start=0.
        self.stop=0.

    def begin(self,p):
        self.moved=self.duration=0.
        self.trip+=1
        k=p.kind if isinstance(getattr(p,"kind",None),dict) else {}
        self.chosen=None
        self.start=self.stop=0.
        if not k.get('walks') or not p.way:
            return
        d=geo.dist(p.obj.pos,p.way[0][:2])+sum(geo.dist(a[:2],b[:2]) for a,b in zip(p.way,p.way[1:]))
        self.chosen=k['walks'][(self.seed+self.trip)%len(k['walks'])]
        if d<2.1 and k.get('short'):
            self.chosen=k['short']
        for key in ('start','stop'):
            clip=k.get(key)
            if clip and d>1.25 and not (key=='start' and getattr(p,'phase','')=='run'):
                setattr(self,key,min(d*.26,p.speed*.54*(clip[1]-clip[0])/clip[2]))
        if self.start:
            self.phase=-self.start/k.get("stride",self.stride)

    def pose(self,p,dt,dist,step,remaining,paused=False):
        o=p.obj
        k=p.kind if isinstance(getattr(p,"kind",None),dict) else {}
        walking=bool(p.way) and not (paused or p.hold)
        run=bool(p.frames and k.get('run')==p.frames)
        stride=2.9*21/30 if run else k.get('stride',self.stride)
        self.phase+=dist/stride
        self.moved+=dist
        o.lift=0.
        if walking:
            self.idle=None
        if walking and step:
            name,phase,height=step
            if name in k or not p.frames:
                o.lift=height-o.h
                if p.frames:
                    o.frame=sample(k[name],phase)
                else:
                    # Stay below .4 so nearest-integer state and the load stay intact.
                    o.state=10*p.load+(6 if name in ('up','high') else 7)+(.2 if name in ('high','steep') else 0)+phase*.2
                return
            # Stock GSX only supplies walk loops. Phase the shortest one to the steps.
            short=k.get('short')
            o.frame=sample(short or p.frames,phase if short else phase/k.get('cycles',1))
            return
        if not p.frames:
            o.state=(p.walk if walking else p.stand)+10*p.load+(0 if p.prop else .4*(self.phase%1) if walking else p.shift)
            return
        if not walking:
            idle=p.idle or (p.frames[0],p.frames[0])
            if self.idle!=idle:
                self.idle=idle
                self.rest=idle
                self.duration=0.
                if k.get('idles') and idle==k['idle']:
                    self.rest=k['idles'][(self.seed+self.trip)%len(k['idles'])]
                if idle==k.get('idle') and not self.stop:
                    self.duration=(self.phase%1)*(self.rest[1]-self.rest[0])
            self.duration+=dt*(self.rest[2] if len(self.rest)>2 else 30)
            o.frame=self.rest[0]+self.duration%max(1,self.rest[1]-self.rest[0])
            return
        aid=getattr(p,"aid",None)
        if aid and aid in k and not getattr(p,"door",None):
            o.frame=sample(k[aid],self.phase)
            return
        if getattr(p, "door", None) and k.get("bent"):
            centre,axis=p.door
            z=(o.pos[0]-centre[0])*axis[0]+(o.pos[1]-centre[1])*axis[1]
            if z>=.85:
                p.door=None
            elif -1.35<z<.85 and geo.dist(o.pos,centre)<1.55:
                if z<-.55 and k.get("bend"):
                    o.frame=sample(k["bend"],(z+1.35)/.8)
                elif z>.1 and k.get("straight"):
                    o.frame=sample(k["straight"],(z-.1)/.75)
                else:
                    o.frame=sample(k["bent"],(z+.55)/.65)
                return
        if self.start and self.moved<self.start:
            o.frame=sample(k['start'],self.moved/self.start)
        elif self.stop and remaining<self.stop:
            o.frame=sample(k['stop'],1-remaining/self.stop)
        elif self.chosen and not run:
            short=k.get('short')
            if short and remaining<1.6:
                o.frame=sample(short,self.phase%1)
            else:
                cycles=1 if self.chosen==short else k.get('cycles',1)
                o.frame=sample(self.chosen,self.phase%cycles/cycles)
        else:
            o.frame=sample(p.frames,self.phase%1)
