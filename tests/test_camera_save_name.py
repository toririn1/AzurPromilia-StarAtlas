"""Diagnostic export name and collision safety; no GUI/capture."""
import ast
import os
from types import SimpleNamespace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock
import zipfile
import numpy as np

from ap_map_overlay.camera_diagnostic import CameraDiagnostic, suggested_camera_zip_path


class CameraSaveNameTests(TestCase):
    def test_timestamp_and_collision_suffix(self):
        with TemporaryDirectory() as folder:
            stamp = datetime(2026,12,29,2,21,12)
            first = Path(suggested_camera_zip_path(folder,now=stamp))
            self.assertEqual(first.name,"StarAtlas-camera-20261229-022112.zip")
            self.assertFalse(first.exists())
            first.write_bytes(b"old")
            second = Path(suggested_camera_zip_path(folder,now=stamp))
            self.assertEqual(second.name,"StarAtlas-camera-20261229-022112-2.zip")
            second.write_bytes(b"old2")
            self.assertEqual(Path(suggested_camera_zip_path(folder,now=stamp)).name,
                             "StarAtlas-camera-20261229-022112-3.zip")
            self.assertEqual(first.read_bytes(),b"old")

    def test_exclusive_create_collision_preserves_samples_for_retry(self):
        diag=CameraDiagnostic(clock=lambda:1.)
        diag.start()
        self.assertTrue(diag.observe(disk=np.zeros((246,246,3),np.uint8),frame_id=1,
            capture_mono=1.,actor_deg=0.,sector_deg=None,filtered_deg=None,
            center=(100.,100.),unit=1.,viewport_size=(1920,1080),
            source_size=(246,246),confidence=.9))
        with TemporaryDirectory() as folder:
            old=Path(folder)/"old.zip";old.write_bytes(b"original")
            new=Path(folder)/"new.zip"
            with patch("ap_map_overlay.camera_diagnostic.diagnostic_zip_path",side_effect=Path):
                with self.assertRaises(FileExistsError):
                    diag.export(old)
                self.assertEqual(diag.stop(),1)
                self.assertEqual(old.read_bytes(),b"original")
                self.assertEqual(diag.export(new),1)
                self.assertEqual(diag.stop(),0)
            with zipfile.ZipFile(new) as z:
                self.assertIn("camera.json",z.namelist())
                self.assertIn("minimap-01.png",z.namelist())

    def test_dialog_uses_fresh_name_and_reports_retry_or_path(self):
        # Exercise actual method body without constructing the GUI/game engine.
        tree=ast.parse((Path(__file__).parents[1]/"ap_map_overlay/control_hub_window.py").read_text(encoding="utf8"))
        method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="save_camera_diagnostic")
        with TemporaryDirectory() as folder:
            chosen=str(Path(folder)/"chosen.zip")
            dialog=SimpleNamespace(getSaveFileName=Mock(return_value=(chosen,"ZIP (*.zip)")),
                                   Option=SimpleNamespace(DontConfirmOverwrite=1))
            box=SimpleNamespace(information=Mock(),warning=Mock())
            diag=SimpleNamespace(sample_summary=Mock(return_value=(True,1,0)),
                                 stop=Mock(return_value=1),export=Mock(side_effect=FileExistsError()))
            host=SimpleNamespace(engine=SimpleNamespace(camera_diagnostic=diag))
            ns={"os":os,"QFileDialog":dialog,"QMessageBox":box,
                "QStandardPaths":SimpleNamespace(writableLocation=lambda _:folder,
                    StandardLocation=SimpleNamespace(DocumentsLocation=1)),
                "suggested_camera_zip_path":suggested_camera_zip_path, "diagnostic_zip_path":Path}
            exec(compile(ast.Module(body=[method],type_ignores=[]),"<method>","exec"),ns)
            with patch.dict(os.environ,{"AP_DIAGNOSTIC_DRIVE":""}):
                ns["save_camera_diagnostic"](host)
                self.assertTrue(Path(dialog.getSaveFileName.call_args.args[2]).name.startswith("StarAtlas-camera-"))
                self.assertEqual(dialog.getSaveFileName.call_args.kwargs["options"],1)
                self.assertIn("새 파일 이름",box.warning.call_args.args[2])
                self.assertFalse(box.information.called)
                diag.export.side_effect=None;diag.export.return_value=1
                ns["save_camera_diagnostic"](host)
                self.assertIn(chosen,box.information.call_args.args[2])
