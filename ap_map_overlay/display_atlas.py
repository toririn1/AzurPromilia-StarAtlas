"""Bounded, display-only native atlas loading shared by desktop map views."""
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QImageReader
from .app_meta import resource_root
from .database import RAW_APBM_DIR, AREA_ID_TO_KEY


def load_display_atlas(aid, max_side=2048):
    """Load a square native-frame color atlas, falling back to the vision reference.

    The low-resolution color cache is preferred for thumbnail-sized requests to
    avoid decoding the larger PNG for every catalog page. The village uses its
    dedicated native texture, not the unrelated world cache. No assets are
    modified and no image larger than the requested bound is returned.
    """
    if type(max_side) is not int or not 1 <= max_side <= 2048:
        return None
    paths = []
    if aid == 200000:
        paths.append(RAW_APBM_DIR / "maps" / "native" / "tex_minimap_200000.webp")
    elif aid in (100000, 101000):
        key = AREA_ID_TO_KEY[aid]
        order = (8, 2) if max_side <= 1024 else (2, 8)
        paths.extend(RAW_APBM_DIR / "maps" / "cache" / f"{key}_z7_d{d}.png" for d in order)
    paths.append(resource_root() / "native_atlas" / str(aid) / "reference.jpg")
    for path in paths:
        if not path.is_file():
            continue
        reader = QImageReader(str(path))
        size = reader.size()
        if not size.isValid() or size.width() != size.height() or not 0 < size.width() <= 8192:
            continue
        edge = min(max_side, size.width())
        reader.setScaledSize(QSize(edge, edge))
        image = reader.read()
        if not image.isNull() and image.width() == image.height() and 0 < image.width() <= max_side:
            return image
    return None

def load_detail_atlas(aid):
    """Existing full color map for F9 only; never substitute the village map."""
    if aid not in (100000, 101000):
        return None
    path = RAW_APBM_DIR / "maps" / "cache" / f"{AREA_ID_TO_KEY[aid]}_z7_d2.png"
    if not path.is_file():
        return None
    reader = QImageReader(str(path))
    if reader.size() != QSize(4096, 4096):
        return None
    image = reader.read()
    if image.isNull() or image.size() != QSize(4096, 4096):
        return None
    return image
