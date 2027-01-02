"""Application-local Korean typography. No OS font installation or runtime network."""
from pathlib import Path

from .app_meta import STATIC_DIR

FONT_FILE = STATIC_DIR / "assets" / "fonts" / "PretendardVariable.ttf"
ROUND_FONT_FILE = STATIC_DIR / "assets" / "fonts" / "NanumSquareRoundB.ttf"
FONT_FAMILIES = ("Pretendard Variable", "Pretendard", "Malgun Gothic",
                 "Microsoft YaHei UI", "Segoe UI")


def install_application_font(app, font_path=None, rounded_font_path=None):
    """Register original OFL font for this Qt application, preserving default size/weight."""
    from PyQt6.QtGui import QFont, QFontDatabase

    path = Path(font_path) if font_path is not None else FONT_FILE
    if not path.is_file():
        chosen = QFont(app.font())
        chosen.setFamilies(list(FONT_FAMILIES))
        app.setFont(chosen)
        return False
    font_id = QFontDatabase.addApplicationFont(str(path))
    if font_id < 0 or "Pretendard Variable" not in QFontDatabase.applicationFontFamilies(font_id):
        return False
    # Optional display face, registered only inside this application. The body/HUD font stays Pretendard.
    rounded_path = Path(rounded_font_path) if rounded_font_path is not None else ROUND_FONT_FILE
    if rounded_path.is_file():
        QFontDatabase.addApplicationFont(str(rounded_path))
    chosen = QFont(app.font())
    chosen.setFamilies(list(FONT_FAMILIES))
    app.setFont(chosen)
    return True


def ko_font():
    """Create consistent desktop/HUD font; Korean-capable system fallbacks remain available."""
    from PyQt6.QtGui import QFont

    font = QFont()
    font.setFamilies(list(FONT_FAMILIES))
    return font

def fit_waypoint_font(font, digits, diameter):
    """Keep the existing 1–99 style; fit longer labels inside the badge."""
    if len(digits) <= 2:
        return font
    from PyQt6.QtGui import QFontMetricsF
    # Reserve space for the circular rim; account for glyph bearings.
    available = max(1., diameter * .82)
    size = font.pixelSize()
    while size > 1:
        metrics = QFontMetricsF(font)
        if max(metrics.horizontalAdvance(digits), metrics.boundingRect(digits).width()) <= available:
            break
        size -= 1
        font.setPixelSize(size)
    return font
