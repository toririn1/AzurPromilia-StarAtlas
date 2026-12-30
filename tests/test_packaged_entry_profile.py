"""Exercise the actual entry script up to its first application import, then actual safe constructors."""
import os,sys,unittest,json,hashlib,subprocess,builtins,runpy
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace as S
from tempfile import TemporaryDirectory
repo=Path(__file__).resolve().parents[1]
root=Path(os.environ.get("TEMP",str(Path.home())))
sys.path[:0]=[str(repo),str(repo/"tests")]
os.chdir(repo)
ON=("AP_DISPLAY_PERSISTENCE","AP_ORIGINAL_GPS_HEADING","AP_ORIGINAL_GPS_GUARD","AP_ORIGINAL_OPPOSITE_GUARD","AP_GPS_PROXY_SLEW","AP_MAP_QUICK_TOOLS","AP_FLOATING_MENU","AP_COMPACT_HOME")
OFF=("AP_POSITION_CONFIRM_GATE","AP_GPS_PROXY_HOLD","AP_GPS_REACQUIRE_SLEW","AP_STABLE_GPS_HEADING","AP_STABLE_GPS_MID_GUARD","AP_CAMERA_TRACE","AP_LOCAL_KIBO_ICON_DIR")
class AtApplicationImport(Exception):pass
def entry(frozen,overrides=None):
    env={k:v for k,v in os.environ.items() if not k.startswith("AP_")}
    env.update(overrides or {})
    orig=builtins.__import__
    def stop(name,*args,**kwargs):
        if name.startswith("ap_map_overlay"):raise AtApplicationImport(name)
        return orig(name,*args,**kwargs)
    with patch.dict(os.environ,env,clear=True),patch.object(sys,"frozen",frozen,create=True),patch.object(builtins,"__import__",side_effect=stop):
        try:runpy.run_path(str(repo/"run_overlay.py"),run_name="__main__")
        except AtApplicationImport as e:assert str(e)=="ap_map_overlay"
        else:raise AssertionError("entry did not hit first app import")
        return {k:v for k,v in os.environ.items() if k.startswith("AP_")}
