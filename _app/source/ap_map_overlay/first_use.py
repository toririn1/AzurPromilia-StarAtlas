"""Optional first-run invitation, independent of profiles and route progress."""
from pathlib import Path
import os
import tempfile

FILENAME="first_use_dismissed.json"


def should_offer(root):
    """Check before startup creates state. Any existing settings imply migration.
    A logs-only directory is not user progress (e.g. a launcher diagnostic).
    Failure to inspect is conservative: do not show an automatic invitation.
    """
    try:
        return not any(p.name!="logs" for p in Path(root).iterdir())
    except FileNotFoundError:
        return True
    except OSError:
        return False


def dismiss(root):
    """Persist only explicit dismissal; manual help is always available."""
    root=Path(root)
    tmp=None
    try:
        root.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=root,
                                         prefix=".first-use-",suffix=".tmp",delete=False) as f:
            tmp=Path(f.name)
            f.write('{"dismissed":true}\n')
        os.replace(tmp,root/FILENAME)
        return True
    except OSError:
        return False
    finally:
        if tmp is not None:
            try:tmp.unlink(missing_ok=True)
            except OSError:pass
