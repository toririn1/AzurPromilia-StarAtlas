"""Isolated native map tests: no live game, capture, network or profile writes."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import tempfile
import unittest
from time import perf_counter
from types import SimpleNamespace as S
from unittest.mock import Mock, patch
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import app_meta, workshop_client
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator,GpsSnapshot,GpsWaypoint,native_point_in_bounds
from ap_map_overlay.native_map_dialog import NativeMapDialog
from ap_map_overlay.workspace_windows import configure_workspace
from ap_map_overlay.floating_map import FloatingPreferences,load_preferences,save_preferences,guidance_summary

class FloatingMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="floating-map-")))
        self.enterContext(patch.object(app_meta,"state_dir",lambda:self.root))
        self.db=MapDatabase(state_file=self.root/"progress.json")
        self.gps=GpsNavigator(self.db,self.root/"gps.json")
        self.poi=next(p for p in self.db.poi_by_id.values() if p.area_id==100000 and native_point_in_bounds(self.db.areas[p.area_id],p.native_px,p.native_py))
        self.pos=(self.poi.area_id,self.poi.native_px,self.poi.native_py)
        self.snap=S(window_found=True,mode="overworld",player_known=True,minimap_confidence=.9,
                    capture_mono=perf_counter(),active_area_id=self.pos[0],
                    player_npx=self.pos[1],player_npy=self.pos[2])
        self.engine=S(get_snapshot=lambda:self.snap)
        self.dialog=configure_workspace(NativeMapDialog(None,self.db,self.gps,self.engine))
        self.addCleanup(self.dialog.close)
        self.addCleanup(self.app.processEvents)
    def state(self):
        p=self.poi
        w=GpsWaypoint("waypoint",p.area_id,p.world_x,p.world_z,p.native_px,p.native_py)
        return GpsSnapshot(gps_version=1,active_area_id=p.area_id,waypoints=(w,))
    def test_display_assets_color_and_aligned(self):
        from ap_map_overlay.native_map_dialog import load_display_atlas
        from ap_map_overlay.app_meta import resource_root
        from PyQt6.QtGui import QImage
        import cv2
        import numpy as np
        for aid in (100000,101000,200000,701001):
            with self.subTest(aid=aid):
                img=load_display_atlas(aid)
                self.assertIsNotNone(img)
                self.assertEqual(img.width(),img.height())
                self.assertLessEqual(img.width(),2048)
                small=img.scaled(256,256).convertToFormat(QImage.Format.Format_RGB888)
                ptr=small.constBits();ptr.setsize(small.sizeInBytes())
                pixels=np.frombuffer(ptr,np.uint8).reshape(256,small.bytesPerLine())[:,:768].reshape(256,256,3)
                spread=np.ptp(pixels.astype(np.int16),axis=2).mean()
                if aid==701001:
                    self.assertEqual(spread,0)
                else:
                    self.assertGreater(spread,5)
                    ref=cv2.imdecode(np.fromfile(resource_root()/"native_atlas"/str(aid)/"reference.jpg",np.uint8),cv2.IMREAD_GRAYSCALE)
                    ref=cv2.resize(ref,(256,256))
                    gray=cv2.cvtColor(pixels,cv2.COLOR_RGB2GRAY)
                    self.assertGreater(np.corrcoef(ref.ravel(),gray.ravel())[0,1],.97)

    def test_settings_roundtrip_and_invalid(self):
        p=self.root/"floating.json"
        self.assertEqual(load_preferences(p),FloatingPreferences())
        pref=FloatingPreferences(False,70,(10,20,800,500))
        self.assertTrue(save_preferences(pref,p));self.assertEqual(load_preferences(p),pref)
        p.write_text('{"compact":1,"opacity":0,"geometry":[0,0,-1,200]}')
        self.assertEqual(load_preferences(p),FloatingPreferences())
    def test_same_window_compact_follow_lock_and_hide(self):
        d=self.dialog
        before=(self.gps.get_snapshot(),self.db.state_version)
        d.show_floating();self.app.processEvents()
        self.assertTrue(d.isVisible());self.assertTrue(d._floating)
        self.assertTrue(d.windowFlags()&Qt.WindowType.WindowStaysOnTopHint)
        self.assertEqual(d.windowType(),Qt.WindowType.Tool)
        self.assertTrue(d.windowFlags()&Qt.WindowType.FramelessWindowHint)
        self.assertTrue(d.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(d._float_compact);self.assertFalse(d.mode_controls.isVisible())
        d._set_float_hover(False);self.assertFalse(d.float_menu.isVisible())
        before_canvas=d.canvas.geometry()
        d._set_float_hover(True);self.app.processEvents()
        self.assertTrue(d.float_header.isVisible())
        self.assertIs(d.float_menu.parentWidget(),d.canvas)
        self.assertEqual(d.canvas.geometry(),before_canvas)
        d._set_float_hover(False);self.assertFalse(d.float_menu.isVisible())
        self.snap.capture_mono=perf_counter()
        d.refresh_existing(self.snap,self.state())
        self.assertIsNotNone(d.canvas.player);self.assertTrue(d.canvas.destination_line)
        self.assertIn("직선",d.float_status.text())
        d._manual_pan();self.assertFalse(d.float_follow.isChecked())
        d.float_follow.setChecked(True)
        d._set_float_compact(False);self.app.processEvents()
        self.assertTrue(d.mode_controls.isVisible())
        self.assertFalse(d.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
        d.float_opacity.setCurrentIndex(d.float_opacity.findData(70))
        d._lock_floating();self.app.processEvents()
        self.assertTrue(d.windowFlags()&Qt.WindowType.WindowTransparentForInput)
        self.assertTrue(d.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
        d.hide_floating();self.app.processEvents()
        self.assertFalse(d.isVisible())
        with patch.object(d,"_reload_points",side_effect=AssertionError("hidden update")):
            d.refresh_existing(self.snap,self.state())
        self.assertEqual(load_preferences().opacity,70)
        d.show_floating();self.app.processEvents()
        self.assertFalse(d._float_locked)
        self.assertFalse(d.windowFlags()&Qt.WindowType.WindowTransparentForInput)
        d.leave_floating();self.app.processEvents()
        self.assertFalse(d._floating)
        self.assertFalse(d.windowFlags()&Qt.WindowType.WindowStaysOnTopHint)
        self.assertFalse(d.float_header.isVisible())
        self.assertEqual((self.gps.get_snapshot(),self.db.state_version),before)
    def test_hover_click_zoom_bulk_and_type_selection_without_hub(self):
        from PyQt6.QtCore import QPoint,QPointF
        from PyQt6.QtGui import QWheelEvent
        from PyQt6.QtTest import QTest
        from ap_map_overlay.native_filter_picker import filter_rows
        d=self.dialog
        self.db.update_filters(selected_kibo_species=[],selected_collect_items=[])
        before=self.gps.get_snapshot()
        d.show_floating();self.app.processEvents()
        self.snap.capture_mono=perf_counter();d.refresh_existing(self.snap,self.state())
        with patch("ap_map_overlay.native_map_dialog.QCursor.pos",return_value=d.mapToGlobal(d.rect().center())):
            d._set_float_hover(True);self.app.processEvents()
            self.assertFalse(d.float_bulk["kibo"][0].isVisible())
            self.assertFalse(d.float_bulk["collect"][0].isVisible())
            original=d.geometry();original_canvas=d.canvas.size()
            QTest.mouseClick(d.float_settings_btn,Qt.MouseButton.LeftButton);self.app.processEvents()
            self.assertTrue(d.float_zoom_in.isVisible());self.assertTrue(d.float_zoom_out.isVisible())
            self.assertFalse(d.float_btn.isVisible())
            initial=d.canvas.span
            QTest.mouseClick(d.float_zoom_in,Qt.MouseButton.LeftButton)
            self.assertLess(d.canvas.span,initial)
            zoomed=d.canvas.span
            self.snap.capture_mono=perf_counter();d.refresh_existing(self.snap,self.state())
            self.assertEqual(d.canvas.span,zoomed)
            QTest.mouseClick(d.float_zoom_out,Qt.MouseButton.LeftButton)
            self.assertAlmostEqual(d.canvas.span,initial)
            QTest.mouseClick(d.float_settings_btn,Qt.MouseButton.LeftButton);self.app.processEvents()
            local=QPointF(d.canvas.width()/2,d.canvas.height()*.85)
            ev=QWheelEvent(local,QPointF(d.canvas.mapToGlobal(local.toPoint())),QPoint(),QPoint(0,120),
                           Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
            self.app.sendEvent(d.canvas,ev)
            self.assertLess(d.canvas.span,initial)
            for kind,field,group in (("kibo","selected_kibo_species","capturable_kibo"),
                                      ("collect","selected_collect_items","collect")):
                QTest.mouseClick(d.float_filter_btn,Qt.MouseButton.LeftButton);self.app.processEvents()
                check,detail=d.float_bulk[kind]
                self.assertTrue(check.isVisible())
                QTest.mouseClick(check,Qt.MouseButton.LeftButton,pos=QPoint(8,check.height()//2))
                expected={r.raw for r in filter_rows(self.db,kind)}
                state=self.db.get_filter_state()
                self.assertTrue(expected);self.assertEqual(set(state[field]),expected)
                self.assertIn(group,state["active_groups"])
                self.assertEqual(check.checkState(),Qt.CheckState.Checked)
                QTest.mouseClick(detail,Qt.MouseButton.LeftButton);self.app.processEvents()
                self.assertTrue(d.float_filter_btn.isChecked())
                self.assertTrue(d.float_type_list.isVisible())
                self.assertGreater(d.float_type_list.count(),0)
                item=d.float_type_list.item(0);raw=item.data(Qt.ItemDataRole.UserRole)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.assertNotIn(raw,self.db.get_filter_state()[field])
                self.assertEqual(check.checkState(),Qt.CheckState.PartiallyChecked)
                QTest.mouseClick(check,Qt.MouseButton.LeftButton,pos=QPoint(8,check.height()//2))
                self.assertEqual(set(self.db.get_filter_state()[field]),expected)
                QTest.mouseClick(check,Qt.MouseButton.LeftButton,pos=QPoint(8,check.height()//2))
                self.assertEqual(self.db.get_filter_state()[field],[])
                self.assertNotIn(group,self.db.get_filter_state()["active_groups"])
                d.float_filter_btn.setChecked(False)
            self.assertEqual(d.geometry(),original);self.assertEqual(d.canvas.size(),original_canvas)
            self.assertTrue(d._float_compact)
            self.assertEqual(self.gps.get_snapshot(),before)
            self.assertTrue(d.canvas.rect().contains(d.float_menu.geometry()))
            d._set_float_hover(False)
            self.assertFalse(d.float_menu.isVisible())

    def test_settings_and_filters_stay_open_when_cursor_leaves(self):
        d=self.dialog;d.show_floating();self.app.processEvents()
        d._set_float_hover(False);self.assertTrue(d.float_zoom_in.isVisible());self.assertTrue(d.float_zoom_out.isVisible())
        self.assertTrue(d.float_compact_btn.isVisible())
        d._set_float_hover(True);d.float_settings_btn.setChecked(True);self.app.processEvents()
        d._set_float_hover(False);self.assertFalse(d.float_settings.isVisible())
        self.assertTrue(d.float_settings_btn.isChecked())
        d._set_float_hover(True);self.assertTrue(d.float_settings.isVisible())
        d.float_settings_btn.setChecked(False)
        d._set_float_hover(True);d.float_filter_btn.setChecked(True);self.app.processEvents()
        d._set_float_hover(False);self.assertFalse(d.float_filters.isVisible())
        self.assertTrue(d.float_filter_btn.isChecked())
        d._set_float_hover(True);self.assertTrue(d.float_filters.isVisible())
        d.float_filter_btn.setChecked(False);d._set_float_hover(False)
        self.assertFalse(d.float_menu.isVisible());self.assertTrue(d.float_zoom_in.isVisible())
        d._lock_floating();self.assertFalse(d.map_tools.isVisible())

    def test_alt_hover_uses_local_focus_only_while_over_map(self):
        d=self.dialog;d.show_floating();self.app.processEvents()
        with patch("ap_map_overlay.native_map_dialog.QApplication.queryKeyboardModifiers",return_value=Qt.KeyboardModifier.AltModifier), patch("ap_map_overlay.native_map_dialog.QCursor.pos",return_value=d.mapToGlobal(d.rect().center())):
            with patch("ap_map_overlay.native_map_dialog.can_start_map_interaction",return_value=False):
                d._maybe_begin_float_interaction();self.assertFalse(d._float_interaction)
            with patch("ap_map_overlay.native_map_dialog.can_start_map_interaction",return_value=True):
                d._maybe_begin_float_interaction();self.assertTrue(d._float_interaction)
                self.assertFalse(d.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
        # Releasing Alt is not the end of the interaction.
        with patch("ap_map_overlay.native_map_dialog.QApplication.queryKeyboardModifiers",return_value=Qt.KeyboardModifier.NoModifier):
            d._maybe_begin_float_interaction();self.assertTrue(d._float_interaction)
        with patch("ap_map_overlay.native_map_dialog.restore_game_focus") as restore:
            d._set_float_hover(False)
            self.assertFalse(d._float_interaction);self.assertTrue(d.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
            restore.assert_called_once()
        self.assertFalse(d.float_menu.isVisible())

    def test_side_drawer_keeps_map_geometry_and_reopens_page(self):
        from PyQt6.QtCore import QRect,QPoint
        d=self.dialog;d.show_floating();self.app.processEvents()
        d.resize(440,380);d.move(900,100);self.app.processEvents()
        before=d.geometry();size=d.canvas.size();origin=d.canvas.mapToGlobal(QPoint(0,0))
        with patch.object(d,"_drawer_available_geometry",return_value=QRect(0,0,1920,1080)), patch("ap_map_overlay.native_map_dialog.QCursor.pos",return_value=d.mapToGlobal(d.rect().center())):
            d._set_float_hover(True);d.float_filter_btn.setChecked(True);self.app.processEvents()
            self.assertIs(d._drawer_page,d.float_filters);self.assertTrue(d.float_drawer.isVisible())
            self.assertEqual(d.canvas.size(),size)
            self.assertLessEqual(abs(d.canvas.mapToGlobal(QPoint(0,0)).x()-origin.x()),5)
            d._set_float_hover(False);self.app.processEvents()
            self.assertFalse(d.float_drawer.isVisible());self.assertTrue(d.float_filter_btn.isChecked())
            self.assertEqual(d.geometry(),before)
            d._set_float_hover(True);self.app.processEvents()
            self.assertTrue(d.float_drawer.isVisible())
            d._close_drawer_page();self.app.processEvents()
            self.assertEqual(d.geometry(),before);self.assertFalse(d.float_filter_btn.isChecked())

    def test_detail_size_cluster_and_hint_persist_without_progress(self):
        from PyQt6.QtCore import QRect
        d=self.dialog;d.show_floating();self.app.processEvents()
        before=(self.gps.get_snapshot(),self.db.state_version)
        d.resize(440,380);self.app.processEvents()
        compact=d.geometry()
        d._set_float_compact(False);self.app.processEvents()
        self.assertGreater(d.width(),compact.width())
        self.assertGreater(d.height(),compact.height())
        d.resize(min(850,d.screen().availableGeometry().width()),min(620,d.screen().availableGeometry().height()));d.move(40,40);self.app.processEvents()
        detail=d.geometry()
        with patch.object(d,"_drawer_available_geometry",return_value=QRect(0,0,1920,1080)):
            d.float_settings_btn.setChecked(True);self.app.processEvents()
            self.assertTrue(d.float_drawer.isVisible())
            d.float_hint_buttons["brief"].click()
            d.float_hint_seconds.setValue(7)
            self.assertEqual(self.db.nearby_hint_seconds,7)
            d._close_drawer_page();self.app.processEvents()
            self.assertEqual(d.geometry(),detail)
        self.assertFalse(d.canvas.cluster_icons)
        d.float_cluster_btn.click();self.assertTrue(d.canvas.cluster_icons)
        self.assertTrue(load_preferences().cluster_icons)
        d.float_cluster_btn.click();self.assertFalse(load_preferences().cluster_icons)
        d._set_float_compact(True);self.app.processEvents()
        self.assertEqual(d.geometry().size(),compact.size())
        d._set_float_compact(False);self.app.processEvents()
        self.assertEqual(d.geometry().size(),detail.size())
        self.assertEqual((self.gps.get_snapshot(),self.db.state_version),before)

    def test_selected_point_stays_in_compact_map(self):
        d=self.dialog;d.show_floating();self.app.processEvents()
        self.snap.capture_mono=perf_counter();d.refresh_existing(self.snap,self.state())
        self.assertTrue(d.canvas.markers)
        pid=next(iter(d.canvas.markers))
        d._select(pid)
        self.assertTrue(d._float_compact)
        self.assertTrue(d.float_point_box.isVisible())
        self.assertTrue(d.float_point_mark.isEnabled())
        self.assertEqual(d.float_point_mark.text(),d.mark_btn.text())

    def test_uncertain_position_hides_bearing(self):
        d=self.dialog;d.show_floating()
        self.snap.capture_mono=perf_counter()
        d.refresh_existing(self.snap,self.state())
        player=d.canvas.player;markers=dict(d.canvas.markers);center=d.canvas.center;span=d.canvas.span
        self.assertIsNotNone(player);self.assertFalse(d.canvas.player_stale)
        self.snap.capture_mono=perf_counter()-3
        d.refresh_existing(self.snap,self.state());d._refresh_float_motion()
        self.assertEqual(d.canvas.player,player);self.assertTrue(d.canvas.player_stale)
        self.assertEqual(d.canvas.markers,markers);self.assertEqual(d.canvas.center,center)
        self.assertEqual(d.canvas.span,span)
        self.assertFalse(d.canvas.destination_line)
        self.assertIn("위치 확인",d.float_status.text())
        self.snap.window_hwnd=7;self.snap.capture_mono=perf_counter()
        d.refresh_existing(self.snap,self.state())
        self.snap.window_hwnd=8;self.snap.capture_mono=perf_counter()-3
        d._refresh_float_motion()
        self.assertIsNone(d.canvas.player)
        self.assertIn("일시정지",guidance_summary(S(waypoints=[1],completed=False,active_idx=0,paused=True),None,{}))
    def test_discovery_position_does_not_change_route_or_completion(self):
        d=self.dialog;d.show_floating();self.app.processEvents()
        self.snap.capture_mono=perf_counter();d.refresh_existing(self.snap,self.state())
        pid=next(pid for pid in d.canvas.markers if not self.db.is_done(pid))
        point=self.db.poi_by_id[pid]
        self.snap.nearby_hint=S(poi_id=pid);self.snap.capture_mono=perf_counter()
        d.refresh_existing(self.snap,self.state())
        before=self.gps.get_snapshot()
        self.assertTrue(d.float_discovery_btn.isEnabled())
        d.float_discovery_btn.click()
        self.assertEqual(d.canvas.selected_id,pid)
        self.assertEqual(self.gps.get_snapshot(),before)
        self.assertFalse(self.db.is_done(pid))
        self.snap.capture_mono=perf_counter()-3;d.refresh_existing(self.snap,self.state())
        self.assertFalse(d.float_discovery_btn.isEnabled())

    def test_completed_toggle_is_direct_and_does_not_change_progress(self):
        d=self.dialog;d.show_floating();d._set_float_hover(True);self.app.processEvents()
        self.db.update_filters(hide_done=False);d._sync_float_filters(force=True)
        before=self.gps.get_snapshot()
        self.assertTrue(d.float_done_btn.isVisible())
        d.float_done_btn.click()
        self.assertTrue(self.db.get_filter_state()["hide_done"])
        self.assertTrue(d.float_hide_done.isChecked())
        self.assertEqual(d.float_done_btn.text(),"완료 다시 보기")
        d.float_done_btn.click()
        self.assertFalse(self.db.get_filter_state()["hide_done"])
        self.assertEqual(before,self.gps.get_snapshot())

    def test_global_and_fallback_share_one_debounce(self):
        import threading
        from ap_map_overlay.gpu_overlay_controller import D3D11FrameLockedOverlay
        callback=Mock()
        fake=S(_interactive_lock=threading.Lock(),_hotkey_last_mono={},floating_map_request=callback)
        with patch("ap_map_overlay.gpu_overlay_controller.time.perf_counter",side_effect=[10.,10.05,11.]):
            for _ in range(3):D3D11FrameLockedOverlay.request_floating_map(fake)
        self.assertEqual(callback.call_count,2)

    def test_independent_f9_poll_and_native_paths(self):
        from ap_map_overlay.floating_map import FloatingHotkeyPoll
        read=Mock(side_effect=[0,0x8001,0x8000,0,1,0,0x8001,0])
        eligible=Mock(side_effect=[True,True,False])
        request=Mock()
        poll=FloatingHotkeyPoll(read,eligible,request)
        for _ in range(8):poll.poll()
        self.assertEqual(request.call_count,2)
        self.assertEqual(request.call_args.kwargs["source"],"ui_poll:F9")
        poll.read_key=Mock(return_value=0x8000)
        poll.eligible=Mock(return_value=True)
        poll.native();poll.poll()
        self.assertEqual(request.call_count,3)
        self.assertEqual(request.call_args.kwargs["source"],"wm_hotkey:F9")

    def test_repair_z_order_only_when_needed_and_game_focused(self):
        import win32gui as g
        import win32con as c
        from ap_map_overlay.floating_map import keep_above_game
        own,game,overlay=100,200,300
        widget=S(winId=lambda:own)
        engine=S(capture=S(last_hwnd=game,binding_current=lambda:True))
        with patch.object(QApplication,"platformName",return_value="windows"),patch.object(g,"IsWindow",return_value=True),patch.object(g,"GetForegroundWindow",return_value=game) as fg,patch.object(g,"GetWindow",return_value=overlay) as order,patch.object(g,"GetWindowLong",return_value=c.WS_EX_TOPMOST),patch.object(g,"SetWindowPos") as raise_win:
            self.assertTrue(keep_above_game(widget,engine,overlay))
            self.assertEqual(raise_win.call_count,1)
            self.assertTrue(raise_win.call_args.args[-1]&c.SWP_NOACTIVATE)
            order.return_value=0
            self.assertFalse(keep_above_game(widget,engine,overlay))
            fg.return_value=999
            order.return_value=overlay
            self.assertFalse(keep_above_game(widget,engine,overlay))
            self.assertEqual(raise_win.call_count,1)

    def test_privacy_failure_refuses_show(self):
        d=self.dialog
        with patch("ap_map_overlay.native_map_dialog.apply_capture_policy",return_value=False),patch("ap_map_overlay.native_map_dialog.QMessageBox.warning") as warn:
            d.show_floating()
            self.assertFalse(d.isVisible());warn.assert_called_once()

if __name__=="__main__":unittest.main()
