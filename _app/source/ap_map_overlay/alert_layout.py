"""Installation-local alert placement; no captures, timers or game input."""
from dataclasses import dataclass, asdict, replace
from pathlib import Path
import json
import os
import tempfile

@dataclass(frozen=True, slots=True)
class AlertLayout:
    x: int = 50
    y: int = 9
    linked: bool = True
    toast_x: int = 50
    toast_y: int = 18
    size: int = 100
    opacity: int = 100

DEFAULT = AlertLayout()

def validated(values):
    if not isinstance(values,dict) or set(values)!=set(asdict(DEFAULT)):
        raise ValueError("Invalid alert layout")
    for name in ("x","y","toast_x","toast_y"):
        if type(values[name]) is not int or not 0<=values[name]<=100:
            raise ValueError("Invalid alert position")
    if type(values["linked"]) is not bool:
        raise ValueError("Invalid alert link")
    for name,lo,hi in (("size",70,150),("opacity",30,100)):
        if type(values[name]) is not int or not lo<=values[name]<=hi:
            raise ValueError("Invalid alert appearance")
    return AlertLayout(**values)

def load_layout(path):
    try:
        with Path(path).open("rb") as f:
            data=f.read(1025)
        if len(data)<=1024:
            return validated(json.loads(data))
    except (OSError,ValueError,TypeError,UnicodeError):
        pass
    return DEFAULT

def save_layout(path, layout):
    validated(asdict(layout))
    path=Path(path)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent,prefix="toast-layout.",delete=False) as f:
            tmp=Path(f.name)
            f.write(json.dumps(asdict(layout),separators=(",",":")).encode("ascii"))
        os.replace(tmp,path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

def layout_for(db):
    value=getattr(db,"toast_layout",DEFAULT)
    return value if isinstance(value,AlertLayout) else DEFAULT

def candidate_layout_for(db):
    # A saved layout is authoritative, including values identical to the
    # historical default. Missing/invalid files alone use the new default.
    # Both brief and persistent use the same upper-screen slots.
    return layout_for(db)

def reset_position(layout):
    return replace(layout,x=DEFAULT.x,y=DEFAULT.y,toast_x=DEFAULT.toast_x,toast_y=DEFAULT.toast_y)

def viewport_metrics(w,h,layout):
    from .toast_display import alert_metrics
    return alert_metrics(w,h,max(.85,min(1.55,h/1080.)),layout.size)

def sample_rects(layout,w,h):
    m=viewport_metrics(w,h,layout)
    pw,ph=m[0],m[6]
    cx,cy=candidate_position(layout,w,h,m,pw,ph)
    _,[(tx,ty)]=positions(layout,w,h,m,[(pw,ph)],nearby=True)
    return (cx,cy,pw,ph),(tx,ty,pw,ph)

def _clamp(v,lo,hi):
    return max(lo,min(v,max(lo,hi)))

def _x(w,width,pct,margin):
    return round(margin+(max(0,w-width-2*margin)*pct/100))

def _slot_x(w,slot,pw,pct,margin):
    # Content-sized cards share the centre of the same reserved slot.
    # Actual text width cannot make the chosen anchor drift.
    return round(_x(w,slot,pct,margin)+(slot-pw)/2)

def positions(layout,w,h,metrics,card_sizes,*,nearby):
    """Candidate rectangle + toast group coordinates. Reserve a constant first slot.
    card_sizes is the actual visible toast sprite sizes; max two. Width reserve
    conservatively prevents overlap even when the candidate texture changes.
    """
    width,font,pad,gap,_,brief,detail,_,_=metrics
    margin=min(8,max(0,int(min(w,h)//12)))
    # Font line height reserve: one candidate line; two lines per toast.
    candidate_h=max(detail,2*font+8)
    toast_h=max(detail,3*font+8)
    reserve=2*toast_h+gap
    top=round(_clamp(h*layout.y/100,margin,h-margin-candidate_h-(gap+reserve if layout.linked else 0)))
    cand_x=_x(w,width,layout.x,margin)
    group_h=sum(ph for _,ph in card_sizes)+gap*max(0,len(card_sizes)-1)
    stable_h=max(group_h,min(reserve,max(0,h-2*margin)))
    tx=layout.x if layout.linked else layout.toast_x
    if layout.linked:
        y=top+candidate_h+gap
    else:
        y=round(_clamp(h*layout.toast_y/100,margin,h-margin-stable_h))
        toast_x=_x(w,width,tx,margin)
        horizontal=toast_x<cand_x+width and cand_x<toast_x+width
        if nearby and horizontal and y<top+candidate_h+gap and y+stable_h+gap>top:
            candidates=[v for v in (top-stable_h-gap,top+candidate_h+gap) if margin<=v<=h-margin-stable_h]
            if not candidates:
                candidates=[v for v in (top-group_h-gap,top+candidate_h+gap) if margin<=v<=h-margin-group_h]
            if candidates:
                y=min(candidates,key=lambda v:abs(v-y))
    y=round(_clamp(y,margin,h-margin-group_h))
    out=[]
    for pw,ph in card_sizes:
        out.append((_slot_x(w,width,pw,tx,margin),round(y)))
        y+=ph+gap
    return top,out

def candidate_position(layout,w,h,metrics,pw,ph):
    y,_=positions(layout,w,h,metrics,(),nearby=True)
    margin=min(8,max(0,int(min(w,h)//12)))
    return _slot_x(w,metrics[0],pw,layout.x,margin),round(_clamp(y,margin,h-margin-ph))
