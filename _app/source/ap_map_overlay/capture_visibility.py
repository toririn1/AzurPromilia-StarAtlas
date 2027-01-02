"""Local startup-only capture visibility preference; independent of game/profile data."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

PC = "pc"
MOONLIGHT = "moonlight"
MODES = (PC, MOONLIGHT)
FILENAME = "capture_visibility.json"


def mode_label(mode,win11=False):
    return "WGC 호환 모드 (Lossless Scaling·오리)" if mode==MOONLIGHT else ("WGC 일반 모드 (Windows 11)" if win11 else "DXGI 일반 모드 (Windows 10)")


def mode_detail(mode,win11=False):
    if mode==MOONLIGHT:
        return "WGC로 게임 창을 인식합니다. OBS·원격 등 공유 화면에 오버레이가 보일 수 있습니다. WGC 사용 불가 시 창 캡처(PrintWindow)로 대체합니다."
    if win11:
        return "Windows 11은 일반 PC 모드에서도 WGC를 사용합니다. 공유용 메뉴·F9 제외 정책은 유지되지만 모든 캡처 도구에서 숨김을 보장하지 않습니다."
    return "Windows 10은 전경 게임에서 DXGI(캡처 제외 성공 시), 그 외에는 창 캡처(PrintWindow)를 사용합니다. 공유 화면에서 오버레이를 제외하는 정책입니다."


def read_mode(path: Path) -> str:
    """Missing/corrupt/unrecognized settings fall back to original behavior."""
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        mode = obj.get("mode") if isinstance(obj, dict) else None
        return mode if mode in MODES else PC
    except (OSError, ValueError, UnicodeError):
        return PC


def write_mode(path: Path, mode: str) -> None:
    """Atomically replace only our own settings file, leaving profiles untouched."""
    if mode not in MODES:
        raise ValueError("Unknown capture visibility mode")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                prefix=".capture-visibility-", suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            json.dump({"mode": mode}, stream, ensure_ascii=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        temp = None
    finally:
        if temp is not None:
            try:
                temp.unlink()
            except OSError:
                pass


class CaptureVisibilityPreference:
    """Selected mode persists; session mode is frozen once at startup."""

    def __init__(self, path: Path, *, record_demo: bool = False, override: str | None = None):
        if override is not None and override not in MODES:
            raise ValueError("Unknown capture visibility override")
        self.path = path
        self.selected_mode = read_mode(path)
        # Backward-compatible --record-demo explicitly wins over any other option.
        self.explicit_mode = MOONLIGHT if record_demo else override
        self._session_mode = self.explicit_mode or self.selected_mode

    @property
    def session_mode(self) -> str:
        return self._session_mode

    @property
    def allow_capture(self) -> bool:
        return self._session_mode == MOONLIGHT

    @property
    def restart_required(self) -> bool:
        return self.selected_mode != self._session_mode

    def select(self, mode: str) -> None:
        write_mode(self.path, mode)
        self.selected_mode = mode
