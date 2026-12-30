"""Offscreen-only main hub task navigation, isolated state and no capture/network."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AP_DISABLE_UPDATE_CHECK"] = "1"
os.environ["AP_DISABLE_RELEASE_NOTES"] = "1"
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontInfo
from ap_map_overlay import app_meta, control_hub_window as control, workshop_client
from ap_map_overlay.capture_visibility import CaptureVisibilityPreference
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay.gps_router import GpsNavigator

class TaskFirstHubTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["hub-test"])
        install_application_font(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def test_task_pages_access_and_visibility(self):
        with tempfile.TemporaryDirectory(prefix="hub-task-") as tmp:
            scratch=Path(tmp)
            state=scratch/"state"
            state.mkdir()
            pref=CaptureVisibilityPreference(state/"capture_visibility.json")
            with patch.object(app_meta,"state_dir",lambda:state), patch.object(control.DesktopGameWindowCapture,"list_candidate_windows",side_effect=AssertionError("capture not allowed")), patch.object(control.DesktopGameWindowCapture,"capture_foreground_candidate",side_effect=AssertionError("capture not allowed")), patch("socket.socket",side_effect=AssertionError("network forbidden")):
                workshop_client.configure_private_access(state/"workshop_access.json")
                db=MapDatabase(state_file=state/"progress.json")
                db.auto_check_update=False
                gps=GpsNavigator(db,state/"gps.json")
                hub=control.ControlHubWindow(db,None,gps,tray_enabled=False,show_startup_notes=False,capture_preference=pref)
                for t in (hub.timer,hub.startup_check,hub.startup_notes_timer,hub._opacity_save,hub._pick_fg_timer):
                    t.stop()
                try:
                    hub.resize(1000,660)
                    hub.show()
                    self.app.processEvents()
                    before=(db.state_version,gps.get_snapshot().gps_version,pref.selected_mode)
                    sections=list(control.TASK_SECTIONS)
                    self.assertEqual(len(hub.nav_by_id),5)
                    self.assertEqual(len(hub.page_by_id),9)
                    self.assertEqual(hub.pages.currentWidget(),hub.page_by_id["routes"])
                    self.assertTrue(hub.ai_route_direct_button.isVisible())
                    self.assertTrue(hub.daily_quick_btn.isVisible())
                    self.assertTrue(hub.catalog_button.isVisible())
                    self.assertTrue(hub.preset_area.isVisible())
                    self.assertFalse(hub.preset_pages.isVisible())
                    self.assertTrue(hub.home_connection_btn.isVisible())
                    hub.home_connection_btn.click()
                    self.assertEqual(hub.pages.currentWidget(),hub.page_by_id["connection"])
                    hub.select_page("routes")
                    # Default Simple mode uses a different navigation map.
                    self.assertFalse(hub._advanced_mode)
                    self.assertTrue(hub.simple_nav_by_id["start"].isChecked())
                    self.assertTrue(hub.alert_drag_btn.isVisible())
                    self.assertFalse(hub.toast_advanced_controls.isVisible())
                    hub.mode_select.setCurrentIndex(1)
                    self.assertTrue(hub._advanced_mode)
                    output=os.environ.get("HUB_QA_OUTPUT")
                    if output: Path(output).mkdir(parents=True,exist_ok=True)
                    report=[]
                    for section,title,subpages in sections:
                        hub.nav_by_id[section].click()
                        self.app.processEvents()
                        self.assertEqual(hub.pages.currentWidget(),hub.page_by_id[subpages[0][0]])
                        for page,title in subpages:
                            if len(subpages)>1:
                                self.assertTrue(hub.subnav_by_id[page].isVisible())
                                hub.subnav_by_id[page].click()
                            self.app.processEvents()
                            self.assertEqual(hub.pages.currentWidget(),hub.page_by_id[page])
                            self.assertTrue(hub.nav_by_id[section].isChecked())
                            self.assertEqual(sum(b.isChecked() for b in hub.nav_by_id.values()),1)
                            current=hub.pages.currentWidget()
                            self.assertTrue(current.isVisible())
                            # Actual screen geometry is device independent. Record clipping for review.
                            clipped=[]
                            for w in current.findChildren(QWidget):
                                if not w.isVisible() or not w.parentWidget():continue
                                if not w.parentWidget().rect().contains(w.geometry()):
                                    clipped.append(w.accessibleName() or getattr(w,"text",lambda:"")())
                            report.append({"page":page,"page_size":[current.width(),current.height()],"clipped":clipped})
                            if output:
                                shot=hub.grab()
                                self.assertTrue(shot.save(str(Path(output)/f"{page}.png")))
                    self.assertEqual(before,(db.state_version,gps.get_snapshot().gps_version,pref.selected_mode))
                    hub.select_page("connection")
                    self.assertTrue(hub.capture_mode.isVisible())
                    self.assertTrue(hub.capture_visibility_select.isVisible())
                    hub.select_page("profiles")
                    self.assertTrue(hub.profile_select.isVisible())
                    self.assertFalse(hub.capture_mode.isVisible())
                    hub.select_page("diagnostics")
                    self.assertTrue(hub.export_btn.isVisible())
                    self.assertFalse(hub.switches["auto_check_update"].isVisible())
                    # Real launcher builds hub with None, then binds the engine.
                    from types import SimpleNamespace
                    from PyQt6.QtWidgets import QMessageBox, QFileDialog
                    from ap_map_overlay.camera_diagnostic import CameraDiagnostic
                    import numpy as np
                    start_diag, save_diag=hub._camera_diag_buttons
                    self.assertFalse(start_diag.isEnabled())
                    self.assertFalse(save_diag.isEnabled())
                    diag=CameraDiagnostic(clock=lambda:100.)
                    hub.bind_engine(SimpleNamespace(camera_diagnostic=diag,get_snapshot=lambda:None))
                    self.assertTrue(start_diag.isEnabled() and save_diag.isEnabled())
                    self.assertFalse(diag.armed)
                    with patch.object(QMessageBox,"information",return_value=QMessageBox.StandardButton.Ok):
                        start_diag.click()
                    self.assertTrue(diag.armed)
                    self.assertTrue(diag.observe(disk=np.full((246,246,3),123,np.uint8),frame_id=1,capture_mono=100.,
                                    actor_deg=42.,sector_deg=None,filtered_deg=42.,center=(123.,123.),unit=1.,
                                    viewport_size=(1920,1080),source_size=(246,246),confidence=.5))
                    zip_path=scratch/"camera-test.zip"
                    with patch.object(QFileDialog,"getSaveFileName",return_value=(str(zip_path),"")), patch.object(QMessageBox,"information",return_value=QMessageBox.StandardButton.Ok):
                        save_diag.click()
                    self.assertTrue(zip_path.is_file())
                    self.assertFalse(diag.armed)
                    hub.bind_engine(None)
                    self.assertFalse(start_diag.isEnabled() or save_diag.isEnabled())
                    hub.select_page("about")
                    self.assertTrue(hub.switches["auto_check_update"].isVisible())
                    self.assertTrue(hub.workshop_access_select.isVisible())
                    self.assertFalse(hub.export_btn.isVisible())
                    # Exercise real existing handlers against scratch state only.
                    hub.select_page("routes")
                    self.assertFalse(hub.preset_pages.isVisible())
                    self.assertEqual(before,(db.state_version,gps.get_snapshot().gps_version,pref.selected_mode))
                    # Real independent modeless windows, single instance per task.
                    selected = hub.preset_area.currentData()
                    hub.ai_route_direct_button.click()
                    builder=hub._route_builder
                    self.assertIsNotNone(builder)
                    self.assertEqual(builder.region.currentData(),selected)
                    self.assertIsNone(builder.parent())
                    self.assertEqual(builder.windowModality(),Qt.WindowModality.NonModal)
                    self.assertIs(hub.open_ai_route_direct(),builder)
                    hub.catalog_button.click()
                    catalog=hub._route_catalog_dialog
                    self.assertIsNotNone(catalog)
                    self.assertIsNone(catalog.parent())
                    self.assertIs(hub.open_public_route_catalog(),catalog)
                    self.assertTrue(hub.isEnabled())
                    builder.reject();catalog.reject()
                    self.app.processEvents()
                    self.assertIsNone(hub._route_builder)
                    self.assertIsNone(hub._route_catalog_dialog)
                    self.assertEqual(before,(db.state_version,gps.get_snapshot().gps_version,pref.selected_mode))
                    # A region change does not load GPS or change account settings.
                    original_index=hub.preset_area.currentIndex()
                    for idx in range(hub.preset_area.count()):
                        hub.preset_area.setCurrentIndex(idx)
                        choice=hub.daily_quick_choices.get(hub.preset_area.currentData())
                        self.assertEqual(hub.daily_quick_btn.isEnabled(),bool(choice))
                    hub.preset_area.setCurrentIndex(original_index)
                    self.assertEqual(before,(db.state_version,gps.get_snapshot().gps_version,pref.selected_mode))
                    self.assertTrue(hub.daily_quick_btn.isEnabled())
                    daily_key,count=hub.daily_quick_choices[hub.preset_area.currentData()]
                    from PyQt6.QtWidgets import QDialog
                    from ap_map_overlay.daily_preview_dialog import DailyPreviewDialog
                    with patch.object(DailyPreviewDialog,"exec",return_value=QDialog.DialogCode.Accepted):hub.daily_quick_btn.click()
                    self.app.processEvents()
                    self.assertEqual(len(gps.get_snapshot().waypoints),count)
                    self.assertGreater(count,1)
                    self.assertEqual(gps.get_snapshot().active_idx,0)
                    hub.preset_expand_btn.click()
                    self.app.processEvents()
                    self.assertTrue(hub.preset_pages.isVisible())
                    self.assertFalse(hub.preset_buttons[daily_key].isVisible())
                    hub._legacy_preset_toggles[hub.preset_area.currentData()].click()
                    self.app.processEvents()
                    self.assertTrue(hub.preset_buttons[daily_key].isVisible())
                    self.assertLess(hub.current_route.mapTo(hub,hub.current_route.rect().topLeft()).y(),
                                    hub.preset_pages.mapTo(hub,hub.preset_pages.rect().topLeft()).y())
                    if output:self.assertTrue(hub.grab().save(str(Path(output)/"routes-expanded.png")))
                    non_daily=next(k for k in hub.preset_buttons
                                   if k[0]==hub.preset_area.currentData() and k!=daily_key)
                    self.assertTrue(hub.preset_buttons[non_daily].isVisible())
                    hub.preset_buttons[non_daily].click()
                    self.app.processEvents()
                    self.assertGreater(len(gps.get_snapshot().waypoints),1)
                    hub.preset_expand_btn.click()
                    self.assertFalse(hub.preset_pages.isVisible())
                    hub.restart.click()
                    self.assertEqual(gps.get_snapshot().active_idx, 0)
                    hub.select_page("connection")
                    idx=hub.capture_visibility_select.findData("moonlight")
                    hub.capture_visibility_select.setCurrentIndex(idx)
                    hub.capture_visibility_select.activated[int].emit(idx)
                    self.assertEqual(pref.selected_mode,"moonlight")
                    self.assertTrue(pref.restart_required)
                    hub.select_page("layers")
                    old=db.get_filter_state()["hide_done"]
                    hub.switches["hide_done"].click()
                    self.assertNotEqual(db.get_filter_state()["hide_done"],old)
                    # All practical display switches are visible together in novice mode.
                    hub.mode_select.setCurrentIndex(0)
                    hub.select_page("display")
                    self.app.processEvents()
                    fields=control.DISPLAY_PRESETS["all"][1]
                    self.assertTrue(all(hub.switches[k].isVisible() for k in fields))
                    self.assertTrue(hub.display_preset_buttons["all"].isVisible())
                    self.assertTrue(hub.display_preset_buttons["rare"].isVisible())
                    before_settings=db.get_filter_state()
                    before_gps=gps.get_snapshot()
                    before_progress=dict(db.done_map)
                    hub.apply_display_preset("all")
                    after_settings=db.get_filter_state()
                    self.assertTrue(all(after_settings[k] for k in fields))
                    self.assertEqual({k:v for k,v in before_settings.items() if k not in fields},
                                     {k:v for k,v in after_settings.items() if k not in fields})
                    self.assertEqual(before_gps,gps.get_snapshot())
                    self.assertEqual(before_progress,db.done_map)
                    hub.switches["special_kibo_radar_enabled"].click()
                    self.assertFalse(db.special_kibo_radar_enabled)
                    self.assertTrue(db.show_routes)
                    self.assertTrue(db.overlay_minimap_gps_enabled)
                    hub.mode_select.setCurrentIndex(1)
                    self.app.processEvents()
                    self.assertTrue(hub.display_preset_buttons["rare"].isVisible())
                    self.assertFalse(db.special_kibo_radar_enabled)
                    if output:
                        (Path(output)/"report.json").write_text(json.dumps({"dpr":hub.devicePixelRatioF(),"font":QFontInfo(hub.font()).family(),"pages":report},ensure_ascii=False,indent=2),encoding="utf8")
                finally:
                    hub.close()
                    hub.deleteLater()
                    self.app.processEvents()

if __name__=="__main__":
    unittest.main()
