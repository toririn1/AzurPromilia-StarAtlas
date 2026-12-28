"""Staged-only regression harness. No real overlay, capture, GPU, game or windows.

Original overlay run-loop regressions come from upstream mocked OverlayLoopTests.
Only explicitly listed methods are run; real-window/offscreen-D3D tests excluded.
Pure helper/guard tests use fake data and actual staged methods.
"""
import pathlib
import sys
from types import SimpleNamespace
import unittest
import importlib.util
from unittest.mock import Mock, patch

STAGE=pathlib.Path(__file__).resolve().parent.parent
CLONE=STAGE
sys.path.insert(0,str(CLONE))
sys.path.insert(0,str(CLONE/'tests'))
import ap_map_overlay
ap_map_overlay.__path__.insert(0,str(STAGE/'ap_map_overlay'))

import numpy as np
import test_issue1_capture as original
import test_gps_router as old_gps
from ap_map_overlay import gpu_overlay_controller as overlay
from ap_map_overlay.capture_cadence import AdaptiveCadence, Tick, Mode, Outcome, Fix
from ap_map_overlay.vision_engine import VisionEngine, VisionSnapshot

assert pathlib.Path(overlay.__file__).resolve().is_relative_to(STAGE)
assert pathlib.Path(sys.modules['ap_map_overlay.vision_engine'].__file__).resolve().is_relative_to(STAGE)


class LightMockLoop(original.OverlayLoopTests):
    def test_light_skips_capture_not_processing_or_timeout(self):
        self.db.profile_revision=1
        self.db.capture_binding=lambda:('manual','game','',original.GAME,1)
        self.db.overlay_minimap_gps_enabled=False
        self.db.special_kibo_radar_enabled=True
        self.db.auto_verify_kibo_puzzle=True
        self.db.auto_verify_chest_wumi=True
        self.db.auto_verify_astraxiom=False
        self.db.sweep_footprint_enabled=False
        current=[0.0]
        sequence=[0]
        latest=[VisionSnapshot(mode='overworld',window_found=True,window_hwnd=original.GAME,
                               viewport_screen_rect=original.RECT)]
        def monotonic():
            current[0]+=.0002
            return current[0]
        def process(*_,**kw):
            sequence[0]+=1
            self.assertTrue(kw.get('require_genuine_overworld_probes'))
            latest[0]=VisionSnapshot(
                mode='overworld',window_found=True,window_hwnd=original.GAME,
                viewport_screen_rect=original.RECT,frame_id=sequence[0],
                capture_mono=current[0],player_known=True,active_area_id=100000,
                player_wx=sequence[0]*.1,player_wz=0,player_heading_deg=0,
                minimap_confidence=.81,
            )
            return latest[0]
        self.engine.process_gpu_frame.side_effect=process
        self.engine.get_snapshot.side_effect=lambda:latest[0]
        cls=overlay.D3D11FrameLockedOverlay
        def make(*args,**kwargs):
            o=cls(*args,**kwargs,capture_preset='light')
            o._sample_hud=Mock(return_value=(overlay.StarCompassState(),None))
            return o
        with patch.object(overlay,'D3D11FrameLockedOverlay',side_effect=make), \
             patch.object(overlay.time,'perf_counter',side_effect=monotonic), \
             patch.object(overlay.sweep_footprint,'active',return_value=False):
            self.run_frames(19045,[True]*16)
        self.gpu.enable_roi_staging_reuse.assert_called_once_with()
        counts=self.ctrl.wgc_info['cadence_counts']
        self.assertGreater(counts['cadence_skips'],0)
        self.assertGreater(counts['new_frames'],0)
        self.assertEqual(counts['new_frames'],self.engine.process_gpu_frame.call_count)
        self.assertEqual(counts['attempts'],self.gpu.acquire_duplication_viewport.call_count)
        self.assertEqual(counts['timeouts'],0)
        self.assertLess(counts['attempts'],16)


