"""Explicit save destination selection, no file creation or user profile."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from PyQt6.QtWidgets import QDialog
from ap_map_overlay import route_save_location as loc

class RouteSaveLocationTests(unittest.TestCase):
    def test_first_save_requires_explicit_folder(self):
        with patch.object(loc.QFileDialog,"getExistingDirectory",return_value="chosen") as picker:
            self.assertEqual(loc.choose_snapshot_parent(None,None),"chosen")
            picker.assert_called_once_with(None,"내 경로 목록을 저장할 폴더","")
    def test_existing_parent_keep_cancel_alternate(self):
        with TemporaryDirectory() as d:
            root=Path(d)/"catalog";root.mkdir()
            with patch.object(loc,"RouteSaveLocationDialog") as factory,patch.object(loc.QFileDialog,"getExistingDirectory",return_value="alternate") as picker:
                dlg=factory.return_value
                dlg.exec.return_value=QDialog.DialogCode.Accepted;dlg.choice="current"
                self.assertEqual(loc.choose_snapshot_parent(None,root),d)
                picker.assert_not_called();factory.assert_called_with(None,Path(d))
                dlg.exec.return_value=QDialog.DialogCode.Rejected
                self.assertEqual(loc.choose_snapshot_parent(None,root),"")
                picker.assert_not_called()
                dlg.exec.return_value=QDialog.DialogCode.Accepted;dlg.choice="other"
                self.assertEqual(loc.choose_snapshot_parent(None,root),"alternate")
                picker.assert_called_once_with(None,"내 경로 목록을 저장할 폴더",d)
    def test_missing_parent_falls_back_to_picker(self):
        with TemporaryDirectory() as d:
            root=Path(d)/"missing"/"catalog"
            with patch.object(loc,"RouteSaveLocationDialog") as factory,patch.object(loc.QFileDialog,"getExistingDirectory",return_value="") as picker:
                self.assertEqual(loc.choose_snapshot_parent(None,root),"")
                factory.assert_not_called()
                picker.assert_called_once_with(None,"내 경로 목록을 저장할 폴더","")
if __name__=="__main__":unittest.main()