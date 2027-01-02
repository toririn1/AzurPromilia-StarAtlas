"""Read-only route presentation from fresh accepted position observations.

No route cursor, collection state, acquisition, or persistence ownership.
A cursor advance is not evidence of traversal. Only contiguous movement on
the currently directed edge can produce an observed interval.
"""
from dataclasses import dataclass
from math import hypot,isfinite,atan2,degrees

MAX_AGE=.250
MAX_GAP=.250
MAX_SPEED=45.0   # conservative presentation-only continuity envelope
SPEED_SLACK=.35  # position uncertainty, not an additional per-second speed
RUN_MAX_AGE=.75
RUN_MIN_M=2.0
NOISE_M=.12
RETREAT_M=.15
CORRIDOR=6.0
DEVIATION=25.0
MAX_INTERVALS=4096

@dataclass(frozen=True,slots=True)
class NavigationView:
    revision:int=0
    intervals:tuple=()
    status:str="waiting"
    next_m:float|None=None
    remaining_m:float|None=None
    rejoin_m:float|None=None
    turn:str=""
    rejoin_native:tuple|None=None
    observation_mono:float|None=None

def _edge(state,i):
    if not state.connected(i):return None
    a,b=state.waypoints[i:i+2]
    # Explicit transfer boundaries remain discontinuities even when a
    # legacy feature flag suppresses segment display.
    if a.segment_id!=b.segment_id or b.warp_anchor_id:return None
    dx,dz=b.wx-a.wx,b.wz-a.wz
    length=hypot(dx,dz)
    return (a,b,dx,dz,length) if isfinite(length) and length>1e-6 else None

def _projection(edge,x,z):
    a,b,dx,dz,length=edge
    raw=((x-a.wx)*dx+(z-a.wz)*dz)/(length*length)
    t=max(0.,min(1.,raw))
    return raw,t,hypot(x-a.wx-t*dx,z-a.wz-t*dz)

def _turn(state,idx):
    incoming=_edge(state,idx-1);outgoing=_edge(state,idx)
    if idx+1>=len(state.waypoints):return "end"
    if not outgoing:return "transfer" if not state.connected(idx) or state.waypoints[idx].segment_id!=state.waypoints[idx+1].segment_id else ""
    if not incoming:return ""
    a,b,*_=incoming
    _,c,*_=outgoing
    x,y=b.npx-a.npx,b.npy-a.npy
    u,v=c.npx-b.npx,c.npy-b.npy
    if hypot(x,y)<=1e-6 or hypot(u,v)<=1e-6:return ""
    angle=degrees(atan2(x*v-y*u,x*u+y*v))
    return "straight" if abs(angle)<30 else "uturn" if abs(angle)>145 else "right" if angle>0 else "left"

def _bbox(edge):
    a,b,*_=edge
    return min(a.wx,b.wx),min(a.wz,b.wz),max(a.wx,b.wx),max(a.wz,b.wz)

def _near_boxes(a,b,r):
    return a[0]<=b[2]+r and b[0]<=a[2]+r and a[1]<=b[3]+r and b[1]<=a[3]+r

def _point_distance(p,a,b):
    dx,dz=b[0]-a[0],b[1]-a[1]
    l2=dx*dx+dz*dz
    t=max(0.,min(1.,((p[0]-a[0])*dx+(p[1]-a[1])*dz)/l2)) if l2>0 else 0.
    return hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dz)

def _segments_near(a,b,c,d,r):
    # Bounding box first; strict intersection or endpoint distance then
    # covers crossings, collinear overlaps and close parallel corridors.
    ab=(min(a[0],b[0]),min(a[1],b[1]),max(a[0],b[0]),max(a[1],b[1]))
    cd=(min(c[0],d[0]),min(c[1],d[1]),max(c[0],d[0]),max(c[1],d[1]))
    if not _near_boxes(ab,cd,r):return False
    def cross(p,q,s):return (q[0]-p[0])*(s[1]-p[1])-(q[1]-p[1])*(s[0]-p[0])
    if cross(a,b,c)*cross(a,b,d)<0 and cross(c,d,a)*cross(c,d,b)<0:return True
    return min(_point_distance(a,c,d),_point_distance(b,c,d),
               _point_distance(c,a,b),_point_distance(d,a,b))<=r

