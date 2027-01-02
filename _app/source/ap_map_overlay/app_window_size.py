"""App-window geometry preferences only. No OS DPI, HUD scale or capture changes."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from PyQt6.QtCore import QRect, QSize
from PyQt6.QtWidgets import QApplication, QComboBox
from . import app_meta
from .window_recovery import fit_frame

# Logical window sizes relative to each independent window's normal geometry.
SIZE_MODES = (("small", "작게", .92), ("normal", "기본", 1.), ("large", "크게", 1.25))
_FACTORS = {key: factor for key, _, factor in SIZE_MODES}
_KINDS = {"main", "catalog"}
_PREF_NAME = "ui_window_preferences.json"
_TOOLTIP = "앱 창의 가로·세로 크기만 바꿉니다. 글자 배율과 게임 위 표시 크기는 변경하지 않습니다."


def _preference_file():
    return app_meta.state_dir() / _PREF_NAME


def load_size_modes(path=None):
    path = Path(path) if path is not None else _preference_file()
    try:
        with path.open("rb") as stream:
            raw = stream.read(1025)
        if len(raw) > 1024:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if isinstance(data, dict):
            return {key: value for key, value in data.items()
                    if key in _KINDS and isinstance(value, str) and value in _FACTORS}
    except (OSError, ValueError, UnicodeError):
        pass
    return {}


def remember_size_mode(kind, mode, path=None):
    if kind not in _KINDS or mode not in _FACTORS:
        return False
    path = Path(path) if path is not None else _preference_file()
    temp = None
    try:
        settings = load_size_modes(path)
        settings[kind] = mode
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix="window-size-", suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            json.dump(settings, stream, ensure_ascii=False)
        os.replace(temp, path)
        temp = None
        return True
    except (OSError, ValueError, UnicodeError):
        return False
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass


def wanted_client_size(base: QSize, mode: str) -> QSize:
    factor = _FACTORS.get(mode, 1.)
    return QSize(max(1, round(base.width() * factor)),
                 max(1, round(base.height() * factor)))


def resize_app_window(window, base: QSize, mode: str):
    """Clamp the requested outer frame within the current Qt logical work area."""
    if window.isMaximized() or window.isFullScreen():
        window.showNormal()  # only called from an explicit app-owned resize action
    screen = window.screen()
    if screen is None and QApplication.instance() is not None:
        screen = QApplication.instance().primaryScreen()
    if screen is None:
        window.resize(wanted_client_size(base, mode))
        return
    work = screen.availableGeometry()
    if not work.isValid() or work.isEmpty():
        return
    frame = window.frameGeometry()
    extra_w = max(0, frame.width() - window.width())
    extra_h = max(0, frame.height() - window.height())
    max_client = QSize(max(1, work.width() - extra_w), max(1, work.height() - extra_h))
    # Honor ordinary layout minimums but recover when a tiny remote screen
    # is smaller than the nominal minimum, as WindowRecovery already does.
    recovery = getattr(window, "_window_recovery", None)
    nominal = recovery.nominal_minimum if recovery is not None else window.minimumSize()
    minimum = QSize(min(nominal.width(), max_client.width()),
                    min(nominal.height(), max_client.height()))
    if window.minimumSize() != minimum:
        window.setMinimumSize(minimum)
    desired = wanted_client_size(base, mode)
    desired_frame = QRect(frame.topLeft(), QSize(desired.width()+extra_w, desired.height()+extra_h))
    target = fit_frame(desired_frame, work, QSize(minimum.width()+extra_w, minimum.height()+extra_h))
    window.resize(max(1, target.width()-extra_w), max(1, target.height()-extra_h))
    if window.isVisible():
        actual = window.frameGeometry()
        fitted = fit_frame(actual, work)
        delta = fitted.topLeft() - actual.topLeft()
        if not delta.isNull():
            window.move(window.pos()+delta)


def make_size_selector(window, kind: str, base: QSize):
    """Only user activation writes the app-only preference and changes this window."""
    saved = load_size_modes()
    mode = saved.get(kind, saved.get("main", "normal"))
    control = QComboBox(window)
    control.setAccessibleName("앱 창 크기" if kind == "main" else "경로 목록 창 크기")
    control.setToolTip(_TOOLTIP)
    for key, label, _factor in SIZE_MODES:
        control.addItem(label, key)
    control.setCurrentIndex(control.findData(mode))
    if mode != "normal":
        resize_app_window(window, base, mode)

    def choose(index):
        selected = control.itemData(index)
        if selected not in _FACTORS:
            return
        resize_app_window(window, base, selected)
        saved_ok = remember_size_mode(kind, selected)
        control.setToolTip(_TOOLTIP if saved_ok else _TOOLTIP+" 이번 창에 적용했지만 기본 크기 저장에 실패했습니다.")

    control.activated[int].connect(choose)
    return control
