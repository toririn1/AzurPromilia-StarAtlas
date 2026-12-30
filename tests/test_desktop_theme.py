"""Desktop typography and state styling; no capture or user state."""
import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtGui import QFontInfo
from PyQt6.QtWidgets import QApplication,QWidget,QDialog,QLabel,QPushButton
from ap_map_overlay.control_hub_window import STYLE
from ap_map_overlay.ai_dialog_theme import DARK_STYLE,apply_ai_theme
from ap_map_overlay.desktop_theme import TOKENS,desktop_qss
from ap_map_overlay.font_ko import install_application_font

class DesktopThemeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        install_application_font(cls.app)

    def test_common_tokens_resolve(self):
        for style in (STYLE,DARK_STYLE):
            self.assertNotIn("@UI_",style)
            for key in ("BUTTON","BORDER","HOVER","PRESSED","FOCUS","ACCENT","ACCENT_INK"):
                self.assertIn(TOKENS[key],style)
        self.assertEqual(desktop_qss("@UI_ACCENT@"),TOKENS["ACCENT"])

    def test_actual_font_roles(self):
        for root,primary in ((QWidget(),"primary"),(QDialog(),"aiPrimary")):
            if isinstance(root,QDialog):apply_ai_theme(root)
            else:root.setStyleSheet(STYLE)
            ordinary=QPushButton("경로 선택",root)
            important=QPushButton("안내 시작",root);important.setObjectName(primary)
            heading=QLabel("탐험",root);heading.setObjectName("aiHeading" if isinstance(root,QDialog) else "title")
            for widget,weight in ((ordinary,500),(important,600),(heading,700)):
                widget.ensurePolished()
                info=QFontInfo(widget.font())
                self.assertEqual(info.family(),"Pretendard Variable")
                self.assertEqual(int(info.weight()),weight)
            root.deleteLater()

if __name__=="__main__":unittest.main()
