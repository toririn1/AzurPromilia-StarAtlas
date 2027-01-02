"""Pure digital gamepad policy. No OS, Qt, device or progress API.

The adapter must produce complete normalized button snapshots, with
verified foreground, device/session identity and synchronous invalidation.
No report may grant focus, simulate a key or authorize a durable change.
"""
from dataclasses import dataclass
from enum import Enum
from math import isfinite

MAX_AGE=.15
DEBOUNCE=.12
BUTTONS=frozenset(("dpad_up","dpad_down","dpad_left","dpad_right","south","east","west","north","lb","rb"))

class Action(Enum):
    PREVIOUS="previous"
    NEXT="next"
    REVIEW="review" # existing selection or named confirmation; never confirm

@dataclass(frozen=True,slots=True)
class Binding:
    previous:str=""
    next:str=""
    review:str=""

    def valid(self):
        values=(self.previous,self.next,self.review)
        return (all(type(x) is str and (not x or x in BUTTONS) for x in values)
                and len(set(x for x in values if x))==sum(bool(x) for x in values))

    def action(self,button):
        for key,action in ((self.previous,Action.PREVIOUS),(self.next,Action.NEXT),(self.review,Action.REVIEW)):
            if key and button==key:return action
        return None

@dataclass(frozen=True,slots=True)
class Context:
    epoch:int # monotonic adapter generation; change on every eligibility/context cut
    device:str # opaque session-local selected-device identity
    connection:int # monotonic arrival generation; no slot reuse
    enabled:bool=False
    explicit:bool=False
    focused:bool=False
    eligible:bool=False
    modal:bool=False
    connected:bool=False

@dataclass(frozen=True,slots=True)
class Report:
    context:Context
    sequence:int # adapter-global monotonic event ordinal, never reused on reset
    stamp:float
    pressed:frozenset[str] # full digital snapshot, not a partial report

def _int(v):
    return type(v) is int and 0<=v<=2**63-1

def _time(v):
    return type(v) in (int,float) and 0<=v<=1e12 and isfinite(v)

def _context(c):
    return (type(c) is Context and _int(c.epoch) and _int(c.connection)
            and type(c.device) is str and 0<len(c.device)<=128 and c.device.isprintable()
            and all(type(v) is bool for v in (c.enabled,c.explicit,c.focused,c.eligible,c.modal,c.connected)))

class NavigationGate:
    """Constant-space, no repeat, no queue. Every press consumes its neutral arm."""
    def __init__(self,binding=Binding()):
        self.binding=Binding()
        self._epoch=-1
        self._sequence=-1
        self._stamp=-1.
        self._now=-1.
        self._last_action=-1.
        self._context=None
        self._armed=False
        self.configure(binding)

    def configure(self,binding):
        self.binding=binding if type(binding) is Binding and binding.valid() else Binding()
        self.invalidate()

    def invalidate(self):
        self._armed=False

    def observe(self,report,current,now):
        # Keep watermarks on loss/reconfiguration. Only the adapter may
        # assign a new epoch; stale reports cannot revive an earlier session.
        if not _context(current) or not _time(now) or now<self._now:
            self.invalidate();return None
        self._now=now
        if current.epoch<self._epoch:
            self.invalidate();return None
        if current!=self._context:
            if current.epoch==self._epoch:
                self.invalidate();return None
            self._context=current
            self._epoch=current.epoch
            self.invalidate()
        if (type(report) is not Report or report.context!=current
                or not _int(report.sequence) or not _time(report.stamp)
                or type(report.pressed) is not frozenset or len(report.pressed)>len(BUTTONS)
                or not report.pressed<=BUTTONS):
            self.invalidate();return None
        if report.sequence<=self._sequence or report.stamp<self._stamp:
            self.invalidate();return None
        self._sequence=report.sequence
        self._stamp=report.stamp
        if not (current.enabled and current.explicit and current.focused and current.eligible
                and current.connected and not current.modal and 0<=now-report.stamp<=MAX_AGE):
            self.invalidate();return None
        if not report.pressed:
            self._armed=True
            return None
        armed=self._armed
        self.invalidate()
        if not armed or len(report.pressed)!=1:return None
        action=self.binding.action(next(iter(report.pressed)))
        if action is None or (self._last_action>=0 and now-self._last_action<DEBOUNCE):return None
        self._last_action=now
        return action
