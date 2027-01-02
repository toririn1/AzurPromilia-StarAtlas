"""Offline SPECIAL audio-edge correlation. Not wired to a game or sound worker.

Input is already validated, current visual evidence. No coordinates, GPS
measurements, direction, distance, completion or persistence are produced.
No-match is not proof of a readable, clear disk.
"""
from dataclasses import dataclass
from enum import Enum
from math import isfinite

MAX_AGE=.25
MAX_GAP=.35
MIN_HITS=3
MIN_SPAN=.20
CLEAR_HITS=4
CLEAR_SPAN=1.0
COOLDOWN=15.0
SCAN_INTERVAL=.125  # proposed maximum extra scan rate; offline evaluation only

class Scene(Enum):
    PLAY="play"
    MENU="menu"
    HOUSING="housing"
    BIG_MAP="big_map"
    UNKNOWN="unknown"

class Cue(Enum):
    SPECIAL="special"
    NORMAL="normal"       # validated normal, and entire disk known clear of SPECIAL
    CLEAR="clear"         # positive readable/complete disk with no SPECIAL
    AMBIGUOUS="ambiguous"
    UNKNOWN="unknown"     # evaluated but inconclusive
    NOT_SCANNED="not_scanned"

@dataclass(frozen=True,slots=True)
class Context:
    window_epoch:int
    capture_epoch:int
    region:int
    profile_revision:int
    settings_revision:int

@dataclass(frozen=True,slots=True)
class Frame:
    context:Context
    frame_id:int
    capture:float
    now:float
    enabled:bool
    sound_enabled:bool
    scene:Scene
    scene_proven:bool
    minimap_proven:bool
    full_disk:bool
    unobscured:bool
    visual:Cue
    radar_current:bool=False  # fresh confirmed hit, never held direction/edge alone
    gps_accepted:bool=False   # informational only
    route_active:bool=False   # informational only

@dataclass(frozen=True,slots=True)
class Decision:
    status:str
    reason:str
    episode:int|None=None
    request_sound:bool=False

def _integer(x):
    return type(x) is int and 0<=x<=2**63-1

def _number(x):
    return type(x) in (int,float) and 0<=x<=1e12 and isfinite(x)

def _valid(f):
    if type(f) is not Frame or type(f.context) is not Context:return False
    c=f.context
    return (all(_integer(v) for v in (f.frame_id,c.window_epoch,c.capture_epoch,c.region,c.profile_revision,c.settings_revision))
        and c.region>0 and _number(f.capture) and _number(f.now) and f.capture<=f.now
        and type(f.scene) is Scene and type(f.visual) is Cue
        and all(type(v) is bool for v in (f.enabled,f.sound_enabled,f.scene_proven,f.minimap_proven,
             f.full_disk,f.unobscured,f.radar_current,f.gps_accepted,f.route_active)))

class SpecialEpisode:
    """One global exposure latch for both paths, conservative across cuts.

    After an episode is spent (including while muted), only sustained *valid*
    clear/normal evidence can rearm. Context changes, occlusion and disabling
    never count as clear evidence. Distinct exposure is not individual identity.
    """
    def __init__(self):
        self._context=None
        self._generation=None
        self._frame=-1
        self._capture=-1.
        self._now=-1.
        self._last_sound=-float("inf")
        self._episode=0
        self._spent=False
        self._cut()

    def _cut(self):
        self._first_hit=None
        self._hits=0
        self._first_clear=None
        self._clears=0

    def invalidate(self):
        """Explicit lost-frame/disable/context cut; never reset the spent latch."""
        self._cut()

    def _unknown(self,reason):
        self._cut()
        return Decision("unknown",reason)

    def observe(self,f):
        if not _valid(f):return self._unknown("invalid")
        if f.capture<=self._capture or f.now<self._now:
            return self._unknown("duplicate_or_reordered")
        generation=(f.context.window_epoch,f.context.capture_epoch)
        if self._generation is not None and generation<self._generation:
            return self._unknown("old_generation")
        if generation!=self._generation:
            self._generation=generation
            self._frame=-1
            self._cut()
        if f.frame_id<=self._frame:
            return self._unknown("duplicate_or_reordered")
        if f.context!=self._context or f.capture-self._capture>MAX_GAP:
            self._cut()
        self._context=f.context
        self._frame=f.frame_id
        self._capture=f.capture
        self._now=f.now
        if not f.enabled:return self._unknown("disabled")
        if f.now-f.capture>MAX_AGE:return self._unknown("stale")
        if not (f.scene is Scene.PLAY and f.scene_proven and f.minimap_proven and f.full_disk and f.unobscured):
            return self._unknown("scene_or_disk_unproven")
        if f.visual in (Cue.UNKNOWN,Cue.AMBIGUOUS):
            return self._unknown("visual_unresolved")
        if f.radar_current and f.visual in (Cue.CLEAR,Cue.NORMAL):
            return self._unknown("source_conflict")
        positive=f.visual is Cue.SPECIAL or f.radar_current
        if positive:
            self._first_clear=None
            self._clears=0
            if self._spent:return Decision("held","same_exposure")
            if self._first_hit is None:self._first_hit=f.capture
            self._hits+=1
            if self._hits<MIN_HITS or f.capture-self._first_hit<MIN_SPAN:
                return Decision("pending","special_confirmation")
            self._spent=True
            self._episode+=1
            self._cut()
            sound=f.sound_enabled and f.now-self._last_sound>=COOLDOWN
            if sound:self._last_sound=f.now
            return Decision("candidate","sound_request" if sound else "muted_or_cooldown",self._episode,sound)
        self._first_hit=None
        self._hits=0
        if f.visual not in (Cue.CLEAR,Cue.NORMAL):
            return self._unknown("no_current_visual_evidence")
        if not self._spent:return Decision("waiting","clear")
        if self._first_clear is None:self._first_clear=f.capture
        self._clears+=1
        if self._clears>=CLEAR_HITS and f.capture-self._first_clear>=CLEAR_SPAN:
            self._spent=False
            self._cut()
            return Decision("waiting","rearmed_by_clear")
        return Decision("held","clear_confirmation")
