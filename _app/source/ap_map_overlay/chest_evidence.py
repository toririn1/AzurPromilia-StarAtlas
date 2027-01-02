"""Offline-only chest evidence policy prototype.

Consumes *already classified*, synthetic/replayed observations, not pixels.
No database, capture, timers, disk writes, route progress or completion API.
A correlated candidate is NOT a completion decision or evidence of history.
"""
from dataclasses import dataclass
from enum import Enum
from math import hypot, isfinite

# Uncalibrated conservative fixture values; not production thresholds.
OBSERVE_M = 12.
BIND_M = 4.
MAX_POSITION_ERROR_M = 1.
MAX_FIX_AGE = .25
MAX_FRAME_GAP = .35
MIN_SPAN = .08
MAX_ATTEMPT = 4.
MAX_LOOT_DELAY = 2.5
MAX_CONFIRM = .6
MAX_DRIFT_M = 3.
MAX_SPEED = 45.
MAX_POINTS = 64
MAX_ROWS = 12
MAX_EPISODES = 256

class Prompt(Enum):
    EMPTY = "empty"        # ROI positively readable, no prompt
    CHEST = "chest"        # independently recognized chest-specific interaction
    OTHER = "other"
    UNKNOWN = "unknown"

class Reward(Enum):
    EMPTY = "empty"        # whole relevant loot ROI readable and empty
    CHEST = "chest"        # independently validated chest-source discriminator
    OTHER = "other"        # harvest, combat, quest, unrelated collection, etc.
    GENERIC = "generic"    # actual loot, but origin cannot be distinguished
    UNKNOWN = "unknown"

class Activity(Enum):
    CLEAR = "clear"        # relevant exclusion regions evaluated, not merely absent
    HARVEST = "harvest"
    COMBAT = "combat"
    OTHER = "other"
    UNKNOWN = "unknown"

@dataclass(frozen=True, slots=True)
class Context:
    area: int
    profile: str
    profile_revision: int
    route_revision: int
    window_epoch: int
    capture_epoch: int
    reset_epoch: int       # manual undo / daily reset / catalog or state revision

@dataclass(frozen=True, slots=True)
class Point:
    pid: str
    area: int
    category: str
    x: float
    z: float
    eligible: bool = True
    done: bool = False
    suppressed: bool = False

@dataclass(frozen=True, slots=True)
class Frame:
    context: Context
    frame_id: int
    capture: float
    now: float
    fix_stamp: float
    x: float
    z: float
    error_m: float
    accepted: bool
    overworld: bool
    inventory_complete: bool
    points: tuple[Point, ...]
    prompt: Prompt
    reward: Reward
    activity: Activity
    episode: str | None = None
    rows: tuple[str, ...] = ()

@dataclass(frozen=True, slots=True)
class Candidate:
    """Single-use offline result. Not a durable mark or historical claim."""
    pid: str
    context: Context
    prompt_frames: tuple[int, int]
    loot_frames: tuple[int, int]
    episode: str

@dataclass(frozen=True, slots=True)
class Result:
    stage: str
    reason: str
    candidate: Candidate | None = None

def _number(x):
    return type(x) in (int, float) and abs(x) <= 1e12 and isfinite(x)

def _int(x):
    return type(x) is int and 0 <= x <= 2**63-1

def _token(x):
    return type(x) is str and 0 < len(x) <= 128 and x.isprintable() and not x.isspace()

