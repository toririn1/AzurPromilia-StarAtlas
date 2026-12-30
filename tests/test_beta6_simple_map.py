"""Beta6 offscreen UX checks, real widgets and synthetic state only."""
import os
from pathlib import Path
from time import perf_counter
from unittest import TestCase
from unittest.mock import patch
from PyQt6.QtCore import Qt,QRect,QPointF
from PyQt6.QtTest import QTest
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay import ui_text_scale
from ap_map_overlay.floating_map import load_preferences
import test_floating_map as fixture

class SimpleMapTests(TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.FloatingMapTests.setUpClass.__func__(cls)
        install_application_font(cls.app)
    def setUp(self):
        fixture.FloatingMapTests.setUp(self)
        self.snap.window_hwnd=7
        ui_text_scale.set_text_scale(int(os.environ.get("FEEDBACK_SCALE","100")))
    state=fixture.FloatingMapTests.state
    def click(self,w):
        self.assertTrue(w.isVisible() and w.isEnabled(),w.text())
        QTest.mouseClick(w,Qt.MouseButton.LeftButton);self.app.processEvents()
    def shot(self,name):
        root=os.environ.get("FEEDBACK_SCREEN_DIR")
        if root:
            p=Path(root);p.mkdir(parents=True,exist_ok=True)
            self.app.processEvents()
            self.assertTrue(self.dialog.grab().save(str(p/(name+".png"))))
    def contained(self,w):
        d=self.dialog
        self.assertTrue(w.isVisible())
        self.assertTrue(d.float_menu.rect().contains(QRect(w.mapTo(d.float_menu,w.rect().topLeft()),w.size())),w.objectName()+" "+getattr(w,"text",lambda:"")())
        if hasattr(w,"text") and w.text():
            self.assertGreaterEqual(w.width(),w.fontMetrics().horizontalAdvance(w.text())+4,w.text())
    def start(self):
        d=self.dialog;d.show_floating();self.app.processEvents()
        d.resize(380,300);self.app.processEvents()
        self.snap.capture_mono=perf_counter();d.refresh_existing(self.snap,self.state())
        return d
    def test_compact_direct_actions_and_settings(self):
        d=self.start();gps=self.gps.get_snapshot();done=dict(self.db.done_map)
        self.db.update_filters(hide_done=False);d._sync_float_filters(force=True)
        with patch("ap_map_overlay.native_map_dialog.QCursor.pos",return_value=d.mapToGlobal(d.rect().center())):
            d._set_float_hover(True);self.app.processEvents()
            geom=d.canvas.geometry()
            for w in d.float_controls:self.contained(w)
            self.assertFalse(d.float_rate.isVisible());self.assertFalse(d.float_opacity.isVisible())
            self.assertFalse(d.float_bulk_controls.isVisible())
            self.assertFalse(d._motion_timer.isActive())
            self.assertTrue(d.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
            self.shot("compact-minimum")
            self.click(d.float_follow);self.assertFalse(d.float_follow.isChecked())
            d.canvas.center=QPointF(0,0)
            self.snap.capture_mono=perf_counter();self.click(d.float_recenter)
            self.assertEqual(d.canvas.player,QPointF(*self.pos[1:]))
            self.assertFalse(d.float_follow.isChecked())
            self.assertNotEqual(d.canvas.center,QPointF(0,0))
            self.click(d.float_marker_btn);self.assertTrue(d.icon_btn.isChecked());self.assertTrue(load_preferences().icons)
            self.assertEqual(d.float_marker_btn.text(),"아이콘 → 점")
            self.click(d.float_done_btn);self.assertTrue(self.db.get_filter_state()["hide_done"]);self.assertEqual(self.db.done_map,done)
            self.click(d.float_done_btn)
            self.click(d.float_settings_btn)
            self.assertTrue(d.float_settings.isVisible())
            self.assertFalse(d.float_recenter.isVisible())
            self.assertEqual(d.float_rate.currentText(),"기본 (4회/초)")
            self.assertTrue(d.float_opacity.isVisible())
            for w in (d.float_rate,d.float_opacity,d.float_zoom_in,d.float_zoom_out,d.float_compact_btn,d.float_lock_btn):self.contained(w)
            self.shot("settings-minimum")
            d.float_rate.setCurrentIndex(d.float_rate.findData(30));self.assertTrue(d._motion_timer.isActive());self.assertEqual(d._motion_timer.interval(),33)
            d.float_rate.setCurrentIndex(d.float_rate.findData(4));self.assertFalse(d._motion_timer.isActive())
            d.float_opacity.setCurrentIndex(d.float_opacity.findData(70))
            self.click(d.float_settings_btn)
            self.click(d.float_filter_btn);self.assertTrue(d.float_bulk_controls.isVisible());self.assertFalse(d.float_follow.isVisible())
            self.assertEqual(d.float_filter_btn.text(),"‹ 지도")
            self.db.update_filters(auto_verify_astraxiom=False);d._sync_float_filters(force=True)
            melody=d.float_auto_checks["auto_verify_astraxiom"]
            self.contained(melody)
            self.click(melody);self.assertTrue(self.db.get_filter_state()["auto_verify_astraxiom"])
            self.click(melody);self.assertFalse(self.db.get_filter_state()["auto_verify_astraxiom"])
            self.shot("filters-minimum")
            self.click(d.float_settings_btn)
            self.assertFalse(d.float_filter_btn.isChecked());self.assertFalse(d.float_bulk_controls.isVisible())
            self.click(d.float_settings_btn);self.assertFalse(d.float_settings.isVisible())
            self.assertEqual(d.canvas.geometry(),geom)
            self.snap.player_known=False
            d.refresh_existing(self.snap,self.state());self.assertFalse(d.float_recenter.isEnabled());self.assertTrue(d.canvas.player_stale)
            self.assertEqual(self.gps.get_snapshot(),gps);self.assertEqual(self.db.done_map,done)
    def test_expand_collapse_hide_and_nearby_label(self):
        d=self.start();before=self.gps.get_snapshot()
        with patch("ap_map_overlay.native_map_dialog.QCursor.pos",return_value=d.mapToGlobal(d.rect().center())):
            d._set_float_hover(True);self.app.processEvents()
            self.click(d.float_settings_btn);self.click(d.float_compact_btn)
            self.assertFalse(d._float_compact);self.assertTrue(d.mode_controls.isVisible());self.assertEqual(d.near_btn.text(),"주변 지점 목록")
            self.shot("expanded")
            self.click(d.float_settings_btn);self.click(d.float_compact_btn);self.assertTrue(d._float_compact)
            d._set_float_hover(True);self.click(d.float_settings_btn)
            d.hide_floating();self.assertFalse(d.float_settings_btn.isChecked())
            d.show_floating();self.app.processEvents();d._set_float_hover(True);self.app.processEvents()
            self.assertFalse(d.float_settings.isVisible());self.assertTrue(d.float_recenter.isVisible())
            self.assertTrue(d.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
            self.assertEqual(self.gps.get_snapshot(),before)
