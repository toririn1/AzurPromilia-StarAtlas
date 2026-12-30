"""Pure status + offscreen actual display consumers, no game/DB/capture/network."""
import os
import unittest
import ast
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AP_DISABLE_UPDATE_CHECK"] = "1"
os.environ["AP_DISABLE_RELEASE_NOTES"] = "1"
from PyQt6.QtWidgets import QApplication, QLabel
from ap_map_overlay.tracking_status import classify_tracking
from ap_map_overlay.vision_engine import VisionSnapshot
from ap_map_overlay.control_hub_window import ControlHubWindow
from ap_map_overlay.gpu_overlay_controller import D3D11FrameLockedOverlay

BASE = VisionSnapshot(window_found=True, mode="overworld", active_area_id=100000,
                      active_area_name="새싹 골짜기", player_known=True,
                      player_wx=1.0, player_wz=2.0, minimap_confidence=.65)

class FakeBaker:
    def __init__(self): self.atlas=SimpleNamespace(entries={});self.keys=[]
    def bake_custom_pill(self,key,image):
        self.keys.append(key)
        out=(0.0,0.0,1.0,1.0,image.width(),image.height())
        self.atlas.entries[key]=out
        return out

class TrackingStatusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["tracking-status-test"])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_state_priority_and_no_timestamp_guess(self):
        for snap,enabled,route,area,expected in [
            (BASE,True,True,100000,"fix"),(replace(BASE,minimap_confidence=0),True,True,100000,"coast"),
            (replace(BASE,player_known=False,minimap_confidence=0),True,True,100000,"lost"),
            (replace(BASE,window_found=False),True,True,100000,"target_missing"),
            (BASE,True,True,101000,"route_mismatch"),(BASE,False,True,101000,"paused"),
            (replace(BASE,mode="big_map",big_map_view=object()),True,True,100000,"map"),
            (replace(BASE,mode="big_map",big_map_view=object()),True,True,101000,"map_mismatch"),
            (replace(BASE,mode="big_map",big_map_view=object(),big_map_hold_frame=True),True,True,101000,"map_hold"),
            (replace(BASE,minimap_confidence=float("nan")),True,False,None,"coast"),
            (None,True,False,None,"target_missing"),
        ]:
            with self.subTest(expected=expected):
                self.assertEqual(classify_tracking(snap,enabled=enabled,route_active=route,route_area=area),expected)
        self.assertEqual(classify_tracking(replace(BASE,timestamp=0,capture_mono=0),enabled=True),"fix")

    def test_cached_indicator_key_includes_status_class(self):
        # Coasting can have byte-for-byte identical visible x,z and player_known;
        # key must include classification, not just pose.
        src=Path(__file__).resolve().parents[1]/"ap_map_overlay"/"gpu_overlay_controller.py"
        tree=ast.parse(src.read_text(encoding="utf8"));matches=[]
        for node in ast.walk(tree):
            if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="base_key" for t in node.targets) and isinstance(node.value,ast.Tuple):matches.append(node.value)
        self.assertEqual(len(matches),1)
        self.assertTrue(any(isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=="classify_tracking" for x in matches[0].elts))
        self.assertNotEqual(classify_tracking(BASE,enabled=True),classify_tracking(replace(BASE,minimap_confidence=0),enabled=True))
        self.assertEqual(classify_tracking(BASE,enabled=True),classify_tracking(replace(BASE,minimap_confidence=.77),enabled=True))

    def test_camera_pending_cache_transition_only(self):
        from ap_map_overlay.gpu_overlay_controller import _camera_pending_key
        from ap_map_overlay.star_compass import StarCompassState
        waiting=replace(BASE,star_compass=StarCompassState(camera_heading_pending=True))
        rare=replace(waiting,star_compass=StarCompassState(camera_heading_pending=True,rare_heading_pending=True))
        recovered=replace(BASE,star_compass=StarCompassState())
        self.assertEqual(_camera_pending_key(BASE),(False,False,False,False))
        self.assertNotEqual(_camera_pending_key(waiting),_camera_pending_key(BASE))
        self.assertEqual(_camera_pending_key(waiting),_camera_pending_key(replace(waiting,frame_id=55,capture_mono=99.,player_heading_deg=180.)))
        self.assertNotEqual(_camera_pending_key(rare),_camera_pending_key(waiting))
        self.assertNotEqual(_camera_pending_key(recovered),_camera_pending_key(rare))
        self.assertEqual(_camera_pending_key(recovered),_camera_pending_key(BASE))
        self.assertEqual(_camera_pending_key(replace(BASE,star_compass=StarCompassState(experimental_heading=True))),(False,False,True,False))
        self.assertIsNone(_camera_pending_key(replace(BASE,mode="big_map")))
        # Ensure both real loop branches consume the same bounded key and
        # timeout rebuild checks the transition rather than a frame counter.
        src=Path(__file__).resolve().parents[1]/"ap_map_overlay"/"gpu_overlay_controller.py"
        tree=ast.parse(src.read_text(encoding="utf8"))
        assignments=[n for n in ast.walk(tree) if isinstance(n,ast.Assign)]
        key_reads=[n for n in assignments if isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id=="_camera_pending_key"]
        self.assertEqual(len(key_reads),2)
        self.assertTrue(any(isinstance(t,ast.Name) and t.id=="base_key" for n in assignments for t in n.targets if isinstance(n.value,ast.Tuple) and any(isinstance(e,ast.Name) and e.id=="camera_pending" for e in n.value.elts)))
        self.assertTrue(any(isinstance(t,ast.Name) and t.id=="rebuild" for n in assignments for t in n.targets if any(isinstance(x,ast.Name) and x.id=="camera_pending_changed" for x in ast.walk(n.value))))
    def test_actual_main_badge(self):
        host=SimpleNamespace(db=SimpleNamespace(overlay_enabled=True,capture_mode="auto"),badge=QLabel(),heading=QLabel(),capture_mode=SimpleNamespace(currentData=lambda:"auto"),_apply_connection_recovery=lambda plan:None)
        route=SimpleNamespace(active=True,area_id=100000)
        for snap,text in [(BASE,"위치 인식됨"),(replace(BASE,minimap_confidence=0),"추정 위치"),
                          (replace(BASE,player_known=False),"위치 미확인"),(replace(BASE,active_area_id=101000),"안내 지역 불일치"),
                          (replace(BASE,window_found=False),"게임 창 대기 중"),(replace(BASE,mode="big_map",big_map_view=object(),big_map_hold_frame=True),"큰 지도 마지막 위치")]:
            ControlHubWindow._refresh_tracking_status(host,snap,route,{})
            self.assertIn(text,host.badge.text())
        host.db.overlay_enabled=False
        ControlHubWindow._refresh_tracking_status(host,BASE,route,{"error":"error"})
        self.assertIn("일시정지",host.badge.text())
        host.db.overlay_enabled=True
        ControlHubWindow._refresh_tracking_status(host,BASE,route,{"error":"test error"})
        self.assertIn("오류",host.badge.text());self.assertTrue(host.heading.toolTip())
        ControlHubWindow._refresh_tracking_status(host,BASE,route,{})
        self.assertFalse(host.heading.toolTip());self.assertIn("위치 인식됨",host.badge.text())

    def test_actual_hud_no_mutation_and_recovery_visible_without_auto_verifiers(self):
        wp=SimpleNamespace(wx=6.,wz=2.,label="목표")
        snap=SimpleNamespace(active=True,area_id=100000,active_idx=0,waypoints=(wp,),remaining_m=0,
                             waiting_for_transfer=lambda *a:False)
        def forbidden(*args,**kw):raise AssertionError("route mutation forbidden")
        gps=SimpleNamespace(get_snapshot=lambda:snap,update_player_position=forbidden,skip_current_waypoint=forbidden)
        db=SimpleNamespace(overlay_enabled=True,auto_verify_kibo_puzzle=False,auto_verify_chest_wumi=False,
                           auto_verify_astraxiom=False,quiet_hud_enabled=False)
        host=SimpleNamespace(gps=gps,db=db);baker=FakeBaker()
        original=(snap.active_idx,snap.waypoints)
        cases=[(BASE,"5m","fix"),(replace(BASE,minimap_confidence=0),"추정 위치","coast"),
               (replace(BASE,player_known=False,minimap_confidence=0),"위치 미확인","lost"),
               (replace(BASE,active_area_id=101000),"안내 지역 불일치","route_mismatch")]
        with patch("ap_map_overlay.gpu_overlay_controller.snapshot_waypoint_label",return_value="목표"):
            for state,label,status in cases:
                rows=[];D3D11FrameLockedOverlay._append_overworld_indicator(host,baker,state,1920,1080,1.,rows)
                self.assertEqual(len(rows),1);key=baker.keys[-1];self.assertIn(label,key[1]);self.assertEqual(key[3],status)
                self.assertEqual(key[4],status=="fix")
                if status!="fix":self.assertNotIn("5m",key[1])
            from ap_map_overlay.star_compass import StarCompassState
            pending=replace(BASE,star_compass=StarCompassState(camera_heading_pending=True,rare_heading_pending=True))
            D3D11FrameLockedOverlay._append_overworld_indicator(host,baker,pending,1920,1080,1.,[])
            self.assertIn("카메라 방향 확인 중",baker.keys[-1][1])
            self.assertIn("희귀 키보 감지",baker.keys[-1][1])
            baker.atlas.entries.clear()
            D3D11FrameLockedOverlay._append_overworld_indicator(host,baker,BASE,1920,1080,1.,[])
            self.assertNotIn("카메라 방향 확인 중",baker.keys[-1][1])
            host._minimap_hold=SimpleNamespace(status="off",capture_expired=True)
            baker.atlas.entries.clear()
            D3D11FrameLockedOverlay._append_overworld_indicator(host,baker,BASE,1920,1080,1.,[])
            self.assertEqual(baker.keys[-1][3],"lost")
            self.assertFalse(baker.keys[-1][4])
            self.assertNotIn("5m",baker.keys[-1][1])
            del host._minimap_hold
            db.overlay_enabled=False;rows=[]
            D3D11FrameLockedOverlay._append_overworld_indicator(host,baker,BASE,1920,1080,1.,rows)
            self.assertIn("일시정지",baker.keys[-1][1])
        self.assertEqual(original,(snap.active_idx,snap.waypoints))

if __name__=="__main__":unittest.main()
