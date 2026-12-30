"""Actual production compact controller, isolated app-owned state only."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from ap_map_overlay import app_meta,control_hub_window as control,workshop_client,ui_text_scale
from ap_map_overlay.capture_visibility import CaptureVisibilityPreference
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay.gps_router import GpsNavigator

class CompactHomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_application_font(cls.app)
    def setUp(self):
        state=Path(self.enterContext(TemporaryDirectory(prefix="compact-home-")))
        self.enterContext(patch.object(app_meta,"state_dir",lambda:state))
        self.enterContext(patch.object(ui_text_scale,"_current",100))
        self.enterContext(patch.object(workshop_client,"_private_access",None))
        self.enterContext(patch.dict(os.environ,{"AP_COMPACT_HOME":"1","AP_DISABLE_UPDATE_CHECK":"1","AP_DISABLE_RELEASE_NOTES":"1","AP_FLOATING_MENU":"0"}))
        self.enterContext(patch("socket.socket",side_effect=AssertionError("network forbidden")))
        self.enterContext(patch.object(control.DesktopGameWindowCapture,"list_candidate_windows",side_effect=AssertionError("capture forbidden")))
        workshop_client.configure_private_access(state/"workshop.json")
        self.db=MapDatabase(state_file=state/"progress.json")
        self.gps=GpsNavigator(self.db,state/"gps.json")
        self.h=control.ControlHubWindow(self.db,None,self.gps,tray_enabled=False,show_startup_notes=False,capture_preference=CaptureVisibilityPreference(state/"visibility.json"))
        for t in (self.h.timer,self.h.startup_check,self.h.startup_notes_timer,self.h._opacity_save,self.h._pick_fg_timer):t.stop()
        self.h.show();self.app.processEvents()
        self.addCleanup(self.h.close)
        self.c=self.h._compact_home
    def shot(self,name):
        output=os.environ.get("COMPACT_QA_OUTPUT")
        if output:
            Path(output).mkdir(parents=True,exist_ok=True)
            self.assertTrue(self.h.grab().save(str(Path(output)/(name+".png"))))
    def test_initial_and_expanded_navigation(self):
        h,c=self.h,self.c
        self.assertTrue(h._compact_active)
        self.assertEqual(h.width(),440)
        self.assertTrue(c.isVisible());self.assertFalse(h._expanded_panel.isVisible())
        self.assertFalse(c.current.isVisible())
        self.assertEqual(len(c.tasks),6)
        before=self.gps.get_snapshot()
        self.shot("compact-empty")
        c.manage.click();self.app.processEvents()
        self.assertTrue(h._expanded_panel.isVisible())
        self.assertTrue(h._advanced_mode)
        self.assertEqual(len(h.page_by_id),9)
        h.compact_home_btn.click();self.app.processEvents()
        self.assertEqual(h.width(),440)
        c.records.click();self.app.processEvents()
        self.assertIs(h.pages.currentWidget(),h.page_by_id["records"])
        h.compact_home_btn.click();c.recover.click();self.app.processEvents()
        self.assertIs(h.pages.currentWidget(),h.page_by_id["connection"])
        self.assertEqual(self.gps.get_snapshot(),before)
    def test_unhandled_native_event_has_integral_result(self):
        # This bypasses raw MSG pointer interpretation, exercising the
        # unhandled-event contract that caused native QtCore AV on Windows.
        self.assertEqual(self.h.nativeEvent(b"offscreen_unhandled",0),(False,0))

    def test_collectible_ring_visible_options_and_persist(self):
        h=self.h
        h.select_page("display")
        for scale in (100,150):
            ui_text_scale.set_text_scale(scale);self.app.processEvents()
            self.assertTrue(h.collectible_ring_btn.isVisible())
            for name,btn in h.collectible_ring_groups.items():
                self.assertTrue(btn.isVisible())
                self.assertGreaterEqual(btn.width(),btn.fontMetrics().horizontalAdvance(btn.text())+8)
        self.assertTrue(self.db.collectible_compass_options.enabled)
        self.assertNotIn("egg",self.db.collectible_compass_options.groups)
        h.collectible_ring_groups["egg"].click()
        self.assertIn("egg",self.db.collectible_compass_options.groups)
        h.collectible_ring_btn.click()
        self.assertFalse(self.db.collectible_compass_options.enabled)
        self.assertTrue(all(not b.isEnabled() for b in h.collectible_ring_groups.values()))
        from ap_map_overlay.collectible_compass import load_options
        self.assertEqual(load_options(self.db.state_file.with_name("collectible_compass.json")),self.db.collectible_compass_options)

    def test_support_log_one_click_no_crops(self):
        from ap_map_overlay import diagnostics
        from PyQt6.QtCore import QPoint, QRect
        h,c=self.h,self.c
        before=self.gps.get_snapshot()
        for scale in (100,150):
            ui_text_scale.set_text_scale(scale);self.app.processEvents()
            self.assertTrue(c.support.isVisible())
            self.assertTrue(c.rect().contains(QRect(c.support.mapTo(c,QPoint()),c.support.size())))
            self.assertGreaterEqual(c.support.width(),c.support.fontMetrics().horizontalAdvance(c.support.text())+4)
        with patch.object(diagnostics,"export_diagnostics_zip",return_value=Path("support.zip")) as export, patch.object(diagnostics,"reveal_zip") as reveal:
            c.support.click();self.app.processEvents()
            export.assert_called_once_with(include_crops=False)
            reveal.assert_called_once_with(Path("support.zip"))
        self.assertEqual(self.gps.get_snapshot(),before)

    def test_route_and_view_state(self):
        h,c=self.h,self.c
        key,count=next(iter(h.daily_quick_choices.values()))
        self.gps.load_preset_route(*key)
        h.refresh();self.app.processEvents()
        self.assertTrue(c.current.isVisible())
        self.assertEqual(h.width(),440)
        self.assertIn("경유지",c.number.text())
        self.assertEqual(c.progress.maximum(),len(self.gps.get_snapshot().waypoints))
        self.assertFalse(c.skip.isEnabled())
        self.shot("compact-active-disconnected")
        route=self.gps.get_snapshot()
        c.pause.click();self.app.processEvents()
        self.assertTrue(self.gps.get_snapshot().paused)
        self.assertFalse(c.pause.isEnabled())
        self.assertEqual(self.gps.get_snapshot().active_idx,route.active_idx)
        c.stop.click();self.app.processEvents()
        self.assertFalse(self.gps.get_snapshot().waypoints)
        self.assertTrue(c.current.isVisible())
        self.assertFalse(c.resume.isEnabled())
        self.shot("compact-recent-disconnected")
        self.assertTrue(any(r.route_id==route.route_id for r in self.gps.get_snapshot().saved_routes))
    def test_real_planner_entry_and_scaling(self):
        h,c=self.h,self.c
        row=c.tasks["shiny"][0]
        before=self.gps.get_snapshot()
        QTest.mouseClick(row,Qt.MouseButton.LeftButton)
        self.app.processEvents()
        builder=h._route_builder
        self.assertIsNotNone(builder)
        self.assertEqual(builder.goal.currentData(),"shiny")
        builder.reject();self.app.processEvents()
        self.assertEqual(self.gps.get_snapshot(),before)
        for percent in (100,125,150,100):
            # 125 is a Windows DPI test target, not an app-scale mode; use 120.
            percent=120 if percent==125 else percent
            ui_text_scale.set_text_scale(percent)
            self.app.processEvents()
            self.assertIs(row,c.tasks["shiny"][0])
            self.assertEqual(h.width(),440 if percent==100 else 500)
            for b in (c.manage,c.library,c.map_btn,c.display,c.recover,c.overlay,c.records,c.saved,c.new):
                self.assertGreaterEqual(b.width(),b.fontMetrics().horizontalAdvance(b.text()),b.text())
            self.assertEqual(c.scroll.horizontalScrollBar().maximum(),0)
            self.shot("compact-scale-"+str(percent))
        self.assertEqual(self.gps.get_snapshot(),before)
