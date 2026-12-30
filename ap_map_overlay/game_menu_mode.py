"""Global local preference for the game menu only; no route or capture changes."""
from pathlib import Path
import os,tempfile
from . import app_meta
MODES=("named","icon","label","collapsed","hidden")
def preference_file():return app_meta.state_dir()/"game_menu_mode.txt"
def load_game_menu_mode():
    try:
        with preference_file().open("rb") as file:raw=file.read(33)
        mode=raw.decode("ascii").strip()
        return mode if len(raw)<=32 and mode in MODES else "named"
    except (OSError,UnicodeError):return "named"
def save_game_menu_mode(mode):
    if mode not in MODES:return False
    path=preference_file();tmp=None
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile("w",encoding="ascii",dir=path.parent,prefix=".game-menu-",delete=False) as f:tmp=Path(f.name);f.write(mode+"\n")
        os.replace(tmp,path);return True
    except OSError:return False
    finally:
        if tmp is not None:
            try:tmp.unlink(missing_ok=True)
            except OSError:pass
