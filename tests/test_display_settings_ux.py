"""Offscreen display settings UX; isolated account state and no game/network."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox
from PyQt6.QtTest import QTest
from ap_map_overlay import app_meta, control_hub_window as control, ui_text_scale, workshop_client
from ap_map_overlay.capture_visibility import CaptureVisibilityPreference
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay.gps_router import GpsNavigator
from ap_map_overlay import gpu_overlay_controller as render
from ap_map_overlay.toast_display import offer_event


class DisplaySettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_application_font(cls.app)

    def setUp(self):
        self.state = Path(self.enterContext(TemporaryDirectory(prefix="display-settings-")))
        self.enterContext(patch.object(app_meta, "state_dir", lambda: self.state))
        self.enterContext(patch.object(ui_text_scale, "_current", 100))
        self.enterContext(patch.object(workshop_client, "_private_access", None))
        self.enterContext(patch.dict(os.environ, {
            "AP_COMPACT_HOME": "0", "AP_DISABLE_UPDATE_CHECK": "1",
            "AP_DISABLE_RELEASE_NOTES": "1", "AP_FLOATING_MENU": "0",
        }))
        self.enterContext(patch("socket.socket", side_effect=AssertionError("network forbidden")))
        self.enterContext(patch.object(control.DesktopGameWindowCapture, "list_candidate_windows",
                                       side_effect=AssertionError("capture forbidden")))
        self.enterContext(patch.object(control.DesktopGameWindowCapture, "capture_foreground_candidate",
                                       side_effect=AssertionError("capture forbidden")))
        workshop_client.configure_private_access(self.state / "workshop.json")
        self.db = MapDatabase(state_file=self.state / "progress.json")
        self.gps = GpsNavigator(self.db, self.state / "gps.json")
        self.hub = control.ControlHubWindow(
            self.db, None, self.gps, tray_enabled=False, show_startup_notes=False,
            capture_preference=CaptureVisibilityPreference(self.state / "visibility.json"))
        self.addCleanup(self.hub.close)
        for t in (self.hub.timer, self.hub.startup_check, self.hub.startup_notes_timer,
                  self.hub._opacity_save, self.hub._pick_fg_timer):
            t.stop()
        self.hub.resize(1000, 660)
        self.hub.show()
        self.hub.select_page("display")
        self.app.processEvents()
        # The offscreen plugin can report a tiny artificial screen. Exercise
        # the same requested logical product size after initial placement.
        self.hub.resize(1000, 660)
        self.app.processEvents()
        self.page = self.hub.page_by_id["display"]

    def click(self, button):
        self.page.ensureWidgetVisible(button)
        self.app.processEvents()
        self.assertTrue(button.isVisible() and button.isEnabled(), button.accessibleName())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.app.processEvents()

    def shot(self, name):
        out = os.environ.get("ORCH_DISPLAY_QA")
        if out:
            target = Path(out)
            target.mkdir(parents=True, exist_ok=True)
            self.assertTrue(self.page.widget().grab().save(str(target / (name + ".png"))))
            self.assertTrue(self.hub.grab().save(str(target / (name + "-viewport.png"))))

    def test_presets_custom_dependency_and_persistence(self):
        h, db = self.hub, self.db
        fields = control.DISPLAY_PRESETS["all"][1]
        before = db.get_filter_state()
        gps = self.gps.get_snapshot()
        records = dict(db.done_map)
        self.assertEqual(db.toast_display_mode, "brief")
        self.assertEqual({k:before[k] for k in fields},control.DISPLAY_PRESETS["rare"][1])
        self.assertEqual(set(h.display_option_rows), set(fields))
        for key, (_, flags, _) in control.DISPLAY_PRESETS.items():
            self.click(h.display_preset_buttons[key])
            self.assertEqual({k: db.get_filter_state()[k] for k in flags}, flags)
            self.assertEqual([k for k,b in h.display_preset_buttons.items() if b.isChecked()], [key])
            self.assertTrue(all(b.isEnabled() for b in h.display_preset_buttons.values()))
            self.assertEqual({k:v for k,v in db.get_filter_state().items() if k not in fields},
                             {k:v for k,v in before.items() if k not in fields})
            self.assertEqual(gps, self.gps.get_snapshot())
            self.assertEqual(records, db.done_map)
            # Reapplying active preset does not deselect or change other state.
            self.click(h.display_preset_buttons[key])
            self.assertTrue(h.display_preset_buttons[key].isChecked())

        self.click(h.display_preset_buttons["all"])
        for parent, child in (("overlay_bigmap_enabled", "show_routes"),
                              ("overlay_minimap_gps_enabled", "minimap_lane_enabled"),
                              ("star_compass_enabled", "special_kibo_radar_enabled")):
            self.click(h.switches[parent])
            self.assertTrue(h.switches[child].isChecked())
            self.assertFalse(h.switches[child].isEnabled())
            self.assertTrue(db.get_filter_state()[child])
            self.assertIn("표시 대기", h.display_option_descriptions[child][0].text())
            self.assertFalse(any(b.isChecked() for b in h.display_preset_buttons.values()))
            self.click(h.switches[parent])
            self.assertTrue(h.switches[child].isEnabled())
            self.assertTrue(h.switches[child].isChecked())

        from ap_map_overlay.feature_modules import is_enabled
        if is_enabled("free_follow_compass"):
            h.set_option("gps_follow_mode","free")
            self.assertFalse(h.switches["minimap_lane_enabled"].isEnabled())
            self.assertTrue(db.minimap_lane_enabled)
            h.set_option("gps_follow_mode","strict")
            self.assertTrue(h.switches["minimap_lane_enabled"].isEnabled())
        h.set_option("overlay_enabled", False)
        self.assertTrue(h.display_overlay_hint.isVisible())
        self.assertTrue(db.minimap_lane_enabled)
        h.set_option("overlay_enabled", True)
        self.assertFalse(h.display_overlay_hint.isVisible())
        self.click(h.switches["minimap_lane_enabled"])
        self.assertFalse(db.minimap_lane_enabled)
        self.assertFalse(h.lane_opacity_slider.isEnabled())
        self.assertFalse(any(b.isChecked() for b in h.display_preset_buttons.values()))
        reopened = MapDatabase(state_file=self.state / "progress.json")
        self.assertFalse(reopened.minimap_lane_enabled)
        self.assertTrue(reopened.overlay_minimap_gps_enabled)
        self.assertEqual(reopened.done_map, records)
        self.assertEqual(self.gps.get_snapshot(), gps)

    def test_toast_choices_real_widgets_off_and_restore(self):
        h, db = self.hub, self.db
        before = db.get_filter_state()
        records = dict(db.done_map)
        gps = self.gps.get_snapshot()
        if not db.nearby_hint_enabled:
            self.click(h.nearby_hint_btn)
        self.assertTrue(db.nearby_hint_enabled)
        expected_cards = {"brief": 1, "detail": 1, "off": 0}
        for mode in ("detail","off","brief"):
            self.click(h.toast_display_buttons[mode])
            self.assertEqual(db.toast_display_mode, mode)
            self.assertEqual([k for k,b in h.toast_display_buttons.items() if b.isChecked()], [mode])
            self.assertIs(h.toast_examples.currentWidget(), h.toast_example_pages[mode])
            self.assertTrue(self.page.viewport().rect().contains(
                h.toast_example_frame.rect().translated(h.toast_example_frame.mapTo(self.page.viewport(), h.toast_example_frame.rect().topLeft()))))
            cards = h.toast_example_pages[mode].findChildren(QLabel,"toastExampleCard")
            self.assertEqual(len(cards), expected_cards[mode])
            for card in cards:
                self.assertFalse(card.pixmap().isNull())
            self.assertEqual(h.nearby_hint_btn.isEnabled(), mode != "off")
            self.assertTrue(h.nearby_hint_btn.isChecked() and db.nearby_hint_enabled)
            self.assertEqual(db.get_filter_state(), before)
            self.assertEqual(records, db.done_map)
            self.assertEqual(gps, self.gps.get_snapshot())
            self.assertEqual(MapDatabase(state_file=self.state / "progress.json").toast_display_mode, mode)
            self.shot("toast-" + mode)
        # Same setter used by in-game quick menu.
        h.set_toast_display_mode("off")
        self.assertTrue(h.toast_display_buttons["off"].isChecked())
        with patch.object(db, "set_toast_display_mode", side_effect=OSError("test save failure")), \
             patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok):
            self.click(h.toast_display_buttons["detail"])
        self.assertTrue(h.toast_display_buttons["off"].isChecked())
        self.assertEqual(db.toast_display_mode,"off")

    def test_layout_keyboard_and_scale(self):
        h = self.hub
        self.click(h.display_preset_buttons["all"])
        for percent in (100,120,150,100):
            ui_text_scale.apply_window(h, percent)
            self.app.processEvents()
            for advanced in (False, True):
                h.mode_select.setCurrentIndex(int(advanced))
                h.select_page("display")
                self.app.processEvents()
                self.assertEqual(self.page.horizontalScrollBar().maximum(), 0)
                for key,row in h.display_option_rows.items():
                    self.assertTrue(row.isVisible())
                    self.assertTrue(row.rect().contains(h.switches[key].geometry()),key)
                    for text in row.findChildren(QLabel):
                        if text.text():
                            if text.wordWrap():
                                self.assertGreaterEqual(text.height()+1, text.heightForWidth(text.width()), text.text())
                            else:
                                self.assertGreaterEqual(text.width(), text.fontMetrics().horizontalAdvance(text.text()), text.text())
                for btn in (*h.display_preset_buttons.values(), *h.toast_display_buttons.values()):
                    self.assertTrue(btn.isVisible())
                    self.assertGreaterEqual(btn.width()-14, max(btn.fontMetrics().horizontalAdvance(x) for x in btn.text().splitlines()),btn.text())
                    self.assertGreaterEqual(btn.height()-8, btn.fontMetrics().lineSpacing()*len(btn.text().splitlines()),btn.text())
                self.page.verticalScrollBar().setValue(0)
                self.shot("scale-"+str(percent)+("-advanced" if advanced else "-simple"))
        btn = h.display_preset_buttons["route"]
        self.page.ensureWidgetVisible(btn)
        btn.setFocus()
        self.app.processEvents()
        self.assertTrue(btn.hasFocus())
        QTest.keyClick(btn, Qt.Key.Key_Space)
        self.assertTrue(btn.isChecked())
        self.assertFalse(self.db.overlay_bigmap_enabled)
        print("DPR", h.devicePixelRatioF(), "logical page", self.page.width(), self.page.height())


class ActualToastRendererTest(unittest.TestCase):
    def test_actual_selection_and_card_contract(self):
        # The real renderer gets selected events and semantic fields. It does
        # not always expand generic messages in detail; nearby candidate slots
        # reduce the ordinary cards to one. Use no GPU engine or actual DB.
        events = (
            dict(kind="gps_step",title="next",created_mono=10.),
            dict(kind="auto_done",title="chest",item_name="chest",distance_m=12.,created_mono=10.),
        )
        fields = []
        def sprite(baker, lines, kind, metrics, **kwargs):
            fields.append((kind,lines,kwargs["semantic"]))
            return (0.,0.,1.,1.,160,44)
        db = SimpleNamespace(toast_display_mode="brief", nearby_hint_enabled=False, poi_by_id={})
        host = SimpleNamespace(db=db,_alert_card_sprite=sprite,_nearby_latch=SimpleNamespace(state=None))
        snap = SimpleNamespace(recent_toasts=events,mode="overworld")
        for mode,count in (("brief",1),("detail",2),("off",0)):
            db.toast_display_mode=mode
            fields.clear()
            rows=[]
            with patch.object(render.time,"time",return_value=11.),patch.object(render.time,"perf_counter",return_value=11.):
                selected = render.D3D11FrameLockedOverlay._visible_toasts(host,snap)
                render.D3D11FrameLockedOverlay._append_toast_instances(host,None,selected,1920.,1080.,1.,rows)
            self.assertEqual(len(rows),count)
            if mode != "off":
                semantic = next(f[2] for f in fields if f[0]=="auto_done")
                self.assertEqual(semantic[4], "12m" if mode=="detail" else "")
            if mode=="detail":
                self.assertEqual(len(next(f[1] for f in fields if f[0]=="gps_step")),1)
        db.toast_display_mode="detail"
        host._nearby_latch.state=object()
        with patch.object(render.time,"time",return_value=11.),patch.object(render.time,"perf_counter",return_value=11.):
            rows=[]
            selected=render.D3D11FrameLockedOverlay._visible_toasts(host,snap)
            render.D3D11FrameLockedOverlay._append_toast_instances(host,None,selected,1920.,1080.,1.,rows)
        self.assertEqual(len(rows),1)
        self.assertEqual(len(offer_event(events[:1],events[1],"detail",mono_now=11.,wall_now=11.,ttl=4.5)),1)


if __name__ == "__main__":
    unittest.main()
