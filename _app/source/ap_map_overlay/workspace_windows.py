"""Independent app-owned workspace windows; no game, capture or OS setting changes."""
import logging
from PyQt6.QtCore import Qt

log=logging.getLogger(__name__)

def configure_workspace(window):
    # Parentless Dialog is intentional; keep qwindows' existing stable Dialog
    # rendering path and expose native taskbar/window controls.
    flags=Qt.WindowType.Dialog | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint
    flags|=Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowCloseButtonHint
    window.setWindowFlags(flags)
    window.setWindowModality(Qt.WindowModality.NonModal)
    window.setModal(False)
    if not hasattr(window,'_window_recovery'):
        from .window_recovery import install_window_recovery
        install_window_recovery(window)
    return window

def present_workspace(window):
    """Restore only minimization; never unmaximize/reset selection on reopen."""
    log.info("Workspace presentation: %s visible=%s minimized=%s",type(window).__name__,window.isVisible(),window.isMinimized())
    if window.isMinimized():
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
    # Qt sends native visibility events for show(); do not show an already
    # visible workspace again while the topmost floating menu is changing.
    if not window.isVisible():
        log.info("Workspace showing: %s",type(window).__name__)
        window.show()
    window.raise_()
    window.activateWindow()
    log.info("Workspace presented: %s",type(window).__name__)
    return window
