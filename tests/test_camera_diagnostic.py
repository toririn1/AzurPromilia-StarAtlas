"""CPU-only tests with synthetic normalized minimap pixels and clock."""
import json
from pathlib import Path, PureWindowsPath
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import cv2
import numpy as np

from ap_map_overlay.camera_diagnostic import CameraDiagnostic, MAX_SAMPLES, diagnostic_zip_path
from ap_map_overlay.star_compass import ViewHeading


class CameraDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.clock = 100.
        self.diag = CameraDiagnostic(clock=lambda:self.clock)
        self.disk = np.full((246,246,3), 123, np.uint8)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="camera-diagnostic-")))

    def sample(self, frame=1, stamp=None, disk=True):
        return self.diag.observe(disk=self.disk if disk else None, frame_id=frame,
            capture_mono=self.clock if stamp is None else stamp, actor_deg=50., sector_deg=None,
            filtered_deg=50., center=(145.5,123.5),unit=1., viewport_size=(1920,1080),
            source_size=(282,262), confidence=.5)

    def test_default_off_opt_in_spacing_and_cap(self):
        self.assertFalse(self.sample())
        self.diag.start()
        self.assertTrue(self.sample())
        self.assertFalse(self.sample(2))
        self.clock+=.5
        self.assertFalse(self.sample(1))
        for i in range(2,MAX_SAMPLES+1):
            self.clock+=.5
            self.assertTrue(self.sample(i))
        self.assertFalse(self.diag.armed)
        self.assertFalse(self.sample(20))
        self.assertEqual(self.diag.stop(),MAX_SAMPLES)
        with self.assertRaises(RuntimeError):
            self.diag.start()

    def test_missing_and_timeout(self):
        self.diag.start()
        self.assertFalse(self.sample(stamp=99.))
        self.assertTrue(self.sample(disk=False))
        self.clock=121.
        self.assertFalse(self.sample(2))
        self.assertFalse(self.diag.armed)
        out=self.root/"missing.zip"
        self.assertEqual(self.diag.export(out),1)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.namelist(),["camera.json"])
            row=json.loads(z.read("camera.json"))["samples"][0]
            self.assertFalse(row["disk_present"])
            self.assertIsNone(row["sector_deg"])

    def test_lossless_inside_disk_and_no_external_pixels(self):
        self.diag.start()
        self.assertTrue(self.sample())
        self.assertEqual(self.diag.stop(),1)
        out=self.root/"native.zip"
        self.assertEqual(self.diag.export(out),1)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(set(z.namelist()),{"camera.json","minimap-01.png"})
            row=json.loads(z.read("camera.json"))["samples"][0]
            self.assertEqual(row["actor_deg"],50.)
            self.assertNotIn("player_wx",row)
            image=cv2.imdecode(np.frombuffer(z.read("minimap-01.png"),np.uint8),cv2.IMREAD_COLOR)
            np.testing.assert_array_equal(image[123,123],[123,123,123])
            np.testing.assert_array_equal(image[0,0],[0,0,0])
            np.testing.assert_array_equal(self.disk[0,0],[123,123,123])
        self.diag.start()
        self.assertTrue(self.sample(2))
        with self.assertRaises(FileExistsError):
            self.diag.export(out)
        self.assertEqual(self.diag.stop(),1)

    def test_wrong_drive_refused_without_state_loss(self):
        self.diag.start()
        self.assertTrue(self.sample())
        with patch.dict("os.environ",{"AP_DIAGNOSTIC_DRIVE":"F:"}):
            for path in ("C:/camera-diagnostic-test.zip","relative.zip",self.root/"not-a-zip.png"):
                with self.assertRaises(ValueError):
                    self.diag.export(path)
        self.assertEqual(self.diag.stop(),1)

    def test_portable_local_paths_and_owner_restriction(self):
        opts=dict(resolver=PureWindowsPath,drive_check=lambda drive:True,allowed_drive="")
        for drive in ("C:","D:","F:"):
            value=drive+"/Camera data/test.zip"
            self.assertEqual(diagnostic_zip_path(value,**opts),PureWindowsPath(value))
        for bad in ("relative.zip","//server/share/test.zip","//?/C:/test.zip","//./C:/test.zip",
                    "C:/test.png","C:/CON.zip","C:/x:stream.zip"):
            with self.subTest(bad=bad),self.assertRaises(ValueError):diagnostic_zip_path(bad,**opts)
        with self.assertRaises(ValueError):
            diagnostic_zip_path("C:/test.zip",allowed_drive="F:",resolver=PureWindowsPath,drive_check=lambda d:True)
        with self.assertRaises(ValueError):
            diagnostic_zip_path("F:/test.zip",allowed_drive="F:",resolver=lambda p:PureWindowsPath("C:/target/test.zip"),drive_check=lambda d:True)
        with self.assertRaises(ValueError):
            diagnostic_zip_path("D:/test.zip",allowed_drive="",resolver=PureWindowsPath,drive_check=lambda d:False)
        with self.assertRaises(ValueError):
            diagnostic_zip_path("D:/test.zip",allowed_drive="",resolver=lambda p:PureWindowsPath("//server/share/test.zip"),drive_check=lambda d:True)

    def test_sector_metadata_retained_without_actor_fallback(self):
        view=ViewHeading()
        with patch("ap_map_overlay.star_compass.sector_heading",return_value=10.):
            self.assertEqual(view.update(self.disk,90,1.),10.)
        self.assertEqual(view.last_sector_measurement,10.)
        self.assertEqual(view.update(None,90,1.1),10.)
        self.assertIsNone(view.last_sector_measurement)
        self.assertIsNone(view.update(None,90,1.3))
        self.assertEqual(view.last_sector_measurement,None)


if __name__=="__main__":
    unittest.main()
