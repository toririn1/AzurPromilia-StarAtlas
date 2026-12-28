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
