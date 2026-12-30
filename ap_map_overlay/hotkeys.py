"""One canonical spelling and Win32 key mapping for all overlay backends."""
from __future__ import annotations

import math
import time

from .route_labels_ko import snapshot_route_label
from .ui_text_ko import record_label


DEFAULT_HOTKEYS = {
    "hotkey_mark_nearest": "Alt+E",
    "hotkey_undo_mark": "Ctrl+Alt+Z",
    "hotkey_skip_gps": "Alt+N",
}
MODIFIERS = {"Ctrl": 2, "Alt": 1, "Shift": 4}
KEYS = {
    **{chr(v): v for v in (*range(48, 58), *range(65, 91))},
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
    "Backspace": 8, "Tab": 9, "Enter": 13, "Esc": 27, "Space": 32,
    "PageUp": 33, "PageDown": 34, "End": 35, "Home": 36,
    "Left": 37, "Up": 38, "Right": 39, "Down": 40, "Insert": 45, "Delete": 46,
    "Pause": 19, "CapsLock": 20, "ScrollLock": 145,
}
_NAMES = {name.casefold(): name for name in (*MODIFIERS, *KEYS)}
_NAMES.update(control="Ctrl", escape="Esc", pgup="PageUp", pgdown="PageDown",
              pgdn="PageDown", ins="Insert", **{"del": "Delete", "return": "Enter"})