class RouteNavigation:
    def __init__(self,state,profile):
        self.state=state;self.profile=profile;self.revision=0
        self._rows={};self._count=0;self._intervals=();self._tail=()
        self._stamp=None;self._context=None;self._anchor=None;self._run=None;self._info=None
        self._build_tail()

    def _build_tail(self):
        n=len(self.state.waypoints);tail=[0.]*(n+1)
        self._edges=tuple(_edge(self.state,i) for i in range(max(0,n-1)))
        self._boxes=tuple(_bbox(e) if e else None for e in self._edges)
        for i in range(n-2,-1,-1):
            edge=self._edges[i]
            tail[i]=tail[i+1]+(edge[-1] if edge else 0.)
        self._tail=tuple(tail)
        self._cross_index=None;self._crossers=()

    def _unambiguous(self,i,edge,lo,hi):
        # Cache active-edge candidates on cursor change, not a global nearest
        # route scan on every capture. Never gray an ambiguous overlap.
        if self._cross_index!=i:
            bounds=self._boxes[i]
            self._crossers=tuple(e for j,(e,box) in enumerate(zip(self._edges,self._boxes))
                                 if j!=i and box is not None and _near_boxes(bounds,box,2*CORRIDOR))
            self._cross_index=i
        a,b,dx,dz,length=edge
        p=(a.wx+lo*dx,a.wz+lo*dz);q=(a.wx+hi*dx,a.wz+hi*dz)
        for c,d,*_ in self._crossers:
            if _segments_near(p,q,(c.wx,c.wz),(d.wx,d.wz),2*CORRIDOR):return False
        return True

    def invalidate(self):
        self._anchor=self._run=self._info=None

    def reset(self,state,profile):
        self.state=state;self.profile=profile
        self._rows={};self._count=0;self._intervals=();self.revision+=1
        self._build_tail();self.invalidate()

    def sync(self,state,profile):
        old=self.state
        if (profile!=self.profile or state.waypoints is not old.waypoints or
            state.route_id!=old.route_id or state.area_id!=old.area_id or
            state.lap!=old.lap or state.active_idx<old.active_idx):
            self.reset(state,profile)
        elif state is not old:
            self.state=state
            # Even one-step automatic advance is not proof of the rest of the
            # old edge or of the beginning of the next one.
            self.invalidate()

    def _add(self,i,lo,hi):
        old=self._rows.get(i,())
        merged=[]
        for a,b in sorted((*old,(lo,hi))):
            if merged and a<=merged[-1][1]:
                merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
            else:merged.append((a,b))
        rows=tuple(merged)
        count=self._count+len(rows)-len(old)
        if rows==old or count>MAX_INTERVALS:return
        self._rows[i]=rows;self._count=count
        self._intervals=tuple(sorted(self._rows.items()));self.revision+=1

    def observe(self,state,profile,area,x,z,stamp,now,context=None):
        self.sync(state,profile)
        if (not state.guidance_active or area!=state.area_id or
            not all(type(v) in (int,float) and isfinite(v) for v in (x,z,stamp,now)) or
            not 0<=now-stamp<=MAX_AGE):
            self.invalidate();return
        if self._stamp is not None and stamp<=self._stamp:
            # Duplicate/capture reorder is not a new observation.
            self.invalidate();return
        if context!=self._context:
            self.invalidate();self._context=context
        self._stamp=stamp
        idx=state.active_idx;target=state.target
        distance=hypot(target.wx-x,target.wz-z)
        if not isfinite(distance):self.invalidate();return
        if state.at_manual_warp:
            self.invalidate();self._info=(stamp,NavigationView(status="warp"));return
        edge=self._edges[idx-1] if 0<idx<=len(self._edges) else None
        turn=_turn(state,idx)
        if edge is None:
            self.invalidate()
            status="transfer" if state.at_transfer else "approach"
            # Do not count the discontinuity as a traversable route edge.
            self._info=(stamp,NavigationView(status=status,next_m=distance,
                remaining_m=self._tail[idx],turn=turn))
            return
        raw,t,offset=_projection(edge,x,z)
        length=edge[-1]
        if not all(isfinite(v) for v in (raw,t,offset,self._tail[idx])):self.invalidate();return
        status="off" if offset>DEVIATION else "on"
        a,b,*_=edge
        rejoin=(a.npx+t*(b.npx-a.npx),a.npy+t*(b.npy-a.npy)) if status=="off" else None
        self._info=(stamp,NavigationView(status=status,next_m=distance,
            remaining_m=(1-t)*length+self._tail[idx],
            rejoin_m=offset if status=="off" else None,turn=turn,rejoin_native=rejoin))
        if offset>CORRIDOR or not 0<=raw<=1:
            self._anchor=self._run=None;return
        prior=self._anchor;self._anchor=(stamp,x,z,t)
        if prior is None:return
        ps,px,pz,pt=prior
        dt=stamp-ps;movement=hypot(x-px,z-pz);along=(t-pt)*length
        # Validate each adjacent pair before accumulating. Even a small
        # observation can reveal a discontinuity or an ambiguous crossing.
        lateral=abs((x-px)*edge[3]-(z-pz)*edge[2])/length
        if (not 0<dt<=MAX_GAP or movement>MAX_SPEED*dt+SPEED_SLACK
                or lateral>NOISE_M+.75*abs(along)
                or not self._unambiguous(idx-1,edge,min(pt,t),max(pt,t))):
            self._run=None;return

        # Pending evidence is bounded in time and constant space. Accumulate
        # subthreshold movement rather than continually discarding its start.
        # Small noise is tolerated, but a resolved reversal cuts the run.
        run=self._run
        if run is None or stamp-run[0][0]>RUN_MAX_AGE:
            run=(prior,0,pt,0,0.)
        start,sign,extreme,steps,travel=run
        net=(t-start[3])*length
        if sign and (sign*along < -NOISE_M or sign*(t-extreme)*length < -RETREAT_M):
            self._run=None;return
        if not sign and abs(net)>=NOISE_M:
            sign=1 if net>0 else -1
        extreme=(max(extreme,t) if sign>0 else min(extreme,t) if sign<0 else t)
        steps+=1
        # Remove a bounded observation-noise allowance from path length, not
        # from the net displacement threshold. Repeated jitter cannot add up
        # into credit just because the sample count is high.
        travel+=max(abs(along),movement-NOISE_M)
        duration=stamp-start[0]
        chord=hypot(x-start[1],z-start[2])
        if chord>MAX_SPEED*duration+SPEED_SLACK:
            self._run=None;return
        if (steps>=2 and abs(net)>=RUN_MIN_M and abs(net)>=.8*chord
                and abs(net)>=.8*travel):
            self._add(idx-1,min(start[3],t),max(start[3],t))
            self._run=None
        else:
            self._run=(start,sign,extreme,steps,travel)

    def view(self,state,profile,now):
        if state is not self.state or profile!=self.profile:
            return NavigationView(revision=self.revision)
        status="complete" if state.completed else "paused" if state.paused else "waiting"
        info=self._info
        if state.guidance_active and info is not None and 0<=now-info[0]<=MAX_AGE:
            v=info[1]
            return NavigationView(self.revision,self._intervals,v.status,v.next_m,v.remaining_m,v.rejoin_m,v.turn,v.rejoin_native,info[0])
        return NavigationView(self.revision,self._intervals,status)