from ap_map_overlay import app_meta,star_compass,star_compass_render,gpu_overlay_controller as gpu
from ap_map_overlay import control_hub_window as control,workshop_client,ui_text_scale
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator
from ap_map_overlay.capture_visibility import CaptureVisibilityPreference
from ap_map_overlay.font_ko import install_application_font
from PyQt6.QtWidgets import QApplication
from test_minimap_visual_hold import snap,route
class Profile(unittest.TestCase):
    def test_entry_defaults_and_overrides(self):
        self.assertEqual(entry(True),dict.fromkeys(ON,"1"))
        self.assertEqual(entry(False),{})
        overrides={"AP_ORIGINAL_GPS_GUARD":"0","AP_FLOATING_MENU":"0","AP_COMPACT_HOME":"","AP_STABLE_GPS_HEADING":"1","AP_DIAGNOSTIC_DRIVE":"F:"}
        expected=dict.fromkeys(ON,"1");expected.update(overrides)
        self.assertEqual(entry(True,overrides),expected)
        self.assertEqual(entry(False,overrides),overrides)
        self.assertFalse(set(entry(True))&set(OFF))
    def test_actual_compass_and_hold(self):
        for frozen in (False,True):
            with self.subTest(frozen=frozen),patch.dict(os.environ,entry(frozen),clear=True),patch.object(gpu.ctypes,"WinDLL",return_value=Mock()),patch.object(gpu,"is_win11_or_newer",return_value=False),patch.object(gpu,"ForegroundHotkeys",return_value=Mock()),patch.object(gpu,"WNDPROC_TYPE",return_value=Mock()),patch.object(gpu,"D3D11GpuEngine") as device:
                tracker=star_compass.StarCompass()
                self.assertEqual(tracker.original_gps is not None,frozen)
                self.assertIsNone(tracker.stable_gps);self.assertIsNone(tracker.proxy_continuity)
                if frozen:
                    self.assertIsInstance(tracker.original_gps,star_compass.GuardedOriginalGpsHeading)
                    self.assertTrue(tracker.original_gps.opposite_guard)
                    for i in range(45):
                        raw=180. if 10<=i<=17 else 0.
                        angle=tracker.original_gps.update(raw,0.,i/45)
                        self.assertLess(abs(star_compass.relative_bearing(angle,0.)),1.)
                obj=gpu.D3D11FrameLockedOverlay(S(),S(gps=None))
                self.assertEqual(obj._minimap_hold.persistence,frozen)
                self.assertEqual(obj._compass_smoother.proxy_slew,frozen)
                self.assertFalse(obj._compass_smoother.recovery_slew)
                self.assertFalse(obj._running);self.assertIsNone(obj._thread);device.assert_not_called()
                if frozen:
                    h=obj._minimap_hold
                    self.assertEqual(h.sample(snap(),route(),10.01,enabled=True,new_frame=True),"live")
                    h.remember({"cx":150.})
                    self.assertEqual(h.sample(snap(11.,mode="idle",player_known=False,minimap_confidence=0),route(),11.01,enabled=True,new_frame=True),"hold")
                    self.assertEqual(h.sample(snap(13.1,mode="idle",player_known=False,minimap_confidence=0),route(),13.11,enabled=True,new_frame=True),"search")
                    self.assertIsNone(h.geometry)
    def test_actual_hub_startup(self):
        app=QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False);self.assertTrue(install_application_font(app))
        for frozen,overrides,compact,global_menu,quick in [(True,{},True,True,True),(False,{},False,False,False),(True,{"AP_COMPACT_HOME":"0","AP_FLOATING_MENU":"0","AP_MAP_QUICK_TOOLS":"0"},False,False,False)]:
            env=entry(frozen,overrides)
            env.update(AP_DISABLE_UPDATE_CHECK="1",AP_DISABLE_RELEASE_NOTES="1",QT_QPA_PLATFORM="offscreen",TEMP=str(root),TMP=str(root))
            with self.subTest(frozen=frozen,overrides=overrides),TemporaryDirectory() as td,patch.dict(os.environ,env,clear=True),patch.object(app_meta,"state_dir",lambda:Path(td)),patch.object(ui_text_scale,"_current",100),patch.object(workshop_client,"_private_access",None),patch.object(control.DesktopGameWindowCapture,"list_candidate_windows",side_effect=AssertionError("capture forbidden")),patch("socket.socket",side_effect=AssertionError("network forbidden")):
                state=Path(td);workshop_client.configure_private_access(state/"workshop.json")
                db=MapDatabase(state_file=state/"progress.json");gps=GpsNavigator(db,state/"gps.json")
                gps.add_waypoint_world(100000,20,10);gps.add_waypoint_world(100000,40,10);gps.skip_current_waypoint()
                db.mark_done(next(p.id for p in db.poi_by_id.values() if p.category=="chest"),source="manual_hotkey")
                before=gps.get_snapshot();done=dict(db.done_map);settings=db.get_filter_state()
                h=control.ControlHubWindow(db,None,gps,tray_enabled=False,show_startup_notes=False,capture_preference=CaptureVisibilityPreference(state/"visibility.json"))
                try:
                    for t in (h.timer,h.startup_check,h.startup_notes_timer,h._opacity_save,h._pick_fg_timer):t.stop()
                    h.show();app.processEvents()
                    self.assertEqual(h._compact_active,compact);self.assertEqual(h._map_quick_tools is not None,quick)
                    if quick:self.assertEqual(h._map_quick_tools.global_menu,global_menu)
                    self.assertTrue(h.isVisible()) # no game -> recovery not hidden
                    self.assertEqual(gps.get_snapshot(),before);self.assertEqual(db.done_map,done);self.assertEqual(db.get_filter_state(),settings)
                    if frozen and not overrides and os.environ.get("FRIEND_QA_OUTPUT"):self.assertTrue(h.grab().save(str(Path(os.environ["FRIEND_QA_OUTPUT"])/"packaged-home.png")))
                finally:h.close();app.processEvents()
if __name__=="__main__":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Profile))
    sys.exit(not result.wasSuccessful())