def _valid(f):
    if type(f) is not Frame or type(f.context) is not Context:
        return False
    c = f.context
    if not _token(c.profile) or not all(_int(v) for v in
            (c.area,c.profile_revision,c.route_revision,c.window_epoch,c.capture_epoch,c.reset_epoch,f.frame_id)):
        return False
    if not all(_number(v) for v in (f.capture,f.now,f.fix_stamp,f.x,f.z,f.error_m)):
        return False
    if not (0 <= f.fix_stamp <= f.capture <= f.now and 0 <= f.error_m <= MAX_POSITION_ERROR_M):
        return False
    if not all(type(v) is bool for v in (f.accepted,f.overworld,f.inventory_complete)):
        return False
    if not (type(f.prompt) is Prompt and type(f.reward) is Reward and type(f.activity) is Activity):
        return False
    if type(f.points) is not tuple or len(f.points)>MAX_POINTS:
        return False
    ids=set()
    for p in f.points:
        if (type(p) is not Point or not _token(p.pid) or not _token(p.category)
                or not _int(p.area) or p.area!=c.area or not _number(p.x) or not _number(p.z)
                or not all(type(v) is bool for v in (p.eligible,p.done,p.suppressed))
                or p.pid in ids):
            return False
        ids.add(p.pid)
    if type(f.rows) is not tuple or len(f.rows)>MAX_ROWS:
        return False
    if not all(_token(v) for v in f.rows) or len(set(f.rows))!=len(f.rows):
        return False
    if f.reward is Reward.EMPTY:
        return f.episode is None and not f.rows
    if f.reward is Reward.UNKNOWN:
        return f.episode is None and not f.rows
    return _token(f.episode) and bool(f.rows)

def _bind(f):
    # Include all competing interactables, even done/suppressed/unsupported.
    # The upstream adapter must guarantee an unfiltered complete spatial query.
    if not f.inventory_complete:
        return None,"incomplete_inventory"
    near = [p for p in f.points if hypot(p.x-f.x,p.z-f.z)-f.error_m<=OBSERVE_M]
    if len(near)!=1:
        return None,"ambiguous" if near else "no_near_point"
    p=near[0]
    if (p.category!="chest" or not p.eligible or p.done or p.suppressed
            or hypot(p.x-f.x,p.z-f.z)+f.error_m>BIND_M):
        return None,"not_bindable"
    return p,"unique"

