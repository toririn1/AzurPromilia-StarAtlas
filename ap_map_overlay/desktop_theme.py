"""Shared desktop-only visual tokens; no runtime animation or capture changes."""
from pathlib import Path

FONT_FAMILY = '"Pretendard Variable", "Pretendard", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI", sans-serif'
TOKENS = {
    "FONT": FONT_FAMILY,
    "BUTTON": "#27343D",
    "BORDER": "#40515B",
    "HOVER": "#32454E",
    "PRESSED": "#20323A",
    "FOCUS": "#A0C9BF",
    "ACCENT": "#82CDB9",
    "ACCENT_HOVER": "#A0DFCD",
    "ACCENT_PRESSED": "#68B9A4",
    "ACCENT_INK": "#18362E",
    "SELECTED": "#28564C",
    "DISABLED": "#243039",
    "DISABLED_INK": "#92A4AD",
    "DISABLED_BORDER": "#394B55",
    "SCROLL": "#526773",
    "CHECK": (Path(__file__).resolve().parent / "static" / "assets" / "ai_check.svg").as_posix(),
}

def desktop_qss(template):
    """Resolve named tokens at construction time; explicit geometry remains local."""
    for name, value in TOKENS.items():
        template = template.replace("@UI_" + name + "@", value)
    return template
