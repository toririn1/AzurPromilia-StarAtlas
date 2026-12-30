"""Actual VisionEngine position acceptance path with bounded mocked candidates.
No game, camera, capture, GPU, state writes or atlas loads.
"""
from contextlib import ExitStack, nullcontext
import os
from threading import RLock
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch, Mock
import numpy as np
from ap_map_overlay import vision_engine as ve
from ap_map_overlay.position_candidate_gate import PositionCandidateGate

CTX=(1,(0,0,2560,1440),"dxgi",1)
class PositionGateIntegration(unittest.TestCase):
    def engine(self, enabled=True):
        with ExitStack() as st:
            st.enter_context(patch.dict(os.environ,{"AP_POSITION_CONFIRM_GATE": "1" if enabled else "0"}))
            for name in ("DesktopGameWindowCapture","AsyncTimewarpEngine","CameraDiagnostic","automatic_camera_from_environment","scalar_trace_from_environment","camera_anomaly_from_environment","residual_gate_from_environment"):
                st.enter_context(patch.object(ve,name))
            st.enter_context(patch.object(ve.cv2,"SIFT_create"))
            st.enter_context(patch.object(ve.VisionEngine,"_init_atlases"))
            projection=NS(scale=1.,pixel_to_world=lambda x,z:(x,z),world_to_pixel=lambda x,z:(x,z))
            db=NS(profile_revision=1,areas={a:NS(name=str(a),projection=projection) for a in (100000,101000,200000)})
            engine=ve.VisionEngine(db)
        engine._atlas_gray={100000:object()}
        engine._extract_minimap_137=Mock(return_value=object())
        engine._prepare_clean_minimap_query=Mock(return_value=np.zeros((137,137),np.float32))
        engine._local_minimap_step=Mock()
        engine._mm_area_id=100000
        return engine

    def track(self, eng, stamp, ctx=CTX):
        return eng._track_overworld_minimap(object(),mono_now=stamp,fix_context=ctx)
    def local(self, eng, x, tier=28, score=.8):
        eng._local_minimap_step.side_effect=lambda aid,q,radius=28,**kw: (score,1.,x,0.) if radius==tier else None
    def prime(self, eng):
        self.local(eng,0.)
        self.assertIsNone(self.track(eng,10.))
        self.local(eng,1.)
        self.assertEqual(self.track(eng,10.1),(100000,1.,0.,.8))
    def cold(self, eng, aid, x, score=.61):
        # Actual global search iteration and decision suffix, deterministic
        # placeholder CV scores and fine candidate (not an image accuracy test).
        eng._atlas_terrain_cold={aid:(np.zeros((90,90),np.float32),.5)}
        eng._atlas_ratio[aid]=.5
        eng._local_minimap_step.side_effect=lambda a,q,radius=28,**kw: (score,1.,x,300.) if radius==24 and a==aid else None

    def test_flag_off_preserves_old_accept(self):
        eng=self.engine(False)
        self.assertIsNone(eng._position_gate)
        self.local(eng,42.,58,.58)
        self.assertEqual(self.track(eng,10.),(100000,42.,0.,.58))
    def test_near_and_tier2_false_jump(self):
        eng=self.engine();self.prime(eng)
        self.local(eng,5.)
        self.assertIsNotNone(self.track(eng,10.2))
        self.local(eng,52.,58,.58)
        self.assertIsNone(self.track(eng,10.3))
        self.assertEqual(eng._mm_wx,5.)
        self.assertEqual(eng._mm_last_fix_mono,10.2)
        self.local(eng,6.)
        self.assertIsNotNone(self.track(eng,10.4))
        self.assertIsNone(eng._position_gate.pending)
    def test_tier2_two_correlated_fixes(self):
        eng=self.engine();self.prime(eng)
        self.local(eng,52.,58)
        self.assertIsNone(self.track(eng,10.2))
        self.assertIsNone(self.track(eng,10.2))
        self.local(eng,54.,58)
        self.assertEqual(self.track(eng,10.3),(100000,54.,0.,.8))

    def test_tier3_throttled_gap(self):
        eng=self.engine();self.prime(eng)
        self.local(eng,62.,76)
        self.assertIsNone(self.track(eng,10.2))
        self.assertEqual(eng._position_gate.pending_kind,"wide")
        self.assertIsNone(self.track(eng,10.25))
        self.assertEqual(eng._position_gate.pending_kind,"wide")
        self.local(eng,64.,76)
        self.assertEqual(self.track(eng,10.36),(100000,64.,0.,.8))
    def test_cold_remote_teleport_and_throttled_gap(self):
        eng=self.engine();self.prime(eng)
        self.cold(eng,101000,500.)
        with patch.object(ve.cv2,"matchTemplate",side_effect=lambda *a,**k:np.ones((8,8),np.float32)):
            self.assertIsNone(self.track(eng,11.2))
            self.assertEqual(eng._mm_area_id,100000)
            self.assertEqual(eng._mm_wx,1.)
            self.assertEqual(eng._position_gate.pending_kind,"cold")
            self.assertIsNone(self.track(eng,11.3))
            self.assertIsNone(self.track(eng,11.3)) # duplicate acquisition
            self.cold(eng,101000,502.)
            self.assertEqual(self.track(eng,11.5),(101000,502.,300.,.61))
        self.assertEqual(eng._mm_area_id,101000)
    def test_cold_remote_miss_and_expiry(self):
        eng=self.engine();self.prime(eng)
        with patch.object(ve.cv2,"matchTemplate",side_effect=lambda *a,**k:np.ones((8,8),np.float32)):
            self.cold(eng,101000,500.)
            self.assertIsNone(self.track(eng,11.2))
            eng._atlas_terrain_cold={}
            self.assertIsNone(self.track(eng,11.5))
            self.assertIsNone(eng._position_gate.pending)
            self.cold(eng,101000,500.)
            self.assertIsNone(self.track(eng,11.8))
            self.assertIsNone(self.track(eng,13.5))
            self.assertIsNotNone(self.track(eng,13.8))
    def test_cut_and_context_changes(self):
        eng=self.engine();self.prime(eng)
        self.local(eng,50.,58)
        self.assertIsNone(self.track(eng,10.2))
        eng._position_gate_cut() # both actual CPU/GPU map/idle branches call this
        self.assertIsNone(self.track(eng,10.3))
        self.assertIsNone(self.track(eng,10.4,ctx=(*CTX[:-1],2))) # profile change
        self.assertIsNotNone(self.track(eng,10.5,ctx=(*CTX[:-1],2)))
    def test_capture_idle_reset(self):
        eng=self.engine();self.prime(eng)
        self.local(eng,50.,58)
        self.assertIsNone(self.track(eng,10.2))
        eng._snapshot=ve.VisionSnapshot(window_found=True,mode="overworld")
        eng._report_frame=Mock();eng._emit_frame_updated=Mock()
        eng.set_capture_idle()
        self.assertIsNone(eng._position_gate.pending)
        self.assertTrue(eng._position_gate.force_pair)
        self.assertIsNone(eng._mm_area_id)
        self.assertEqual(eng._mm_last_fix_mono,0.)
    def test_bigmap_hint_does_not_mutate_rejected_pose(self):
        eng=self.engine();self.prime(eng)
        eng._position_gate_cut()
        eng._mm_area_id=None
        eng._last_bigmap_hint=(100000,500.,0.,10.1)
        self.local(eng,501.,64,.8)
        self.assertIsNone(self.track(eng,10.2))
        self.assertEqual(eng._mm_wx,1.)
        self.assertEqual(eng._mm_scale,1.)
        self.assertEqual(self.track(eng,10.3),(100000,501.,0.,.8))
    def test_real_bad_query_clears_pending(self):
        eng=self.engine();self.prime(eng)
        self.local(eng,52.,58)
        self.assertIsNone(self.track(eng,10.2))
        eng._prepare_clean_minimap_query.return_value=None
        self.assertIsNone(self.track(eng,10.3))
        self.assertIsNone(eng._position_gate.pending)
    def test_mocked_cpu_gpu_scene_cut_calls(self):
        # Exercise real frame entry, stop before any existing bigmap CV work.
        # This sentinel proves the exact cut is reached on arrow loss, not
        # merely a test that calls the helper in isolation.
        for gpu in (False,True):
            eng=self.engine();self.prime(eng)
            self.local(eng,50.,58)
            self.assertIsNone(self.track(eng,10.2))
            with patch.object(ve,"locate_minimap_player_arrow",return_value=None), patch.object(eng,"_position_gate_cut",wraps=eng._position_gate_cut) as cut:
                # Use an exception immediately after cut so no image/capture
                # path below is reached; actual cut called via side effect.
                def stop_after(stamp=None):
                    ve.VisionEngine._position_gate_cut(eng,stamp)
                    raise RuntimeError("stop after scene cut")
                cut.side_effect=stop_after
                with self.assertRaisesRegex(RuntimeError,"stop after scene cut"):
                    frame=np.zeros((8,8,3),np.uint8)
                    if gpu:eng.process_gpu_frame(frame,frame,capture_mono=10.3)
                    else:eng.process_frame(frame,capture_mono=10.3)
            self.assertIsNone(eng._position_gate.pending)
            self.assertFalse(eng._position_gate.begin(10.3, CTX))

    def test_actual_cpu_gpu_no_progress_or_verifier_before_confirmation(self):
        for gpu in (False,True):
            eng=self.engine();self.prime(eng)
            eng.db.profile_access=nullcontext
            eng._snapshot=ve.VisionSnapshot(window_found=True,mode="overworld",player_known=True,active_area_id=100000)
            eng._observe_compass=Mock();eng._report_frame=lambda snap,*a:snap
            eng.get_snapshot=lambda:eng._snapshot
            eng._compute_mm_1080_px_per_native=Mock(return_value=1.)
            eng._run_minimap_auto_verifier=Mock(return_value=[])
            eng._advance_gps_and_emit_toast=Mock()
            self.local(eng,50.,58)
            frame=np.zeros((8,8,3),np.uint8)
            with patch.object(ve,"locate_minimap_player_arrow",return_value=(0.,145.5,123.5,1.)):
                kwargs=dict(hwnd=1,screen_rect=(0,0,2560,1440),capture_method="dxgi")
                if gpu:
                    st=eng.process_gpu_frame(frame,frame,capture_mono=10.2,**kwargs)
                else:
                    st=eng.process_frame(frame,capture_mono=10.2,**kwargs)
                self.assertEqual(st.minimap_confidence,0.)
                eng._run_minimap_auto_verifier.assert_not_called()
                eng._advance_gps_and_emit_toast.assert_not_called()
                self.local(eng,52.,58)
                if gpu:
                    st=eng.process_gpu_frame(frame,frame,capture_mono=10.3,**kwargs)
                else:
                    st=eng.process_frame(frame,capture_mono=10.3,**kwargs)
                self.assertGreater(st.minimap_confidence,0.)
                eng._run_minimap_auto_verifier.assert_called_once()
                eng._advance_gps_and_emit_toast.assert_called_once()

if __name__=="__main__": unittest.main()