def short_label(view,target=''):
    """Small existing HUD/status line; turns are route geometry, not camera."""
    if view.status=="waiting":return "위치 다시 확인 중"
    if view.status=="paused":return "안내 일시정지"
    if view.status=="complete":return "안내 완료"
    if view.status=="warp":return "순간이동 필요"
    if view.next_m is None:return ""
    turn={"straight":"직진","left":"좌회전","right":"우회전","uturn":"되돌기","end":"마지막 지점","transfer":"다음 구간 이동"}.get(view.turn,"")
    if view.status=="off":first=f"이탈 · 복귀 {view.rejoin_m:.0f}m · 다음 {view.next_m:.0f}m"
    elif view.status=="transfer":first=f"구간 이동 · 다음 {view.next_m:.0f}m"
    else:first=f"{target or '다음 지점'} 직선 {view.next_m:.0f}m"+(f" · {turn}" if turn else "")
    return first+f" · 경로 잔여 {view.remaining_m:.0f}m"

def hud_key(view):
    # Keep existing renderer cache sensitive to expiry/status, not capture IDs
    # or observed history changes. Distance quantization matches text.
    if view is None:return None
    def rounded(v):return round(v) if v is not None and isfinite(v) else None
    return (view.status,rounded(view.next_m),rounded(view.remaining_m),rounded(view.rejoin_m),view.turn)

def edge_parts(state,intervals):
    """Only known observed intervals gray; disconnected edges omitted."""
    known=dict(intervals)
    for i in range(len(state.waypoints)-1):
        if _edge(state,i) is None:continue
        cursor=0.
        for lo,hi in known.get(i,()):
            if cursor<lo:yield i,cursor,lo,False
            if lo<hi:yield i,lo,hi,True
            cursor=hi
        if cursor<1.:yield i,cursor,1.,False
