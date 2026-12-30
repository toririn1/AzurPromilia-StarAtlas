"""Actual hub diagnostic methods against real CPU-only sample/auto state."""
import ast
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

import numpy as np
from ap_map_overlay.camera_auto_diag import AutomaticCameraDiagnostic
from ap_map_overlay.camera_diagnostic import CameraDiagnostic, suggested_camera_zip_path


SOURCE = Path(__file__).resolve().parents[1] / "ap_map_overlay" / "control_hub_window.py"


class ManualPrecedenceTests(unittest.TestCase):
    def setUp(self):
        self.clock = [100.]
        self.diag = CameraDiagnostic(clock=lambda: self.clock[0])
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="camera-precedence-")))
        self.auto = AutomaticCameraDiagnostic(self.diag, self.folder, clock=lambda: self.clock[0])
        self.host = SimpleNamespace(engine=SimpleNamespace(camera_diagnostic=self.diag,
                                            camera_auto_diagnostic=self.auto))
        self.frame = 0
        self.disk = np.zeros((246,246,3), np.uint8)
        self.box = SimpleNamespace(information=Mock(), warning=Mock())
        self.dialog=SimpleNamespace(getSaveFileName=Mock(return_value=("", "")),
                                   Option=SimpleNamespace(DontConfirmOverwrite=1))
        self.env = dict(os=os, QMessageBox=self.box, QFileDialog=self.dialog,
                        QStandardPaths=SimpleNamespace(writableLocation=lambda _:str(self.folder),
                                      StandardLocation=SimpleNamespace(DocumentsLocation=1)),
                        diagnostic_zip_path=Path, suggested_camera_zip_path=suggested_camera_zip_path)
        tree = ast.parse(SOURCE.read_text("utf8"))
        names = ("start_camera_diagnostic", "save_camera_diagnostic","_service_camera_auto_diagnostic")
        methods=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in names]
        exec(compile(ast.Module(body=methods,type_ignores=[]),str(SOURCE),"exec"),self.env)
        self.enterContext(patch.dict(os.environ,{"AP_DIAGNOSTIC_DRIVE":""}))
        self.enterContext(patch("ap_map_overlay.camera_diagnostic.diagnostic_zip_path",side_effect=Path))

    def start(self):
        self.env["start_camera_diagnostic"](self.host)

    def save(self):
        self.env["save_camera_diagnostic"](self.host)

    def trigger(self):
        for x in (0.,1.2,2.4,3.6,4.8):
            self.frame+=1; self.clock[0]+=.12
            self.auto.consider(context=("game",1),frame_id=self.frame,now=self.clock[0],
                              position=(x,0.),accepted=True,sector_deg=None)
        self.assertEqual(self.auto.state,"collecting")

    def sample(self):
        self.frame+=1; self.clock[0]+=.5
        self.assertTrue(self.diag.observe(disk=self.disk,frame_id=self.frame,capture_mono=self.clock[0],
                 actor_deg=30.,sector_deg=None,filtered_deg=None,center=(145.,123.),unit=1.,
                 viewport_size=(1920,1080),source_size=(282,262),confidence=.9,
                 reference_factory=lambda:(self.disk,"registered")))

    def test_waiting_empty_save_does_not_cancel_or_open_dialog(self):
        self.save()
        self.assertEqual(self.auto.state,"waiting")
        self.assertFalse(self.diag.armed)
        self.dialog.getSaveFileName.assert_not_called()
        self.box.information.assert_called_once()
        # Even an empty active manual/racing collection is not stopped.
        self.diag.start()
        self.save()
        self.assertTrue(self.diag.armed)
        self.assertEqual(self.auto.state,"waiting")

    def test_retained_start_rejected_without_cancelling_or_prompting(self):
        self.diag.start()
        self.sample()
        self.diag.stop()
        self.start()
        self.assertEqual(self.diag.sample_summary(),(False,1,1))
        self.assertEqual(self.auto.state,"waiting")
        self.box.information.assert_not_called()
        self.assertIn("먼저 시점 진단을 저장",self.box.warning.call_args.args[2])

    def test_cancelled_save_dialog_preserves_collecting_and_samples(self):
        self.trigger(); self.sample()
        self.save()
        self.assertEqual(self.auto.state,"collecting")
        self.assertEqual(self.diag.sample_summary(),(True,1,1))
        self.sample()
        self.assertEqual(self.diag.sample_summary(),(True,2,2))

    def test_invalid_path_or_existing_file_does_not_claim_auto(self):
        self.trigger(); self.sample()
        chosen=self.folder/"old.zip";chosen.write_bytes(b"old")
        self.dialog.getSaveFileName.return_value=(str(chosen),"")
        self.save()
        self.assertEqual(chosen.read_bytes(),b"old")
        self.assertEqual(self.auto.state,"collecting")
        self.assertTrue(self.diag.armed)
        self.assertIn("덮어쓰지",self.box.warning.call_args.args[2])
        self.env["diagnostic_zip_path"]=Mock(side_effect=ValueError("invalid local path"))
        self.save()
        self.assertEqual(self.auto.state,"collecting")
        self.assertTrue(self.diag.armed)

    def test_explicit_manual_start_cancels_only_after_start_remains_armed(self):
        self.start()
        self.assertEqual(self.auto.state,"cancelled")
        self.assertTrue(self.diag.armed)
        self.sample()
        self.assertEqual(self.diag.sample_summary(),(True,1,1))
        self.assertFalse(self.auto.service())

    def test_auto_trigger_during_start_modal_does_not_double_start(self):
        self.box.information.side_effect=lambda *a:self.trigger()
        self.start()
        self.assertEqual(self.auto.state,"collecting")
        self.assertTrue(self.diag.armed)
        self.assertIn("수집 중",self.box.warning.call_args.args[2])
        self.sample()
        self.assertEqual(self.diag.sample_summary(),(True,1,1))

    def test_explicit_manual_save_claims_and_exports_once(self):
        self.trigger(); self.sample()
        chosen=self.folder/"manual.zip"
        self.dialog.getSaveFileName.return_value=(str(chosen),"")
        self.save()
        self.assertEqual(self.auto.state,"cancelled")
        self.assertEqual(self.diag.sample_summary(),(False,0,0))
        self.assertFalse(self.auto.service())
        with zipfile.ZipFile(chosen) as z:
            self.assertIn("reference-01.png",z.namelist())
        self.assertIn(str(chosen),self.box.information.call_args.args[2])
        self.assertEqual(len(list(self.folder.glob("*.zip"))),1)

    def test_auto_saves_during_modal_no_duplicate_manual_export(self):
        self.trigger(); self.sample()
        auto_path=self.folder/"auto.zip"; manual_path=self.folder/"manual.zip"
        def chooser(*a,**k):
            self.diag.stop()
            with patch("ap_map_overlay.camera_auto_diag.suggested_camera_zip_path",return_value=str(auto_path)):
                self.assertTrue(self.auto.service())
            return str(manual_path),""
        self.dialog.getSaveFileName.side_effect=chooser
        self.save()
        self.assertTrue(auto_path.exists())
        self.assertFalse(manual_path.exists())
        self.assertEqual(self.auto.state,"saved")
        self.assertEqual(self.diag.sample_summary(),(False,0,0))
        self.assertIn(str(auto_path),self.box.information.call_args.args[2])

    def test_raced_collision_after_claim_keeps_samples_and_file(self):
        self.trigger(); self.sample()
        chosen=self.folder/"raced.zip"
        self.dialog.getSaveFileName.return_value=(str(chosen),"")
        actual=self.diag.export
        def raced(path):
            chosen.write_bytes(b"existing")
            return actual(path)
        with patch.object(self.diag,"export",side_effect=raced):
            self.save()
        self.assertEqual(chosen.read_bytes(),b"existing")
        self.assertEqual(self.auto.state,"cancelled")
        self.assertEqual(self.diag.sample_summary(),(False,1,1))
        self.assertFalse(self.auto.service())

    def test_default_off_manual_cancel_does_not_stop_and_save_works(self):
        self.host.engine.camera_auto_diagnostic=None
        self.start(); self.sample()
        self.save()
        self.assertEqual(self.diag.sample_summary(),(True,1,1))
        chosen=self.folder/"normal.zip"
        self.dialog.getSaveFileName.return_value=(str(chosen),"")
        self.save()
        self.assertTrue(chosen.exists())
        self.assertEqual(self.diag.sample_summary(),(False,0,0))

    def test_status_default_off_and_opt_in(self):
        self.host.camera_auto_status=SimpleNamespace(text=Mock(return_value=""),setText=Mock(),
                                                  isHidden=Mock(return_value=True),show=Mock())
        self.host.camera_auto_cancel=SimpleNamespace(setVisible=Mock())
        self.host.engine.camera_auto_diagnostic=None
        method=self.env["_service_camera_auto_diagnostic"]
        method(self.host)
        self.host.camera_auto_status.setText.assert_not_called()
        self.host.camera_auto_cancel.setVisible.assert_not_called()
        self.host.engine.camera_auto_diagnostic=self.auto
        method(self.host)
        self.assertIn("대기 중",self.host.camera_auto_status.setText.call_args.args[0])
        self.host.camera_auto_cancel.setVisible.assert_called_once_with(True)


if __name__=="__main__":
    unittest.main()