def normalize_hotkey(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("快捷键须为组合键文本")
    parts = [_NAMES.get(p.strip().casefold()) for p in value.split("+")]
    *mods, key = parts
    if key not in KEYS or any(m not in MODIFIERS for m in mods) or len(set(mods)) != len(mods):
        raise ValueError("请按 Ctrl、Alt、Shift 组合或单个字母、数字、功能键")
    result = "+".join([m for m in MODIFIERS if m in mods] + [key])
    if key in {"F6", "F8", "F9"} or result in {"Alt+M", "M", "R", "N", "Tab", "Esc"}:
        raise ValueError("与地图操作键冲突，请换一个组合键")
    return result


def parse_hotkey(value: str) -> tuple[int, int]:
    *mods, key = normalize_hotkey(value).split("+")
    return sum(MODIFIERS[m] for m in mods), KEYS[key]


def validate_hotkeys(settings: dict) -> dict[str, str]:
    keys = {k: normalize_hotkey(settings.get(k, default)) for k, default in DEFAULT_HOTKEYS.items()}
    if len(set(keys.values())) != len(keys):
        raise ValueError("快捷键重复，请为每个操作选择不同的按键")
    return keys


class ForegroundHotkeys:
    """Read each key once per frame. Releasing a modifier never fires a second action."""

    def __init__(self):
        self.names = ()
        self.bindings = {}
        self.held = set()
        self.native = {}
        self.hwnd = 0
        # Latest actual registration attempt, retained across focus loss.
        # Display code compares the recorded names with current settings.
        self.registration_report = None

    def release(self, user32):
        for ident in self.native:
            user32.UnregisterHotKey(self.hwnd, ident)
        self.native.clear()
        self.hwnd = 0
        self.names = ()
        self.held.clear()

    def sync(self, db, user32=None, hwnd=0):
        names = db.hotkey_bindings()
        if names == self.names and hwnd == self.hwnd:
            return
        self.release(user32)
        self.names, self.hwnd = names, hwnd
        self.bindings = {}
        failures = []
        for ident, (name, action) in enumerate(zip(names, DEFAULT_HOTKEYS), 0xA210):
            mods, vk = parse_hotkey(name)
            # Register only while the target owns focus so browser menus (Alt+E)
            # don't take the chord. Fall back to edge polling for occupied keys.
            if hwnd and user32.RegisterHotKey(hwnd, ident, mods | 0x4000, vk):
                self.native[ident] = (action, mods, vk)
            else:
                self.bindings[mods, vk] = action
                if hwnd:
                    failures.append(name)
        if hwnd:
            self.registration_report = (tuple(names), tuple(failures))

    def poll(self, db, get_key_state, user32=None, hwnd=0):
        self.sync(db, user32, hwnd)
        if not self.bindings:
            return ()
        keys = {vk for _, vk in self.bindings if get_key_state(vk) & 0x8000}
        pressed = keys - self.held
        self.held = keys
        if not pressed:
            return ()
        mods = sum(mask for vk, mask in ((0x11, 2), (0x12, 1), (0x10, 4), (0x5B, 8), (0x5C, 8))
                   if get_key_state(vk) & 0x8000)
        return tuple(action for (m, vk), action in self.bindings.items() if m == mods and vk in pressed)

    def dispatch(self, db, engine, gps, get_key_state, user32=None, hwnd=0):
        for action in self.poll(db, get_key_state, user32, hwnd):
            self.trigger(action, db, engine, gps)

    @staticmethod
    def trigger(action, db, engine, gps):
        try:
            run_hotkey(action, db, engine, gps)
        except OSError:
            engine.push_toast("진행 기록 저장 실패", "저장 폴더의 쓰기 권한을 확인하세요.", kind="info")


def skip_with_toast(gps, engine):
    snapshot = gps.get_snapshot() if gps is not None else None
    if getattr(snapshot, "paused", False) is True:
        if engine:
            engine.push_toast("경로 안내 일시정지", "안내를 재개한 뒤 건너뛸 수 있어요.", kind="info")
        return None
    if getattr(snapshot, 'at_manual_warp', False) is True:
        if engine:
            engine.push_toast("먼저 직접 워프해 주세요", "워프 도착 확인 전에는 건너뛸 수 없어요.", kind="info")
        return None
    state = gps.skip_current_waypoint() if gps else None
    if engine:
        if state is None:
            engine.push_toast("진행 중인 경로 없음", "GPS 경로를 먼저 선택하세요.", kind="info")
        elif state.completed:
            engine.push_toast("마지막 지점을 건너뛰어 경로 완료", snapshot_route_label(state), kind="gps_step", explicit_action=True)
        else:
            engine.push_toast(f"현재 지점 건너뜀 · #{state.active_idx + 1}로 이동", snapshot_route_label(state), kind="gps_step", explicit_action=True)
    return state


def run_hotkey(action, db, engine, gps):
    if action == "hotkey_skip_gps":
        return skip_with_toast(gps, engine)
    if action == "hotkey_undo_mark":
        rec = db.undo_last_auto()
        if rec:
            engine.notify_undo(rec["poi_id"])
            engine.push_toast("최근 완료 체크 취소", f"{record_label(db, rec)} · 미완료로 복원", kind="undo", poi_id=rec["poi_id"])
        else:
            engine.push_toast("취소할 기록 없음", "자동 또는 단축키 완료 체크를 취소할 수 있습니다.", kind="info")
        return rec
    if action != "hotkey_mark_nearest":
        raise ValueError("未知快捷键操作")
    snap = engine.get_snapshot()
    if (not db.overlay_enabled or snap.mode != "overworld" or not snap.window_found
            or not snap.player_known or not snap.minimap_confidence > 0
            or not all(map(math.isfinite, (snap.player_wx, snap.player_wz)))
            or (snap.capture_mono and time.perf_counter() - snap.capture_mono > 1.5)):
        engine.push_toast("미니맵 위치 미확인", "필드에서 위치가 확인된 뒤 완료 체크하세요.", kind="info")
        return None
    rec = db.mark_nearest(snap.active_area_id, snap.player_wx, snap.player_wz)
    if rec:
        engine.push_toast(f"완료 체크: {record_label(db, rec)} ({rec['distance_m']:.0f}m)",
                          f"{db.hotkey_undo_mark}로 취소", kind="auto_done", poi_id=rec["poi_id"], distance_m=rec["distance_m"], record_ts=rec["ts"])
    else:
        engine.push_toast("30m 이내에 완료 체크할 지점 없음", "켜진 레이어의 미완료 지점만 검색합니다.", kind="info")
    return rec