class IntegrationHelpers(unittest.TestCase):
    def test_freshness_only_changes_render_copy(self):
        c=object.__new__(overlay.D3D11FrameLockedOverlay)
        c._capture_cadence=AdaptiveCadence('light')
        c._light_guidance_visible=None
        c._ui_dirty=False
        snap=VisionSnapshot(mode='overworld',frame_id=1,player_known=True,
                            minimap_confidence=.8,player_wx=10,player_wz=20)
        d=c._capture_cadence.decide(0,Tick(True,True,(1,2,3),Mode.OVERWORLD))
        c._capture_cadence.record_capture(d,.01,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,
                                        fix=Fix(1,100000,10,20,0,.8))
        self.assertIs(c._light_display_snapshot(snap,.02),snap)
        c._ui_dirty=False
        old=c._light_display_snapshot(snap,.30)
        self.assertFalse(old.player_known)
        self.assertTrue(snap.player_known)
        self.assertEqual(old.player_wx,snap.player_wx)
        self.assertTrue(c._ui_dirty)
        self.assertEqual(old.frame_id,snap.frame_id)

    def test_original_render_identity(self):
        c=object.__new__(overlay.D3D11FrameLockedOverlay)
        c._capture_cadence=None
        snap=VisionSnapshot(mode='overworld',player_known=True)
        self.assertIs(c._light_display_snapshot(snap,0),snap)
        self.assertEqual(c._light_wait(None,None,snap,0,None),(None,None))

    def test_probe_arrays_require_both_nonempty_three_channel_inputs(self):
        arr=np.zeros((2,2,3),dtype=np.uint8)
        self.assertFalse(VisionEngine._has_genuine_overworld_probes(None))
        self.assertFalse(VisionEngine._has_genuine_overworld_probes({'boss_bar':arr}))
        self.assertFalse(VisionEngine._has_genuine_overworld_probes({'boss_bar':arr,'f_prompt':np.zeros((0,0,3))}))
        self.assertFalse(VisionEngine._has_genuine_overworld_probes({'boss_bar':arr,'f_prompt':np.zeros((2,2))}))
        self.assertTrue(VisionEngine._has_genuine_overworld_probes({'boss_bar':arr,'f_prompt':arr}))

    def test_missing_probes_never_add_spot_observation_but_real_ones_do(self):
        e=object.__new__(VisionEngine)
        e._sync_profile=Mock()
        e._last_ver_pos=None
        e._obs_state={}
        e._undo_suppressed_pois=set()
        e._coincident_poi_ids=set()
        e._atlas_bgr={1:np.zeros((16,16,3),dtype=np.uint8)}
        e._atlas_ratio={1:1.0}
        e._mm_scale=1.0
        e._extract_minimap_full_246=Mock(return_value=np.zeros((246,246,3),dtype=np.uint8))
        e._extract_all_minimap_icon_blobs=Mock(return_value=[])
        poi=SimpleNamespace(id='test-chest',name='synthetic chest',category='chest',
                            category_label='synthetic',native_px=0,native_py=0,world_x=0,world_z=0,area_id=1)
        area=SimpleNamespace(projection=SimpleNamespace(scale=1.0,world_to_pixel=lambda *_:(0,0)))
        e.db=SimpleNamespace(
            auto_verify_kibo_puzzle=False,auto_verify_chest_wumi=True,auto_verify_astraxiom=False,
            areas={1:area},auto_verify_pois_by_area={1:[poi]},poi_by_id={poi.id:poi},
            is_done=lambda _:False,mark_done=Mock(return_value=None),mark_verified_undone=Mock(),
            hotkey_undo_mark='test',
        )
        img=np.zeros((246,246,4),dtype=np.uint8)
        probe=np.zeros((16,16,4),dtype=np.uint8)
        probes={'boss_bar':probe,'f_prompt':probe}
        def observe(t,p):
            return e._run_minimap_auto_verifier(img,1,0,0,.8,t,full_size=(1920,1080),probes=p,
                                               require_genuine_overworld_probes=True)
        # Missing and invalid evidence never fill the streak, even if patient.
        for t in [1.0,1.4,1.8,2.2]:
            report=observe(t,None)
            self.assertEqual(report[0]['spot_hits'] if 'spot_hits' in report[0] else e._obs_state[poi.id]['spot'],0)
            self.assertEqual(report[0]['state'],'on_spot_waiting_probe')
        e.db.mark_done.assert_not_called()
        observe(2.6,probes)
        self.assertEqual(e._obs_state[poi.id]['spot'],1)
        observe(2.8,None)
        self.assertEqual(e._obs_state[poi.id]['spot'],1)
        observe(3.0,probes)
        self.assertEqual(e._obs_state[poi.id]['spot'],2)
        observe(3.2,{'boss_bar':probe})
        self.assertEqual(e._obs_state[poi.id]['spot'],2)
        e.db.mark_done.assert_not_called()
        observe(3.4,probes)
        e.db.mark_done.assert_called_once()

def suite():
    s=unittest.TestSuite()
    for n in (
        'test_win11_wgc_survives_focus_loss_and_nonborderless_session',
        'test_win11_timeout_preserves_session_unavailable_prints_even_in_foreground',
        'test_win10_dxgi_then_background_printwindow_then_dxgi',
        'test_record_mode_uses_window_capture_on_win10',
        'test_failed_win10_affinity_uses_only_printwindow',
        'test_missing_winrt_library_keeps_overlay_and_window_capture_running',
        'test_unsafe_z_order_hides_overlay_and_continues_tracking_until_minimized',
        'test_win11_windowed_foreground_prefers_same_band_and_falls_back_to_topmost',
        'test_frame_from_rebound_window_is_discarded',
    ):
        s.addTest(original.OverlayLoopTests(n))
    for n in (
        'test_direct_arrival_and_completed_route','test_done_poi_requires_current_binding_and_proximity',
        'test_flyby_thresholds_and_forward_projection','test_flyby_rejects_wrong_direction_and_stale_history',
        'test_close_checkpoints_share_one_fix_without_skipping_events','test_invalid_inputs_preserve_route',
    ):
        s.addTest(old_gps.TestGpsNavigator(n))
    s.addTest(LightMockLoop('test_light_skips_capture_not_processing_or_timeout'))
    s.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(IntegrationHelpers))
    spec=importlib.util.spec_from_file_location('staged_cadence_tests',STAGE/'tests/test_capture_cadence.py')
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    s.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
    return s


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(suite())
    raise SystemExit(0 if result.wasSuccessful() else 1)
