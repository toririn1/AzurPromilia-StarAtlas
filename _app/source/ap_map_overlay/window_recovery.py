"""Event-only placement recovery for StarAtlas's own top-level Qt windows.

All coordinates are Qt device-independent logical pixels, including QScreen
availableGeometry. Never multiply by devicePixelRatio or touch game windows.
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QRect, QSize, QTimer
from PyQt6.QtWidgets import QApplication


def choose_work_area(frame: QRect, work_areas, preferred: QRect | None = None) -> QRect | None:
    usable = [QRect(r) for r in work_areas if r.isValid() and not r.isEmpty()]
    if not usable:
        return None
    def score(rect):
        hit = frame.intersected(rect)
        return (max(0, hit.width()) * max(0, hit.height()), rect == preferred)
    return max(usable, key=score)


def _accessible(frame: QRect, work_areas) -> bool:
    # Both ends of the title/control bar reachable, and most of the frame not lost.
    if not frame.isValid():
        return False
    height = min(26, frame.height())
    width = min(100, frame.width())
    left = QRect(frame.x(), frame.y(), width, height)
    right = QRect(frame.x() + frame.width() - width, frame.y(), width, height)
    return (any(r.contains(left) for r in work_areas)
            and any(r.contains(right) for r in work_areas)
            and sum(max(0, frame.intersected(r).width()) * max(0, frame.intersected(r).height())
                    for r in work_areas) >= frame.width() * frame.height() * .5)


def fit_frame(frame: QRect, work: QRect, min_frame: QSize = QSize(1, 1)) -> QRect:
    """Keep requested size when possible; clamp outer frame to logical work area."""
    if not work.isValid() or work.isEmpty():
        return QRect(frame)
    width = min(work.width(), max(1, min_frame.width(), frame.width()))
    height = min(work.height(), max(1, min_frame.height(), frame.height()))
    x = max(work.x(), min(frame.x(), work.x() + work.width() - width))
    y = max(work.y(), min(frame.y(), work.y() + work.height() - height))
    return QRect(x, y, width, height)


class WindowRecovery(QObject):
    """One coalesced callback for Show/restore or actual screen topology events."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.nominal_minimum = QSize(window.minimumSize())
        self._initial = True
        self._scheduled = QTimer(self)
        self._scheduled.setSingleShot(True)
        self._scheduled.timeout.connect(self._recover)
        self._handle = None
        window.installEventFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._screen_added)
            app.screenRemoved.connect(self._screen_changed)
            for screen in app.screens():
                self._watch(screen)

    def _watch(self, screen):
        screen.availableGeometryChanged.connect(self._screen_changed)

    def _screen_added(self, screen):
        self._watch(screen)
        self._screen_changed()

    def _screen_changed(self, *_):
        if self.window.isVisible() and not self.window.isMinimized():
            # Single-shot after Qt/OS has re-bound the window to a remaining screen.
            self._scheduled.start(0)

    def eventFilter(self, obj, event):
        if obj is self.window:
            if event.type() == QEvent.Type.Show:
                self._scheduled.start(0)
            elif event.type() == QEvent.Type.WindowStateChange:
                self._screen_changed()
        return False

    def _connect_handle(self):
        handle = self.window.windowHandle()
        if handle is self._handle:
            return
        if self._handle is not None:
            try:
                self._handle.screenChanged.disconnect(self._screen_changed)
            except (RuntimeError, TypeError):
                pass
        self._handle = handle
        if handle is not None:
            handle.screenChanged.connect(self._screen_changed)

    def _recover(self):
        win = self.window
        if not win.isVisible() or win.isMaximized() or win.isFullScreen() or win.isMinimized():
            return
        app = QApplication.instance()
        if app is None:
            return
        self._connect_handle()
        screens = app.screens()
        work_areas = [screen.availableGeometry() for screen in screens]
        preferred = win.screen()
        preferred_rect = preferred.availableGeometry() if preferred is not None else None
        frame = win.frameGeometry()
        work = choose_work_area(frame, work_areas, preferred_rect)
        if work is None:
            return
        # Outer/native decorations have a nonzero delta in compatibility mode.
        extra_w = max(0, frame.width() - win.width())
        extra_h = max(0, frame.height() - win.height())
        max_client = QSize(max(1, work.width() - extra_w), max(1, work.height() - extra_h))
        effective_min = QSize(min(self.nominal_minimum.width(), max_client.width()),
                              min(self.nominal_minimum.height(), max_client.height()))
        if win.minimumSize() != effective_min:
            win.setMinimumSize(effective_min)
        frame = win.frameGeometry()
        # Normal drag / intentional spanning across monitors stays untouched
        # when the title controls remain usable and neither dimension is oversized.
        if (not self._initial and frame.width() <= work.width() and frame.height() <= work.height()
                and _accessible(frame, work_areas)):
            return
        self._initial = False
        target = fit_frame(frame, work, QSize(effective_min.width() + extra_w,
                                              effective_min.height() + extra_h))
        if (frame.width(), frame.height()) != (target.width(), target.height()):
            win.resize(max(1, target.width() - extra_w), max(1, target.height() - extra_h))
        # Actual size may be limited by child-layout minima on a truly tiny
        # screen. Move only the app-owned window, without hiding/activating it.
        current = win.frameGeometry()
        target = fit_frame(current, work)
        delta = target.topLeft() - current.topLeft()
        if not delta.isNull():
            win.move(win.pos() + delta)


def install_window_recovery(window):
    recovery = WindowRecovery(window)
    # Keep Python reference along with QObject parent ownership.
    window._window_recovery = recovery
    return recovery
