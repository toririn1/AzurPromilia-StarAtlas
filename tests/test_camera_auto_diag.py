"""Synthetic owner-opted-in auto diagnostic, no game/OBS or actual screen capture."""
import json
from pathlib import Path, PureWindowsPath
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

import numpy as np

from ap_map_overlay.camera_auto_diag import AutomaticCameraDiagnostic, automatic_camera_from_environment, MAX_AUTO_ZIP_BYTES
from ap_map_overlay.camera_diagnostic import CameraDiagnostic, MAX_SAMPLES


class AutomaticTests(unittest.TestCase):
    def setUp(self):
        self.clock=[100.]
        self.diag=CameraDiagnostic(clock=lambda:self.clock[0])
        self.tmp=self.enterContext(tempfile.TemporaryDirectory(prefix="camera-auto-qa-"))
        self.auto=AutomaticCameraDiagnostic(self.diag,Path(self.tmp),clock=lambda:self.clock[0])
        self.frame=0

    def fix(self,x,*,missing=True,accepted=True,context=("game",1),dt=.12):
        self.clock[0]+=dt
        self.frame+=1
        return self.auto.consider(context=context,frame_id=self.frame,now=self.clock[0],
            position=(x,0),accepted=accepted,sector_deg=None if missing else 45.)

    def trigger(self):
        results=[self.fix(x) for x in (0.,1.2,2.4,3.6,4.8)]
        self.assertEqual(results,[False,False,False,False,True])
        self.assertEqual(self.auto.state,"collecting")
        self.assertTrue(self.diag.armed)

    def sample(self,disk,ref=True):
        self.clock[0]+=.5
        self.frame+=1
        return self.diag.observe(disk=disk,frame_id=self.frame,capture_mono=self.clock[0],
            actor_deg=30.,sector_deg=None,filtered_deg=None,center=(145.,123.),unit=1.,
            viewport_size=(1920,1080),source_size=(282,262),confidence=.9,
            reference_factory=lambda:(disk.copy(),"registered") if ref else (None,"no_current_fix"))

    def test_environment_opt_in_and_restrict_local_f(self):
        with patch("ap_map_overlay.camera_auto_diag.diagnostic_zip_path") as check:
            self.assertIsNone(automatic_camera_from_environment(self.diag,{}))
            self.assertIsNone(automatic_camera_from_environment(self.diag,{"AP_CAMERA_AUTODIAG":"yes"}))
            bad=automatic_camera_from_environment(self.diag,{"AP_CAMERA_AUTODIAG":"1","AP_DIAGNOSTIC_DRIVE":"C:"})
            self.assertEqual(bad.state,"invalid_config")
            bad=automatic_camera_from_environment(self.diag,{"AP_CAMERA_AUTODIAG":"1","AP_DIAGNOSTIC_DRIVE":"F:","AP_CAMERA_AUTODIAG_DIR":"//server/share/"})
            self.assertEqual(bad.state,"invalid_config")
            check.assert_not_called()
            check.return_value=PureWindowsPath("F:/Temp/camera-probe.zip")
            with patch("ap_map_overlay.camera_auto_diag.Path.is_dir",return_value=True):
                good=automatic_camera_from_environment(self.diag,{"AP_CAMERA_AUTODIAG":"1","AP_DIAGNOSTIC_DRIVE":"F:"})
                self.assertEqual(good.state,"waiting")
                self.assertEqual(good.folder,Path("F:/Temp"))

    def test_idle_no_confidence_and_cam_visible_never_arm(self):
        for _ in range(40):
            self.assertFalse(self.fix(0.))
        for i in range(20):
            self.assertFalse(self.fix(i*2.,accepted=False))
        for i in range(20):
            self.assertFalse(self.fix(i*1.2,missing=False))
        self.assertEqual(self.auto.state,"waiting")
        self.assertFalse(self.diag.armed)
        self.assertFalse(self.auto.service())

    def test_teleport_duplicate_wrong_context_no_false_trigger(self):
        self.fix(0.); self.fix(1.)
        self.assertFalse(self.fix(600.))  # teleport, not movement
        for _ in range(10):self.assertFalse(self.fix(600.))
        self.fix(601.,context=("another",1))
        self.fix(602.,context=("another",1))
        self.assertFalse(self.fix(604.,context=("third",2)))
        self.assertFalse(self.auto.consider(context=("third",2),frame_id=self.frame,
            now=self.clock[0]+.2,position=(610.,0),accepted=True,sector_deg=None))
        self.assertFalse(self.diag.armed)

    def test_zigzag_position_jitter_rejected(self):
        for x in (0.,3.,0.,3.,0.,3.,6.):
            self.assertFalse(self.fix(x))
        self.assertFalse(self.diag.armed)

    def test_actual_movement_missing_captures_and_saves_once(self):
        self.trigger()
        # High-entropy synthetic pixels exercise worst-case PNG encode, no capture.
        rng=np.random.default_rng(7)
        for _ in range(MAX_SAMPLES):
            disk=rng.integers(0,256,(246,246,3),dtype=np.uint8)
            self.assertTrue(self.sample(disk))
        self.assertEqual(self.diag.sample_summary(),(False,10,10))
        path=Path(self.tmp)/"auto.zip"
        with patch("ap_map_overlay.camera_auto_diag.suggested_camera_zip_path",return_value=str(path)) as suggest, \
             patch("ap_map_overlay.camera_diagnostic.diagnostic_zip_path",return_value=path):
            t0=time.perf_counter(); c0=time.process_time()
            self.assertTrue(self.auto.service())
            print(f"Synthetic one-shot 20 PNG export wall_ms={(time.perf_counter()-t0)*1000:.2f} cpu_ms={(time.process_time()-c0)*1000:.2f}")
            for _ in range(20):self.assertFalse(self.auto.service())
            suggest.assert_called_once()
        self.assertEqual(self.auto.state,"saved")
        self.assertEqual(self.auto.path,str(path))
        self.assertEqual(self.diag.sample_summary(),(False,0,0))
        self.assertFalse(self.fix(100.))
        with zipfile.ZipFile(path) as z:
            self.assertEqual(len(z.namelist()),21)
            meta=json.loads(z.read("camera.json"))
            self.assertEqual(meta["schema"],"staratlas-camera-evidence-v2")
            self.assertEqual(len(meta["samples"]),10)
            self.assertTrue(all(row["reference_present"] for row in meta["samples"]))
            self.assertFalse(any("player_wx" in row for row in meta["samples"]))
        self.assertLessEqual(path.stat().st_size,MAX_AUTO_ZIP_BYTES)
        print("Synthetic ZIP bytes",path.stat().st_size)

    def test_timeout_without_pairs_no_write_and_cancel_retains(self):
        self.trigger()
        disk=np.zeros((246,246,3),np.uint8)
        self.assertTrue(self.sample(disk,ref=False))
        self.clock[0]+=21.
        with patch("ap_map_overlay.camera_auto_diag.suggested_camera_zip_path") as suggest:
            self.assertFalse(self.auto.service())
            suggest.assert_not_called()
        self.assertEqual(self.auto.state,"no_pairs")
        self.assertEqual(self.diag.sample_summary(),(False,1,0))
        # Explicit cancellation of a separate opted-in process preserves samples.
        self.diag=CameraDiagnostic(clock=lambda:self.clock[0])
        self.auto=AutomaticCameraDiagnostic(self.diag,Path(self.tmp),clock=lambda:self.clock[0])
        self.trigger();self.assertTrue(self.sample(disk))
        self.auto.cancel()
        self.assertEqual(self.auto.state,"cancelled")
        self.assertFalse(self.auto.service())
        self.assertEqual(self.diag.sample_summary(),(False,1,1))

    def test_collision_preserves_existing_file_no_retry(self):
        self.trigger()
        disk=np.zeros((246,246,3),np.uint8)
        self.assertTrue(self.sample(disk))
        self.clock[0]+=21.
        path=Path(self.tmp)/"existing.zip";path.write_bytes(b"keep")
        with patch("ap_map_overlay.camera_auto_diag.suggested_camera_zip_path",return_value=str(path)) as suggest, \
             patch("ap_map_overlay.camera_diagnostic.diagnostic_zip_path",return_value=path):
            self.assertFalse(self.auto.service())
            self.assertFalse(self.auto.service())
            suggest.assert_called_once()
        self.assertEqual(path.read_bytes(),b"keep")
        self.assertEqual(self.auto.state,"save_failed")
        self.assertEqual(self.diag.sample_summary(),(False,1,1))

    def test_explicit_cap_failure_discards_new_zip_retains_samples(self):
        self.trigger()
        self.assertTrue(self.sample(np.zeros((246,246,3),np.uint8)))
        self.diag.stop()
        path=Path(self.tmp)/"cap.zip"
        with patch("ap_map_overlay.camera_diagnostic.diagnostic_zip_path",return_value=path):
            with self.assertRaises(OSError):
                self.diag.export(path,png_compression=0,max_zip_bytes=80000)
        self.assertFalse(path.exists())
        self.assertEqual(self.diag.sample_summary(),(False,1,1))

    def test_context_change_stops_before_other_context_sample(self):
        self.trigger()
        self.assertTrue(self.sample(np.zeros((246,246,3),np.uint8)))
        self.assertFalse(self.fix(5.,context=("another",2)))
        self.assertFalse(self.diag.armed)
        self.assertEqual(self.diag.sample_summary(),(False,1,1))


if __name__=="__main__":unittest.main()
