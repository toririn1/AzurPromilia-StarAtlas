"""Session-only presentation gate; never persist or pause recognition."""
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True, slots=True)
class DisplayVisibility:
    hidden: bool = False
    epoch: int = 0

_DEFAULT = DisplayVisibility()

def read_display(db):
    value=getattr(db,"display_visibility",None)
    return value if isinstance(value,DisplayVisibility) else _DEFAULT

def display_hidden(db):
    return read_display(db).hidden

def toggle_display(db):
    with db._lock:
        old=read_display(db)
        db.display_visibility=DisplayVisibility(not old.hidden,old.epoch+1)
        return db.display_visibility

def display_label(db):
    return "게임 표시 복원" if display_hidden(db) else "게임 표시 숨기기"

def current_snapshot(snap,hwnd,viewport,now):
    """Require a current bound capture, not a held map image, before restoring."""
    if not hwnd or not viewport or not getattr(snap,"window_found",False):return False
    if getattr(snap,"window_hwnd",0)!=hwnd or getattr(snap,"viewport_screen_rect",None)!=viewport:return False
    stamp=getattr(snap,"capture_mono",0.)
    if type(stamp) not in (int,float) or not isfinite(stamp) or not 0<stamp or not 0<=now-stamp<=.65:return False
    if getattr(snap,"mode",None)=="big_map":
        return getattr(snap,"big_map_view",None) is not None and not getattr(snap,"big_map_hold_frame",False)
    # Unknown is not evidence of a menu; let the existing display policy handle it.
    return True
