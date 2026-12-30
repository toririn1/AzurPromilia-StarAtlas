"""Synthetic one-shot direction trace checks; no camera, map or account access."""
import json
from pathlib import Path
from types import SimpleNamespace as Obj
import tempfile
import unittest
from ap_map_overlay.camera_scalar_trace import (
    CameraScalarTrace, DURATION, MAX_BYTES, MAX_ROWS, scalar_trace_from_environment,
)

class ScalarTraceTest(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="trace-test-")))
        self.now=0.
        self.trace=CameraScalarTrace(self.root,clock=lambda:self.now)

    def record(self, frame, t, mode="overworld"):
        self.now=t
        self.trace.record(now=t,frame=frame,mode=mode,confidence=.999,accepted_fix=True,
                          actor=359.999,raw=359.999,filtered=359.999,held=359.999,age=float("inf"),visible=True,disk=True,
                          experimental=359.999, stable_filtered=359.999, stable_held=359.999, stable_accepted=True,compass_reset="none",stable_reason="accepted",candidate_age=.187)

    def test_one_shot_rate_and_safe_fields(self):
        self.assertTrue(self.trace.needs_frame)
        self.record(1,0.)
        self.record(1,.12)
        self.record(2,.05)
        self.record(3,.11,"big_map")
        self.assertEqual(len(self.trace.rows),2)
        self.assertFalse(self.trace.service())
        self.now=DURATION
        self.assertTrue(self.trace.service())
        self.assertFalse(self.trace.needs_frame)
        self.record(4,DURATION+.2)
        self.assertFalse(self.trace.service())
        files=list(self.root.glob("StarAtlas-camera-trace-*.json"))
        self.assertEqual(len(files),1)
        self.assertLessEqual(files[0].stat().st_size,MAX_BYTES)
        data=json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(data["schema"],"staratlas-camera-scalar-trace-v3")
        rows=data["samples"]
        self.assertEqual(rows[1]["mode"],"big_map")
        self.assertIsNone(rows[0]["age"])
        self.assertEqual(set(rows[0]),{"t","frame","mode","confidence","fix","actor","raw","filtered","held","age","visible","disk","experimental","stable_filtered","stable_held","stable_accepted","compass_reset","stable_reason","candidate_age","gps_mode","original_angle"})

    def test_exact_frame_target_change_and_manual_warp(self):
        self.record(1,0.)
        desired=Obj(gps_target_key=("private-route", "private-uid", 123456, 789012),gps=Obj(angle_deg=-179.999,waypoint_index=999999),gps_map_bearing=359.999,camera_heading_pending=True)
        shown=Obj(gps=Obj(angle_deg=179.999))
        self.trace.annotate_hud(2,desired,shown)
        self.assertNotIn("target_changed",self.trace.rows[-1])
        self.trace.annotate_hud(1,desired,shown,slew_recovering=True)
        self.assertTrue(self.trace.rows[-1]["target_changed"])
        self.trace.annotate_hud(1,desired,shown,slew_recovering=True)
        self.assertTrue(self.trace.rows[-1]["target_changed"])
        self.assertEqual(self.trace.rows[-1]["smoother_relative"],179.999)
        self.assertTrue(self.trace.rows[-1]["slew_recovering"])
        self.trace.annotate_minimap(2,"hold","holding",True)
        self.assertNotIn("minimap_status",self.trace.rows[-1])
        self.trace.annotate_minimap(1,"hold","holding",True)
        self.assertTrue(self.trace.rows[-1]["minimap_hold_ready"])
        self.trace.annotate_minimap(1,"private","private",False)
        self.assertIsNone(self.trace.rows[-1]["minimap_reason"])
        self.assertNotIn("private",json.dumps(self.trace.rows[-1]))
        self.record(2,.11)
        self.trace.annotate_hud(2,desired,shown,manual_warp=True)
        self.assertFalse(self.trace.rows[-1]["target_changed"])
        self.assertIsNone(self.trace.rows[-1]["smoother_relative"])
        self.record(3,.22)
        self.trace.annotate_hud(3,Obj(gps_target_key=None,gps=None,gps_map_bearing=None),shown)
        self.assertTrue(self.trace.rows[-1]["target_changed"])
        self.assertIsNone(self.trace.rows[-1]["map_bearing"])
        self.assertIsNone(self.trace.rows[-1]["desired_relative"])

    def test_bounded_fully_annotated_rows_and_opt_in(self):
        for i in range(MAX_ROWS+100):
            self.record(1000000000+i,i*.105)
            desired=Obj(gps_target_key=("private",i),gps=Obj(angle_deg=-179.999,waypoint_index=999999),gps_map_bearing=359.999,camera_heading_pending=True)
            self.trace.annotate_hud(1000000000+i,desired,Obj(gps=Obj(angle_deg=179.999)),slew_recovering=True)
            self.trace.annotate_minimap(1000000000+i,"hold","holding",True)
        self.assertEqual(len(self.trace.rows),MAX_ROWS)
        self.assertFalse(self.trace.needs_frame)
        self.assertTrue(self.trace.service())
        files=list(self.root.glob("*.json"))
        self.assertEqual(len(files),1)
        self.assertLessEqual(files[0].stat().st_size,MAX_BYTES)
        self.assertNotIn("private",files[0].read_text(encoding="utf8"))
        data=json.loads(files[0].read_text(encoding="utf8"))
        self.assertEqual(data["stop_reason"],"row_cap")
        self.assertEqual(len(data["samples"])+data["rows_dropped"],MAX_ROWS)
        self.assertIsNone(scalar_trace_from_environment({}))
        self.assertIsNone(scalar_trace_from_environment({"AP_CAMERA_TRACE":"1","AP_DIAGNOSTIC_DRIVE":"C:"}))

    def test_guard_reason_is_scalar_whitelist_only(self):
        def record(frame, t, reason):
            self.trace.record(now=t,frame=frame,mode="overworld",confidence=.9,accepted_fix=True,
                              actor=0.,raw=180.,filtered=0.,held=0.,age=.2,visible=False,disk=True,
                              gps_mode="original",original_angle=0.,original_guard=reason)
        record(1,0.,"raw_pending")
        self.assertEqual(self.trace.rows[-1]["original_guard"],"raw_pending")
        record(2,.11,"private arbitrary context")
        self.assertNotIn("original_guard",self.trace.rows[-1])
    def test_capture_timing_exact_frame_only(self):
        self.record(1,0.)
        self.trace.annotate_capture(2,1000.,20.,1020.,6.)
        self.assertNotIn("acquisition_ms",self.trace.rows[-1])
        self.trace.annotate_capture(1,1000.,20.,1020.,6.)
        self.assertEqual(self.trace.rows[-1]["acquisition_ms"],1000.)
        self.assertEqual(self.trace.rows[-1]["readback_ms"],20.)
        self.assertEqual(self.trace.rows[-1]["track_ms"],6.)
if __name__=="__main__":unittest.main()
