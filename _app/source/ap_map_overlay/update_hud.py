"""In-game update notice and foreground-only explicit update shortcut.

No networking, capture, or process manipulation here. All installation requests
go to the verified portable update adapter on the GUI thread.
"""
from dataclasses import dataclass
import json, os, tempfile, time
from pathlib import Path

# Only active when an update is actionable and the game or app is focused.
# F6/F8/F9 are already fixed overlay keys. Four single-key choices also
# accommodate the three existing configurable overlay bindings.
_CHORDS=(("F10",(),0x79),("F11",(),0x7A),("F12",(),0x7B),("F7",(),0x76))
UPDATE_SHORTCUTS=tuple(c[0] for c in _CHORDS)
_READY=("available","retryable","check_failed","failed")
_BUSY=("downloading","verifying","installing","restarting","requesting")

@dataclass(frozen=True)
class UpdatePreferences:
    automatic: bool = False
    notify: bool = True
    shortcut: str = "F10"
    last_automatic_offer: str = ""

def load_preferences(path):
    try:
        with Path(path).open("rb") as f:raw=f.read(1025)
        if len(raw)<=1024:
            obj=json.loads(raw)
            if type(obj.get("automatic")) is bool and type(obj.get("notify")) is bool:
                key=obj.get("shortcut","F10")
                last=obj.get("last_automatic_offer","")
                if not isinstance(last,str) or len(last)>128:last=""
                return UpdatePreferences(obj["automatic"],obj["notify"],key if key in UPDATE_SHORTCUTS else "F10",last)
    except (OSError,ValueError,TypeError,AttributeError):
        pass
    return UpdatePreferences()

def save_preferences(path,pref):
    path=Path(path);temp=None
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,prefix=".update-ui-",delete=False) as f:
            temp=Path(f.name);json.dump({"automatic":pref.automatic,"notify":pref.notify,"shortcut":pref.shortcut,"last_automatic_offer":pref.last_automatic_offer},f)
        os.replace(temp,path);temp=None
        return True
    except OSError:return False
    finally:
        if temp is not None:
            try:temp.unlink(missing_ok=True)
            except OSError:pass

def choose_chord(bindings,preferred="F10"):
    used={str(c).strip().upper() for c in bindings}
    ordered=sorted(_CHORDS,key=lambda c:c[0]!=preferred)
    return next(c for c in ordered if c[0] not in used)

def notice_text(view,chord):
    if view is None:return ""
    if view.phase=="available":return f"! {'테스트 업데이트' if getattr(view,'reason','')=='preview' else '업데이트'} 있음 · {chord}"
    if view.phase=="retryable":return f"! 재시작 대기 · {chord}"
    if view.phase in _BUSY:return "업데이트 중…"
    if view.phase=="failed" and getattr(view,"reason","")=="disk_space":return f"! 저장 공간 부족 · {chord}"
    if view.phase in ("check_failed","failed"):return f"! 업데이트 재확인 · {chord}"
    if view.phase=="base_required":return "! 설치 파일 확인 필요 · 지원 로그"
    if view.phase=="unknown":return "! 업데이트 상태 확인 필요"
    return ""

def badge_position(snap,w,h,bw,bh,ui_scale,extra=0):
    if snap.minimap_cx>0 and snap.minimap_cy>0 and snap.minimap_ui_scale>0:
        x=snap.minimap_cx+104.5*snap.minimap_ui_scale
        y=snap.minimap_cy-89.5*snap.minimap_ui_scale
    else:
        u=min(w/1920.,h/1080.)
        x=250*u;y=34*u
    y+=round((24+extra)*ui_scale)
    if bw+12>w or bh+12>h:return None
    return (round(max(6,min(w-bw-6,x))),round(max(6,min(h-bh-6,y))))

class UpdateShortcutPoll:
    """Reuse the existing UI-clock poll; never intercept or synthesize input."""
    def __init__(self,read_key,eligible,controller,enabled,bindings,publish,completion_until=0,clock=time.monotonic,preferred=lambda:"F10",resume_failed=False):
        self.read_key=read_key;self.eligible=eligible;self.controller=controller
        self.enabled=enabled;self.bindings=bindings;self.publish=publish;self.preferred=preferred
        self._chord=None;self._held=True;self._last_text=None;self._ready=False
        self.completion_until=completion_until;self.clock=clock;self.resume_failed=resume_failed

    def poll(self):
        ctl=self.controller()
        view=ctl.snapshot() if ctl is not None and self.enabled() else None
        ready=bool(view is not None and view.phase in _READY)
        chord=choose_chord(self.bindings(),self.preferred()) if ready else _CHORDS[0]
        text=notice_text(view,chord[0])
        if view is not None and self.clock()<self.completion_until:
            if self.resume_failed and view.phase not in _BUSY:
                text=f"! 이전 버전 복구 · {chord[0]}" if ready else "! 이전 버전으로 복구"
            elif not text:text="✓ 업데이트 완료"
        if text!=self._last_text:
            self._last_text=text;self.publish(text)
        if not ready or not self.eligible():
            self._held=True;self._ready=False;self._chord=chord
            return
        if not self._ready or chord!=self._chord:self._held=True
        self._ready=True;self._chord=chord
        down=lambda key: bool(self.read_key(key)&0x8000)
        mods=tuple(key for key in (0x11,0x12,0x10) if down(key))
        if not down(chord[2]):
            self._held=False;return
        if self._held:return
        self._held=True
        if set(mods)!=set(chord[1]):return
        current=ctl.snapshot()
        if current.phase!=view.phase or current.offer_id!=view.offer_id:return
        if current.phase in ("available","retryable"):
            if current.offer_id:ctl.request_update(current.offer_id)
        elif current.phase in ("check_failed","failed"):ctl.request_check()
