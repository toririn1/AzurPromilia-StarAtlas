"""Offscreen contrast and consent behavior for owned modal dialogs, no game work."""
import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication,QDialog,QCheckBox,QPushButton,QMessageBox
from ap_map_overlay.public_route_catalog_dialog import confirm_route_dialog
from ap_map_overlay.ai_dialog_theme import apply_ai_theme

class ConfirmThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_simple_confirm_has_own_dark_palette_and_cancel_default(self):
        def inspect(msg):
            self.assertEqual(msg.palette().color(QPalette.ColorRole.Window).name(),"#101a23")
            self.assertEqual(msg.palette().color(QPalette.ColorRole.WindowText).name(),"#edf3f6")
            self.assertIn("QMessageBox, QInputDialog",msg.styleSheet())
            self.assertEqual(msg.standardButton(msg.defaultButton()),QMessageBox.StandardButton.Cancel)
            return QMessageBox.StandardButton.Cancel
        with patch.object(QMessageBox,"exec",inspect):
            self.assertFalse(confirm_route_dialog(None,"경로 확인",False))

    def test_checked_modal_theme_and_all_consents_required(self):
        def inspect(dialog):
            self.assertEqual(dialog.palette().color(QPalette.ColorRole.Window).name(),"#101a23")
            self.assertEqual(dialog.palette().color(QPalette.ColorRole.WindowText).name(),"#edf3f6")
            self.assertIn("QCheckBox::indicator:checked",dialog.styleSheet())
            self.assertIn("QPushButton#aiPrimary:disabled",dialog.styleSheet())
            checks=dialog.findChildren(QCheckBox)
            self.assertEqual(len(checks),3)
            yes=dialog.findChild(QPushButton,"aiPrimary")
            self.assertIsNotNone(yes)
            self.assertFalse(yes.isEnabled())
            for check in checks[:-1]:
                check.setChecked(True)
                self.assertFalse(yes.isEnabled())
            checks[-1].setChecked(True)
            self.assertTrue(yes.isEnabled())
            checks[0].setChecked(False)
            self.assertFalse(yes.isEnabled())
            return QDialog.DialogCode.Rejected
        with patch.object(QDialog,"exec",inspect):
            self.assertFalse(confirm_route_dialog(None,"경로 확인",True,True,True))

if __name__=="__main__":unittest.main()
