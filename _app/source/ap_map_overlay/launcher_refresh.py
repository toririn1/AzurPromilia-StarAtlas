"""Manual source profile: no packaged root launcher to refresh."""
KNOWN_ROOT_LAUNCHERS = frozenset()

def refresh_root_launcher(root, *, known=KNOWN_ROOT_LAUNCHERS):
    return False
