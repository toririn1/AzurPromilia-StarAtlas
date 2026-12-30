"""Scoped, high-contrast dialog theme; independent of Windows light/dark palette."""
from pathlib import Path
from PyQt6.QtGui import QColor,QPalette
from .desktop_theme import desktop_qss

DARK_STYLE = desktop_qss("""
QDialog#aiRouteDialog, QWidget#aiContent { background: #101A23; color: #EDF3F6; }
QWidget#aiContent { border: 0; }
QWidget { font-family: @UI_FONT@; }
QFrame#aiCard { background: #192630; border: 1px solid #344752; border-radius: 8px; }
QLabel { color: #E5EEF2; background: transparent; border: 0; }
QLabel#aiHeading { font-size: 19px; font-weight: 700; color: #F0F6F8; }
QLabel#aiStepTitle { font-size: 14px; font-weight: 700; color: #EDF5F6; }
QLabel#aiMuted { color: #BACBD3; }
QLabel#aiStatus { color: #E5EEF2; background: #121F28; border: 1px solid #344752; border-radius: 5px; padding: 7px; }
QLabel#aiCount { color: #D8EEE8; font-weight: 600; }
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    color: #EDF3F6; background: #111D26; border: 1px solid #52646E;
    border-radius: 5px; padding: 5px 7px; selection-background-color: #397D72; selection-color: #FFFFFF;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #72AA9E;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {
    color: #9CAFB8; background: #1B2932; border-color: #455761;
}
QPlainTextEdit[readOnly="true"] { background: #16242D; color: #C9D8DF; }
QComboBox::drop-down { border: 0; border-left: 1px solid #455761; width: 24px; }
QComboBox::down-arrow { image: url("@DOWN@"); width: 12px; height: 8px; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url("@UP@"); width: 10px; height: 7px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url("@DOWN@"); width: 10px; height: 7px; }
QComboBox QAbstractItemView, QAbstractItemView {
    background: #192630; color: #EDF3F6; border: 1px solid #52646E;
    selection-background-color: #397D72; selection-color: #FFFFFF; outline: 0;
}
QPushButton, QToolButton {
    background: @UI_BUTTON@; color: #EDF3F6; border: 1px solid @UI_BORDER@;
    border-radius: 6px; padding: 7px 11px; font-weight: 500;
}
QPushButton:hover, QToolButton:hover { background: @UI_HOVER@; border-color: @UI_FOCUS@; }
QPushButton:focus, QToolButton:focus { border: 1px solid @UI_FOCUS@; }
QPushButton:pressed, QToolButton:pressed { background: @UI_PRESSED@; }
QPushButton#aiPrimary { background: @UI_ACCENT@; color: @UI_ACCENT_INK@; border-color: @UI_ACCENT@; font-weight: 600; }
QPushButton#aiPrimary:hover { background: @UI_ACCENT_HOVER@; }
QPushButton#aiPrimary:pressed { background: @UI_ACCENT_PRESSED@; }
QPushButton#aiPrimary:focus { border-color: #EDF8F4; }
QPushButton:disabled, QToolButton:disabled, QPushButton#aiPrimary:disabled {
    background: @UI_DISABLED@; color: @UI_DISABLED_INK@; border-color: @UI_DISABLED_BORDER@;
}
QCheckBox { color: #E5EEF2; background: transparent; spacing: 6px; padding: 3px 0; border:1px solid transparent; border-radius:3px; }
QCheckBox:focus { border-color:#A0C9BF; }
QCheckBox:disabled { color: #9CAFB8; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #7F929B; border-radius: 3px; background: #111D26; }
QCheckBox::indicator:checked { background: @UI_ACCENT@; border: 1px solid #D1F0E9; image:url("@CHECK@"); }
QCheckBox::indicator:indeterminate { background: @UI_ACCENT@; border: 1px solid #D1F0E9; }
QCheckBox::indicator:disabled { background: #293841; border-color: #647680; }
QScrollArea { background: #101A23; border: 0; }
QScrollBar:vertical { background: #17242C; width: 12px; margin: 0; }
QScrollBar:horizontal { background: #17242C; height: 12px; margin: 0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background: @UI_SCROLL@; border-radius: 5px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: #77919D; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; border: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QToolTip { color: #EDF3F6; background: #22323C; border: 1px solid #647980; }
QMessageBox, QInputDialog { background: #192630; color: #EDF3F6; }
""")

def apply_ai_theme(dialog):
    dialog.setObjectName("aiRouteDialog")
    p=QPalette(dialog.palette())
    colors={QPalette.ColorRole.Window:"#101A23",QPalette.ColorRole.WindowText:"#EDF3F6",
            QPalette.ColorRole.Base:"#111D26",QPalette.ColorRole.AlternateBase:"#192630",
            QPalette.ColorRole.Text:"#EDF3F6",QPalette.ColorRole.Button:"#2B3B46",
            QPalette.ColorRole.ButtonText:"#EDF3F6",QPalette.ColorRole.PlaceholderText:"#A9BBC4",
            QPalette.ColorRole.Highlight:"#397D72",QPalette.ColorRole.HighlightedText:"#FFFFFF",
            QPalette.ColorRole.ToolTipBase:"#22323C",QPalette.ColorRole.ToolTipText:"#EDF3F6",
            QPalette.ColorRole.Link:"#9DD0C4",QPalette.ColorRole.BrightText:"#FFFFFF"}
    for group in (QPalette.ColorGroup.Active,QPalette.ColorGroup.Inactive,QPalette.ColorGroup.Disabled):
        for role,value in colors.items():
            if group==QPalette.ColorGroup.Disabled and role in (QPalette.ColorRole.Text,QPalette.ColorRole.WindowText,QPalette.ColorRole.ButtonText,QPalette.ColorRole.PlaceholderText):
                value="#A0B0B8"
            p.setColor(group,role,QColor(value))
    dialog.setPalette(p)
    dialog.setAutoFillBackground(True)
    assets=Path(__file__).resolve().parent/"static"/"assets"
    style=DARK_STYLE
    for key,name in (("@DOWN@","ai_chevron_down.svg"),("@UP@","ai_chevron_up.svg"),("@CHECK@","ai_check.svg")):
        style=style.replace(key,(assets/name).as_posix())
    dialog.setStyleSheet(style)
    from .ui_text_scale import register_window
    register_window(dialog,deferred=True)
