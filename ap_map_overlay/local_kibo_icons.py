"""Optional local icon lookup. Never download, copy or bundle the art.

AP_LOCAL_KIBO_ICON_DIR points to an already authorized local folder. Only the
three exact missing official capture IDs are eligible; default public artwork
and generic fallbacks are unchanged. Artwork rights remain with their owners.
"""
from pathlib import Path
import os
import struct

MISSING_IDS={"耶罗达":"500932","蒜绒":"500896","蒜鸟":"500897"}
IDS=frozenset(MISSING_IDS.values())
# Exact audited family final IDs absent from the bundled pixel manifest.
PORTRAIT_IDS=frozenset(("500042","500185","500231","500131","500360","500082","500814","500897","500933"))
PREFIX="/assets/local-kibo/"

def _checked_path(root,pet_id,*,owner_external=True):
    if pet_id not in IDS:return None
    try:
        path_root=Path(root)
        if not path_root.is_absolute() or (owner_external and path_root.drive.upper()!="F:"):return None
        path_root=path_root.resolve()
        if owner_external and path_root.drive.upper()!="F:":return None
        p=(path_root/(pet_id+".png")).resolve()
        if not p.is_relative_to(path_root) or not p.is_file() or not 24<=p.stat().st_size<=256*1024:return None
        with p.open("rb") as f:header=f.read(24)
        if header[:16]!=b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":return None
        w,h=struct.unpack(">II",header[16:24])
        return p if 1<=w<=512 and 1<=h<=512 else None
    except (OSError,ValueError,TypeError,struct.error):
        return None

def local_portrait_path(pet_id):
    """Owner-only family portraits; never served through the Web API."""
    pet_id=str(pet_id)
    root=os.environ.get("AP_LOCAL_KIBO_PORTRAIT_DIR","")
    if not root or pet_id not in PORTRAIT_IDS:return None
    try:
        q=Path(root)
        if not q.is_absolute() or q.drive.upper()!="F:":return None
        q=q.resolve()
        if q.drive.upper()!="F:":return None
        p=(q/(pet_id+".webp")).resolve()
        if not p.is_relative_to(q) or not p.is_file() or not 12<=p.stat().st_size<=256*1024:return None
        with p.open("rb") as f:header=f.read(12)
        if header[:4]!=b"RIFF" or header[8:12]!=b"WEBP":return None
        return p
    except (OSError,ValueError,TypeError):return None

def local_icon_path(pet_id):
    # User-supplied authorized local assets travel with the portable state
    # directory, irrespective of the installation drive. The development-only
    # external override remains restricted to the original owner location.
    from .app_meta import state_dir
    root=state_dir()/"local_assets"/"kibo"
    path=_checked_path(root,str(pet_id),owner_external=False)
    if path is not None:return path
    root=os.environ.get("AP_LOCAL_KIBO_ICON_DIR","")
    return _checked_path(root,str(pet_id)) if root else None

def local_icon_url(raw_name):
    pet_id=MISSING_IDS.get(raw_name)
    return PREFIX+pet_id+".png" if pet_id and local_icon_path(pet_id) is not None else None

def resolve_url(url):
    if not isinstance(url,str) or not url.startswith(PREFIX):return None
    name=url[len(PREFIX):]
    if not name.endswith(".png"):return None
    return local_icon_path(name[:-4])