class ChestEvidence:
    """Bounded, single-threaded, session-local correlation; never marks done.

    Episode tokens come from an independently validated visual continuity
    tracker, not frame ids, arbitrary row ordering or an item-name hash.
    Reuse across ambiguity/reset is rejected. Saturation is fail-closed.
    """
    def __init__(self):
        self._context=None
        self._last=None
        self._high_stamp=-1.
        self._high_now=-1.
        self._capture_generation=None
        self._high_frame=-1
        self._seen=set()
        self._point=None
        self._clear()

    def _clear(self):
        self._phase="baseline"
        self._first=None
        self._prompt=None
        self._prompt_last=None
        self._prompt_seen_at=None
        self._anchor=None
        self._loot=None
        self._point=None

    def reset(self):
        """Called on any lost context, undo, reset, disable or observation cut.
        Never revive old timestamps or reward episode tokens.
        """
        self._clear()
        self._last=None

    def _reject(self,reason):
        self._clear()
        return Result("unknown",reason)

    def _remember(self,episode):
        if episode is None or episode in self._seen:
            return False
        if len(self._seen)>=MAX_EPISODES:
            return False
        self._seen.add(episode)
        return True

    def observe(self,f):
        if not _valid(f):
            self.reset()
            return Result("unknown","invalid_frame")
        # Even a rejected, syntactically valid frame may show old loot.
        # Consume that occurrence token conservatively before continuity checks.
        new_episode=self._remember(f.episode)
        # Never treat replayed or re-ordered frame as another observation.
        if f.capture<=self._high_stamp or f.now<self._high_now:
            self.reset()
            return Result("unknown","duplicate_or_reordered")
        self._high_stamp=f.capture
        self._high_now=f.now
        # Capture generation is a monotonically increasing adapter epoch;
        # route/profile/undo changes must not make old frame IDs new again.
        generation=(f.context.window_epoch,f.context.capture_epoch)
        if self._capture_generation is not None and generation<self._capture_generation:
            self.reset()
            return Result("unknown","old_capture_generation")
        if generation!=self._capture_generation:
            self._capture_generation=generation
            self._high_frame=-1
        if f.frame_id<=self._high_frame:
            self.reset()
            return Result("unknown","duplicate_or_reordered")
        self._high_frame=f.frame_id
        old=self._last
        changed=self._context!=f.context
        self._context=f.context
        self._last=f
        if changed:
            self._clear()
            old=None
        if old is not None and (f.frame_id<=old.frame_id
                or f.capture-old.capture>MAX_FRAME_GAP
                or hypot(f.x-old.x,f.z-old.z)>MAX_SPEED*(f.capture-old.capture)+.5):
            return self._reject("continuity_cut")
        if (not f.accepted or not f.overworld or f.fix_stamp!=f.capture
                or f.now-f.fix_stamp>MAX_FIX_AGE or f.now-f.capture>MAX_FIX_AGE):
            return self._reject("stale_or_unconfirmed_pose")
        if f.activity is not Activity.CLEAR or f.prompt in (Prompt.OTHER,Prompt.UNKNOWN) or f.reward in (Reward.OTHER,Reward.GENERIC,Reward.UNKNOWN):
            return self._reject("conflicting_or_unknown_ui")
        p,reason=_bind(f)
        if p is None:
            return self._reject(reason)
        if self._point is not None and p!=self._point:
            return self._reject("binding_changed")
        if self._anchor is not None and hypot(f.x-self._anchor[0],f.z-self._anchor[1])>MAX_DRIFT_M:
            return self._reject("moved_from_prompt")
        if self._prompt is not None and f.capture-self._prompt[0]>MAX_ATTEMPT:
            return self._reject("attempt_expired")
        empty=f.reward is Reward.EMPTY
        quiet=f.prompt is Prompt.EMPTY and empty
        if self._phase=="baseline":
            if not quiet:
                return self._reject("need_clean_baseline")
            self._point=p
            if self._first is None:
                self._first=(f.capture,f.frame_id)
                return Result("waiting","baseline_first")
            if f.capture-self._first[0]>=MIN_SPAN:
                self._phase="ready"
                return Result("waiting","baseline_confirmed")
            return Result("waiting","baseline_pending")
        if self._phase=="ready":
            if quiet:
                return Result("waiting","await_prompt")
            if f.prompt is not Prompt.CHEST or not empty:
                return self._reject("prompt_required")
            self._prompt=(f.capture,f.frame_id)
            self._anchor=(f.x,f.z)
            self._phase="prompt"
            return Result("pending","prompt_first")
        if self._phase=="prompt":
            if f.prompt is not Prompt.CHEST or not empty:
                return self._reject("prompt_not_confirmed")
            if f.capture-self._prompt[0]>=MIN_SPAN:
                self._prompt_last=(f.capture,f.frame_id)
                self._prompt_seen_at=f.capture
                self._phase="armed"
                return Result("pending","prompt_confirmed")
            return Result("pending","prompt_pending")
        if self._phase=="armed":
            if f.prompt is Prompt.CHEST and empty:
                # Keep original prompt pair, but delay is measured from the
                # most recent positively seen prompt. Total attempt still bounded.
                self._prompt_seen_at=f.capture
                return Result("pending","await_prompt_transition")
            if f.prompt is not Prompt.EMPTY:
                return self._reject("prompt_conflict")
            self._phase="await_loot"
        if self._phase=="await_loot":
            if f.capture-self._prompt_seen_at>MAX_LOOT_DELAY:
                return self._reject("loot_timeout")
            if f.prompt is not Prompt.EMPTY:
                return self._reject("new_prompt_conflict")
            if empty:
                return Result("pending","await_positive_loot")
            if f.reward is not Reward.CHEST or not new_episode:
                return self._reject("loot_not_novel")
            self._loot=(f.capture,f.frame_id,f.episode,frozenset(f.rows))
            self._phase="loot"
            return Result("pending","loot_first")
        if self._phase=="loot":
            stamp,frame_id,episode,rows=self._loot
            if (f.capture-stamp>MAX_CONFIRM or f.prompt is not Prompt.EMPTY
                    or f.reward is not Reward.CHEST or f.episode!=episode or frozenset(f.rows)!=rows):
                return self._reject("loot_confirmation_cut")
            if f.capture-stamp<MIN_SPAN:
                return Result("pending","loot_pending")
            candidate=Candidate(p.pid,f.context,(self._prompt[1],self._prompt_last[1]),(frame_id,f.frame_id),episode)
            self._clear()
            return Result("candidate","correlated_only",candidate)
        return self._reject("invalid_phase")
