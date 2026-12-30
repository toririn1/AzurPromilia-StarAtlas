"""Independent app-owned workspace windows; no game, capture or OS setting changes."""
from PyQt6.QtCore import Qt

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
    if window.isMinimized():
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
    window.show()
    window.raise_()
    window.activateWindow()
    return window
