"""Synthetic import recovery: no network, real route data, or live state."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from PyQt6.QtWidgets import QApplication,QMessageBox,QDialog
from ap_map_overlay import shared_route_import_dialog as dialog
from ap_map_overlay.guide_shared_import import validate_guide_public_list

class ImportRecoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def test_wrong_or_private_guide_never_asks_for_reference_files(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"wrong.json"
            for raw in (b"<html>", b'{"routes":[]}',b'{"items":[{"private":true}]}',b'{"items":[],"token":"secret"}'):
                path.write_bytes(raw)
                with patch.object(dialog,"_choose_source",return_value=(dialog.GUIDE,True)),patch.object(dialog,"_pick",return_value=str(path)),patch("ap_map_overlay.guide_reference_dialog.choose_guide_references",side_effect=AssertionError("no reference prompt")),patch.object(dialog,"_show_import_failure") as fail,patch.object(dialog,"save_snapshot",side_effect=AssertionError("no save")),patch("socket.socket",side_effect=AssertionError("network forbidden")):
                    self.assertIsNone(dialog.import_shared_catalog(None,None,None))
                    fail.assert_called_once();self.assertEqual(fail.call_args.args[1],dialog.GUIDE)
    def test_valid_public_envelope_reaches_existing_reference_chooser(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"public.json";path.write_bytes(b'{"items":[]}')
            with patch.object(dialog,"_choose_source",return_value=(dialog.GUIDE,True)),patch.object(dialog,"_pick",return_value=str(path)),patch("ap_map_overlay.guide_reference_dialog.choose_guide_references",return_value=None) as refs,patch.object(dialog,"_show_import_failure") as fail,patch("socket.socket",side_effect=AssertionError("network forbidden")):
                self.assertIsNone(dialog.import_shared_catalog(None,None,None))
                refs.assert_called_once();fail.assert_not_called()
                self.assertEqual(list(Path(tmp).iterdir()),[path])
    def test_missing_oversize_and_bad_vibe_are_recoverable(self):
        original=dialog._bounded
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"route.json"
            for source,raw,limit in ((dialog.GUIDE,None,32),(dialog.GUIDE,b"x"*64,32),(dialog.VIBE,b"not-json",32)):
                if raw is not None:path.write_bytes(raw)
                else:path.unlink(missing_ok=True)
                with patch.object(dialog,"_choose_source",return_value=(source,True)),patch.object(dialog,"_pick",return_value=str(path)),patch.object(dialog,"_bounded",side_effect=lambda p:original(p,limit)),patch.object(dialog,"_show_import_failure") as fail,patch("ap_map_overlay.guide_reference_dialog.choose_guide_references",side_effect=AssertionError("no reference prompt")),patch.object(dialog,"save_snapshot",side_effect=AssertionError("no save")):
                    self.assertIsNone(dialog.import_shared_catalog(None,None,None));fail.assert_called_once()
    def test_source_specific_actual_error_dialog_plain_text(self):
        texts=[]
        def inspect(msg):
            self.assertEqual(msg.textFormat(),Qt.TextFormat.PlainText);texts.append((msg.text(),msg.detailedText()))
            return QDialog.DialogCode.Rejected
        from PyQt6.QtCore import Qt
        with patch.object(QMessageBox,"exec",inspect):
            for source in (dialog.GUIDE,dialog.VIBE,dialog.STARATLAS):
                dialog._show_import_failure(None,source,ValueError("<b>test</b>"))
        self.assertIn("guide-map-data.json",texts[0][0]);self.assertIn("atlas-static-catalog.json",texts[0][0])
        self.assertIn("Vibe 4.8.7",texts[1][0]);self.assertIn("index.json",texts[2][0])
        for text,detail in texts:
            self.assertIn("진행 기록은 바뀌지 않았습니다",text);self.assertEqual(detail,"<b>test</b>")
