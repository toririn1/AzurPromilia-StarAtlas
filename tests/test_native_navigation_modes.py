"""Guarded app-owned Qt navigation regression. No game, capture or network."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication, QDialog, QScrollArea, QMessageBox, QInputDialog, QComboBox
from ap_map_overlay import app_meta, control_hub_window as control, route_catalog as rc
from ap_map_overlay import public_route_catalog_dialog as catalog
from ap_map_overlay import route_catalog_bookmarks as bookmarks
from ap_map_overlay import workshop_client
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay.capture_visibility import CaptureVisibilityPreference


def write_catalog(root):
    def route(source):
        return {"schema":rc.SCHEMA,"source":source,"route_id":source,"version":"1",
                "name":source,"region":100000,"coord_frame":rc.NATIVE,
                "provenance":{"url":("local://staratlas/easy-route" if source=="local-route-draft" else "https://example.invalid/route"),"revision":"1",
                              "retrieved_at":"2026-12-28T00:00:00Z","author":"fixture","rights":"unknown"},
                "strokes":[{"id":"a","closed":False,"points":[[300,300],[310,310]]}]}
    index,payload=rc.build_index([route("local-route-draft"),route("promilia-guide")])
    (root/"routes").mkdir(parents=True)
    (root/"index.json").write_text(json.dumps(index),encoding="utf-8")
    for key,raw in payload.items():(root/"routes"/(key+".json")).write_bytes(raw)
    return root/"index.json"


class NativeNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["test-native-nav"])
        cls.app.setQuitOnLastWindowClosed(False)
        install_application_font(cls.app)

    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="native-nav-")))
        state=self.root/"state";state.mkdir()
        for module in (app_meta,catalog,bookmarks):
            self.enterContext(patch.object(module,"state_dir",lambda:state))
        self.enterContext(patch.dict(os.environ,{"AP_DISABLE_UPDATE_CHECK":"1","AP_DISABLE_RELEASE_NOTES":"1"}))
        self.enterContext(patch("socket.socket",side_effect=AssertionError("network forbidden")))
        self.enterContext(patch.object(control.DesktopGameWindowCapture,"list_candidate_windows",side_effect=AssertionError("capture forbidden")))
        self.enterContext(patch.object(control.DesktopGameWindowCapture,"capture_foreground_candidate",side_effect=AssertionError("capture forbidden")))
        self.enterContext(patch.object(workshop_client,"_private_access",None))
        workshop_client.configure_private_access(state/"workshop.json")
        self.db=MapDatabase(state_file=state/"progress.json")
        self.gps=GpsNavigator(self.db,state/"gps.json")
        self.hub=control.ControlHubWindow(self.db,None,self.gps,tray_enabled=False,show_startup_notes=False,
                    capture_preference=CaptureVisibilityPreference(state/"visibility.json"))
        for timer in (self.hub.timer,self.hub.startup_check,self.hub.startup_notes_timer,self.hub._opacity_save,self.hub._pick_fg_timer):
            timer.stop()
        self.hub.show();self.app.processEvents()
        self.addCleanup(self.hub.close)

    def state(self):return self.db.state_version,self.gps.get_snapshot()
    def visible(self,nav):return [k for k,b in nav.items() if b.isVisible()]
    def test_floating_hotkey_reuses_map_and_debounces(self):
        h=self.hub
        before=self.state()
        with patch("ap_map_overlay.control_hub_window.monotonic",side_effect=[10.,10.1,11.,12.]):
            h.floating_map_requested.emit();self.app.processEvents()
            d=h._native_map_dialog
            self.assertIsNotNone(d);self.assertTrue(d.isVisible());self.assertTrue(d._floating)
            h.floating_map_requested.emit();self.app.processEvents()
            self.assertTrue(d.isVisible())
            h.floating_map_requested.emit();self.app.processEvents()
            self.assertFalse(d.isVisible())
            h.floating_map_requested.emit();self.app.processEvents()
            self.assertIs(h._native_map_dialog,d);self.assertTrue(d.isVisible())
        h.open_native_map();self.app.processEvents()
        self.assertIs(h._native_map_dialog,d);self.assertFalse(d._floating)
        self.assertEqual(self.state(),before)
        d.close()

    def test_actual_mode_navigation(self):
        h=self.hub;before=self.state()
        for w,height in ((1000,660),(920,600)):
            h.resize(w,height)
            h.mode_select.setCurrentIndex(0);self.app.processEvents()
            self.assertEqual(self.visible(h.simple_nav_by_id),["start","view","records","help"])
            self.assertEqual(self.visible(h.nav_by_id),[])
            self.assertTrue(h.online_workshop_link.isVisible())
            self.assertTrue(h.global_connect_btn.isVisible())
            for section,_,pages in control.SIMPLE_TASK_SECTIONS:
                h.simple_nav_by_id[section].click()
                self.assertTrue(h.simple_nav_by_id[section].isChecked())
                for page,_ in pages:
                    if len(pages)>1:
                        self.assertTrue(h.subnav_by_id[page].isVisible())
                        h.subnav_by_id[page].click()
                    self.app.processEvents()
                    panel=h.pages.currentWidget()
                    self.assertIs(panel,h.page_by_id[page])
                    self.assertIsInstance(panel,QScrollArea)
                    self.assertEqual(panel.horizontalScrollBar().maximum(),0)
            h.mode_select.setCurrentIndex(1);self.app.processEvents()
            self.assertEqual(self.visible(h.nav_by_id),[s for s,_,_ in control.TASK_SECTIONS])
            self.assertEqual(self.visible(h.simple_nav_by_id),[])
            self.assertTrue(h.online_workshop_link.isVisible())
            h.select_page("hotkeys");self.assertTrue(h.nav_by_id["settings"].isChecked())
            h.mode_select.setCurrentIndex(0);self.app.processEvents()
            self.assertIs(h.pages.currentWidget(),h.page_by_id["connection"])
            self.assertTrue(h.simple_nav_by_id["help"].isChecked())
            self.assertEqual(sum(b.isChecked() for b in h.simple_nav_by_id.values()),1)
            self.assertEqual(self.state(),before)
    def test_manual_capture_feedback_success_failure_cancel_and_unconfirmed(self):
        h=self.hub;db=self.db;old=db.capture_binding()
        target={"hwnd":33,"title":"Remote Game","class_name":"RemoteClass"}
        engine=Mock()
        with patch.object(h,"engine",engine),patch.object(h,"refresh"),patch.object(QMessageBox,"warning") as warning:
            with patch.object(db,"_save_progress_unlocked",side_effect=OSError("disk full")):
                self.assertFalse(h._apply_manual_capture(target,notify=True))
                self.assertEqual(db.capture_binding(),old)
                self.assertIn("저장하지 못",h.capture_hint.text())
                warning.assert_called_once()
                engine.push_toast.assert_not_called()
            with patch.object(db,"update_filters"):
                self.assertFalse(h._apply_manual_capture(target,notify=True))
                self.assertIn("확인하지 못",h.capture_hint.text())
                engine.push_toast.assert_not_called()
            h.start_pick_foreground()
            self.assertTrue(h._pick_fg_timer.isActive())
            self.assertIn("취소",h.capture_hint.text())
            h.start_pick_foreground()
            self.assertFalse(h._pick_fg_timer.isActive())
            self.assertIn("취소",h.capture_hint.text())
            self.assertEqual(db.capture_binding(),old)
            h._pick_fg_remaining=1
            with patch.object(control.DesktopGameWindowCapture,"capture_foreground_candidate",return_value=None):
                h._tick_pick_foreground()
            self.assertIn("감지하지 못",h.capture_hint.text())
            engine.push_toast.assert_not_called()
            h._pick_fg_remaining=1
            with patch.object(control.DesktopGameWindowCapture,"capture_foreground_candidate",return_value=target):
                h._tick_pick_foreground()
            self.assertEqual(db.capture_binding(),("manual","Remote Game","RemoteClass",33,old[4]))
            self.assertIn("Remote Game",h.capture_hint.text())
            engine.push_toast.assert_called_once()
            h.window_select.addItem("another",{"hwnd":34,"title":"Other","class_name":"OtherClass"})
            h.bind_window(h.window_select.count()-1)
            self.assertEqual(db.capture_binding(),("manual","Other","OtherClass",34,old[4]))
            self.assertIn("Other",h.capture_hint.text())
            engine.push_toast.assert_called_once()

    def test_goal_shortcuts_and_sticky_planner_actions(self):
        h=self.hub
        h.resize(1000,660);h.select_page("routes")
        self.app.processEvents()
        before=self.state()
        from ap_map_overlay import ui_text_scale as scale
        for goal in ("shiny","egg","collect","boss"):
            btn=h.goal_shortcuts[goal]
            self.assertTrue(btn.isVisible())
            btn.click();self.app.processEvents()
            d=h._route_builder
            self.assertEqual(d.goal.currentData(),goal)
            self.assertEqual(d.region.currentData(),h.preset_area.currentData())
            # A second shortcut cannot replace an open draft or switch its region.
            self.assertIs(h.open_ai_route_direct(initial_goal="regional"),d)
            self.assertEqual(d.goal.currentData(),goal)
            for percent in (120,150):
                d.resize(1000,660);scale.apply_window(d,percent);self.app.processEvents()
                d._left.verticalScrollBar().setValue(d._left.verticalScrollBar().maximum())
                self.app.processEvents()
                for action in (d.add_button,d.public_button):
                    self.assertTrue(action.isVisibleTo(d))
                    bounds=action.rect().translated(action.mapTo(d,action.rect().topLeft()))
                    self.assertTrue(d.rect().contains(bounds),action.text())
                self.assertLess(d.map.geometry().bottom(),d.map_legend.geometry().top())
                self.assertLess(d.map_legend.geometry().bottom(),d.status.geometry().top())
            d.reject();self.app.processEvents()
            self.assertIsNone(h._route_builder)
        self.assertEqual(self.state(),before)

    def test_builtin_routes_visible_in_both_modes(self):
        h=self.hub;before=self.state()
        h.select_page("routes")
        h.mode_select.setCurrentIndex(0)
        self.app.processEvents()
        self.assertTrue(h.preset_expand_btn.isVisible())
        self.assertFalse(h.preset_pages.isVisible())
        self.assertEqual(h.shared_routes_btn.objectName(),"segment")
        self.assertIn("\n",h.goal_shortcuts["shiny"].text())
        self.assertFalse(h.manage_btn.isVisible())
        self.assertEqual(h.ai_route_direct_button.text(),"추천 경로 만들기")
        self.assertEqual(h.route_select.currentText(),"안내할 경로를 선택하세요")
        self.assertEqual(h.route_select.currentData(),self.gps.get_snapshot().route_id)
        self.assertTrue(h.saved_catalog_btn.isVisible())
        self.assertFalse(h.guidance_export_btn.isVisible())
        self.assertFalse(h.guidance_export_btn.isEnabled())
        self.assertEqual(h.preset_expand_btn.text(),"기본 제공 경로 보기")
        self.assertEqual(h.preset_expand_btn.objectName(),"routePresets")
        self.assertIn("채집",h.ai_route_direct_button.toolTip())
        h.preset_expand_btn.click()
        self.app.processEvents()
        self.assertTrue(h.preset_pages.isVisible())
        area=h.preset_area.currentData()
        daily_key,_=h.daily_quick_choices[area]
        self.assertNotIn("중국 시각",h.preset_buttons[daily_key].toolTip())
        other=next(k for k in h.preset_buttons if k[0]==area and k!=daily_key)
        self.assertFalse(h.preset_buttons[other].isVisible())
        self.assertGreater(h._preset_recommendation_boxes[area].count(),0)
        h._legacy_preset_toggles[area].click()
        self.app.processEvents()
        self.assertTrue(h.preset_buttons[other].isVisible())
        self.assertEqual(h.preset_expand_btn.text(),"기본 제공 경로 접기")
        page=h.page_by_id["routes"]
        self.assertEqual(page.horizontalScrollBar().maximum(),0)
        page.ensureWidgetVisible(h.preset_buttons[other])
        self.app.processEvents()
        self.assertTrue(page.viewport().rect().intersects(h.preset_buttons[other].rect().translated(h.preset_buttons[other].mapTo(page.viewport(),h.preset_buttons[other].rect().topLeft()))))
        h.mode_select.setCurrentIndex(1)
        self.app.processEvents()
        self.assertTrue(h.preset_pages.isVisible())
        self.assertTrue(h.manage_btn.isVisible())
        h.mode_select.setCurrentIndex(0)
        self.app.processEvents()
        self.assertTrue(h.preset_pages.isVisible())
        self.assertFalse(h.manage_btn.isVisible())
        h.preset_expand_btn.click()
        self.app.processEvents()
        self.assertFalse(h.preset_pages.isVisible())
        self.assertEqual(self.state(),before)
        h.select_page("connection")
        self.app.processEvents()
        self.assertTrue(h.context_help.toggle.isVisible())
        self.assertEqual(h.context_help.toggle.text(),"사용법 · 설정 찾기")
        self.assertLess(h.context_help.toggle.mapTo(h,h.context_help.toggle.rect().topLeft()).y(),
                        h.capture_mode.mapTo(h,h.capture_mode.rect().topLeft()).y())
        self.assertEqual(self.state(),before)
        h.select_page("routes")
        from ap_map_overlay.daily_preview_dialog import DailyPreviewDialog
        with patch.object(DailyPreviewDialog,"exec",return_value=QDialog.DialogCode.Rejected):h.daily_quick_btn.click()
        self.assertEqual(self.state(),before)
        with patch.object(DailyPreviewDialog,"exec",return_value=QDialog.DialogCode.Accepted):h.daily_quick_btn.click()
        self.app.processEvents()
        guided=self.state()
        self.assertTrue(self.gps.get_snapshot().waypoints)
        self.assertEqual(h.shared_routes_btn.objectName(),"segment")
        self.assertIn("안내 진행",h.current_route.text())
        self.assertTrue(h.guidance_export_btn.isEnabled())
        with patch("ap_map_overlay.guidance_route_export_dialog.export_guidance_dialog") as export:
            h.guidance_export_btn.click()
            export.assert_called_once_with(h,self.gps)
        self.assertEqual(self.state(),guided)

    def test_guidance_controls_visual_states_and_preserved_progress(self):
        from ap_map_overlay import ui_text_scale
        from types import SimpleNamespace
        h=self.hub;h.select_page("routes");h.mode_select.setCurrentIndex(0)
        aid=h.preset_area.currentData()
        key=h.daily_quick_choices[aid][0]
        self.gps.load_preset_route(*key)
        h.refresh();self.app.processEvents()
        before=self.state()
        self.assertEqual(h.stop_route_btn.objectName(),"stopGuidance")
        self.assertFalse(h.stop_route_btn.icon().isNull())
        self.assertEqual(h.repeat_route_btn.objectName(),"repeatOff")
        self.assertTrue(h.repeat_route_btn.isVisible())
        self.assertFalse(h.repeat_route_btn.icon().isNull())
        self.assertEqual(h.guidance_progress.maximum(),len(before[1].waypoints))
        self.assertNotIn("안내 진행",h.daily_status_badge.text())
        h.manage_btn.click();self.app.processEvents()
        self.assertTrue(h.manage_panel.isVisible())
        self.assertTrue(h.delete.isVisible())
        self.assertEqual(self.state(),before)
        for mode in (0,1):
            h.mode_select.setCurrentIndex(mode)
            for scale in (100,120,150):
                ui_text_scale.apply_window(h,scale)
                for width,height in ((920,600),(1000,660),(1280,720),(1920,1080),(2560,1440)):
                    h.resize(width,height);self.app.processEvents()
                    self.assertEqual(h.page_by_id["routes"].horizontalScrollBar().maximum(),0,(width,height,scale,mode))
        ui_text_scale.apply_window(h,100)
        h.manage_btn.click()
        self.assertFalse(h.manage_panel.isVisible())
        h.repeat_route_btn.click()
        self.assertTrue(self.gps.get_snapshot().repeat_enabled)
        self.assertTrue(h.repeat_route_btn.isChecked())
        self.assertEqual(h.repeat_route_btn.objectName(),"repeatOn")
        h.repeat_route_btn.click()
        self.assertFalse(self.gps.get_snapshot().repeat_enabled)
        self.assertEqual(h.repeat_route_btn.objectName(),"repeatOff")
        h._refresh_tracking_status(SimpleNamespace(window_found=True,mode="unknown",player_known=False,active_area_id=aid),self.gps.get_snapshot(),{})
        self.assertEqual(h.badge.property("severity"),"warning")
        self.assertEqual(h.global_connect_btn.text(),"인식 점검")
        original=self.gps.get_snapshot()
        h.stop_route_btn.click()
        closed=self.gps.get_snapshot()
        self.assertFalse(closed.waypoints)
        self.assertEqual(closed.saved_routes[-1].waypoints,original.waypoints)
        self.assertEqual(closed.saved_routes[-1].active_idx,original.active_idx)
        self.assertFalse(h.stop_route_btn.isVisible())
        self.assertFalse(h.repeat_row.isVisible())
        self.assertTrue(h.resume_saved_btn.isVisible())

    def test_reset_run_explicit_segment_only(self):
        h=self.hub
        h.select_page("routes")
        h.mode_select.setCurrentIndex(0)
        h.preset_area.setCurrentIndex(h.preset_area.findData(100000))
        self.app.processEvents()
        self.assertTrue(h.reset_run_btn.isVisible() and h.reset_run_btn.isEnabled())
        author,choices=h.reset_run_by_area[100000]
        self.assertEqual(len(choices),3)
        self.assertEqual(author,"故障杭州人")
        before=self.state()
        from ap_map_overlay.reset_run_dialog import ResetRunDialog
        with patch.object(ResetRunDialog,"exec",return_value=QDialog.DialogCode.Rejected):
            h.reset_run_btn.click()
        self.assertEqual(self.state(),before)
        def choose(dialog):
            self.assertIn("APbetterMap",dialog.intro.text())
            self.assertIn("원본 경로점 수",dialog.caveat.text())
            self.assertIn("출현을 보장하지 않습니다",dialog.caveat.text())
            self.assertEqual(len(dialog.choices),3)
            self.assertTrue(all(not button.icon().isNull() for button in dialog.choices))
            self.assertFalse(dialog.start.isEnabled())
            self.assertIsNone(dialog.selected_key())
            dialog.choices[1].click()
            self.assertTrue(dialog.start.isEnabled())
            self.assertEqual(dialog.selected_key(),choices[1][0])
            return QDialog.DialogCode.Accepted
        with patch.object(ResetRunDialog,"exec",choose),patch.object(h,"activate_preset") as activate:
            h.reset_run_btn.click()
            activate.assert_called_once_with(choices[1][0])
        self.assertEqual(self.state(),before)
        h.preset_area.setCurrentIndex(h.preset_area.findData(101000))
        self.assertTrue(h.reset_run_btn.isEnabled())
        self.assertEqual(len(h.reset_run_by_area[101000][1]),3)
        h.preset_area.setCurrentIndex(h.preset_area.findData(200000))
        self.assertFalse(h.reset_run_btn.isEnabled())
        self.assertIn("기본 리셋런 경로 없음",h.home_route_hint.text())
        self.assertEqual(self.state(),before)

    def test_saved_route_home_and_empty_recovery(self):
        h=self.hub;before=self.state();opened=[]
        path=write_catalog(self.root/"fixture")
        catalog._save_index(catalog._catalog_preference(),str(path))
        def show(dialog):
            self.assertFalse(dialog.table_toggle.isChecked())
            dialog.table_toggle.setChecked(True)
            opened.append((dialog.mine_button.isChecked(),dialog.table.rowCount(),dialog.region.currentData()))
            self.assertEqual(dialog.table.rowCount(),1 if dialog.mine_button.isChecked() else 2)
            self.assertFalse(dialog.import_button.isEnabled())
            return QDialog.DialogCode.Rejected
        h.select_page("routes");self.app.processEvents()
        self.assertTrue(h.saved_catalog_btn.isVisible() and h.saved_catalog_btn.isEnabled())
        h.saved_catalog_btn.click()
        self.app.processEvents()
        first=h._route_catalog_dialog
        self.assertIsNotNone(first)
        self.assertTrue(first.isVisible())
        show(first)
        first.reject();self.app.processEvents()
        h.shared_routes_btn.click()
        self.app.processEvents()
        second=h._route_catalog_dialog
        self.assertIsNotNone(second)
        self.assertTrue(second.isVisible())
        show(second)
        second.reject();self.app.processEvents()
        self.assertEqual(opened,[(True,1,""),(False,2,"")])
        self.assertEqual(self.state(),before)
        catalog._catalog_preference().unlink()
        d=catalog.PublicRouteCatalogDialog(h,db=self.db,gps=self.gps,mine_only=True)
        self.assertTrue(d.mine_button.isChecked());self.assertEqual(d.table.rowCount(),0)
        d.table_toggle.setChecked(True)
        d.open_index(path);self.assertTrue(d.mine_button.isChecked());self.assertEqual(d.table.rowCount(),1)
        d.reset_filters();self.assertFalse(d.mine_button.isChecked());self.assertEqual(d.table.rowCount(),2)
        key=next(k for k,e in d._index["entries"].items() if e["source"]=="local-route-draft")
        d.search.setText("does not exist");d.focus_saved_key(key)
        self.assertEqual(d._selected_key,key)
        self.assertFalse(d.table_toggle.isChecked())
        self.assertTrue(d.preview_toggle.isChecked())
        self.assertEqual(self.state(),before)
        d.close()

    def test_card_catalog_pages_and_explicit_selection(self):
        # 17 short local payloads: only the visible 8/8/1 can be read.
        root=self.root/"many"
        base=write_catalog(root)
        index=rc.read_index(root)
        route,_=rc.load_selected(root,index,next(iter(index["entries"])))
        routes=[dict(route,route_id=f"fixture-{i:02d}",name=f"route-{i:02d}") for i in range(49)]
        index,payload=rc.build_index(routes)
        base.write_text(json.dumps(index),encoding="utf-8")
        for key,raw in payload.items():(root/"routes"/(key+".json")).write_bytes(raw)
        before=self.state()
        d=catalog.PublicRouteCatalogDialog(self.hub,db=self.db,gps=self.gps)
        self.addCleanup(d.close)
        d.open_index(base);d.show();d._card_timer.stop()
        self.assertFalse(d.table_toggle.isChecked());self.assertEqual(d.table.rowCount(),0)
        self.assertFalse(d.open_button.isVisible());self.assertFalse(d.shared_import_button.isVisible())
        self.assertFalse(d.name.isVisible());self.assertFalse(d.export_button.isVisible())
        self.assertTrue(d.task_buttons["전체"].isChecked())
        d.task_buttons["반짝"].click();d._card_timer.stop()
        self.assertEqual(len(d._cards),0)
        self.assertEqual(self.state(),before)
        d.task_buttons["전체"].click();d._card_timer.stop()
        self.assertEqual(len(d._cards),24)
        self.assertFalse(d.sketch.isVisible());self.assertIsNone(d.sketch._route)
        with patch.object(rc,"load_selected",wraps=rc.load_selected) as load, patch.object(catalog,"_read_preview_map",return_value=None):
            for count in (24,24,1):
                self.assertEqual(len(d._cards),count)
                d._card_timer.stop();load.reset_mock();d._load_card_page()
                self.assertEqual(load.call_count,count)
                self.assertEqual({c.args[2] for c in load.call_args_list},{row["key"] for row,*_ in d._cards})
                self.assertTrue(all(0<c.kwargs["max_bytes"]<=catalog.CARD_MAX_FILE_BYTES for c in load.call_args_list))
                self.assertIsNone(d._selected_key);self.assertFalse(d.import_button.isEnabled())
                d._move_page(1)
            d._card_timer.stop()
            row,_,button,_=d._cards[0]
            button.click()
            self.assertEqual(d._selected_key,row["key"])
            self.assertTrue(d.export_button.isEnabled())
            self.assertTrue(d.sketch.isVisible())
            self.assertIsNotNone(d.sketch._route)
            button.click();self.assertFalse(d.sketch.isVisible())
            button.click();self.assertTrue(d.sketch.isVisible())
            button.click();self.assertFalse(d.sketch.isVisible())
            self.assertEqual(d._selected_key,row["key"]);self.assertTrue(d.export_button.isEnabled())
            self.assertEqual(self.state(),before)
            d.table_toggle.setChecked(True)
            self.assertIsNone(d._selected_key);self.assertEqual(d.table.rowCount(),49)
            self.assertTrue(d.open_button.isVisible());self.assertTrue(d.shared_import_button.isVisible())
            self.assertTrue(d.name.isVisible());self.assertTrue(d.export_button.isVisible())
            self.assertFalse(d.import_button.isEnabled())
            d.table_toggle.setChecked(False);d._card_timer.stop()
            d.search.setText("route-00");d._card_timer.stop()
            self.assertEqual(d._page,0);self.assertEqual(len(d._cards),1)
            self.assertFalse(d.next_page.isEnabled())
            for width in (850,650):
                d.resize(width,610);self.app.processEvents();d._card_timer.stop();d._reflow_cards()
                _,_,card_button,_=d._cards[0]
                fm=card_button.fontMetrics()
                self.assertGreaterEqual(card_button.height(),card_button.iconSize().height()+fm.height())
                self.assertLessEqual(fm.horizontalAdvance(card_button.text()),card_button.width())
                self.assertTrue(card_button.accessibleName().startswith(d._cards[0][0]["title"]))
            self.assertEqual(self.state(),before)
        # Deep corrupt JSON is bounded in bytes but must not escape a Qt callback.
        with patch.object(catalog,"_read_preview_map",return_value=None):
            row,_,button,note=d._cards[0]
            d._load_card_page()
            self.assertFalse(button.icon().isNull())
            (root/"routes"/(row["key"]+".json")).write_bytes(b"["*10000+b"0"+b"]"*10000)
            d._load_card_page()
            self.assertTrue(button.icon().isNull())
            self.assertIn("미리보기 불가",note.text())
            button.click()
            self.assertIsNone(d._selected_key)
            self.assertFalse(d.import_button.isEnabled())
            self.assertFalse(d.export_button.isEnabled())
            self.assertEqual(self.state(),before)
            with self.assertRaises(ValueError):
                rc.load_selected(root,index,row["key"])
            (root/"routes"/(row["key"]+".json")).unlink()
            d._load_card_page()
            self.assertTrue(button.icon().isNull())
        # An invalid index is likewise rejected as a normal data error.
        corrupt=self.root/"deep-index";corrupt.mkdir()
        (corrupt/"index.json").write_bytes(b"["*10000+b"0"+b"]"*10000)
        with self.assertRaises(ValueError):
            rc.read_index(corrupt)
        # The thumbnail limit must be enforced by the actual payload read.
        key=next(k for k in index["entries"] if (root/"routes"/(k+".json")).exists())
        with self.assertRaises(ValueError):
            rc.load_selected(root,index,key,max_bytes=1)
        self.assertEqual(self.state(),before)


    def test_route_task_chips_only_explicit_metadata(self):
        r={"title":"새싹 골짜기 · 반짝 루트 아님","region":"새싹 골짜기",
           "categories":["키보"],"entry":{"source":"fixture","route_id":"guess-full.apbroute"}}
        self.assertEqual(catalog._task_genres(r),{"키보"})
        self.assertEqual(catalog._short_card_title(r),"반짝 루트 아님")
        self.assertEqual(r["title"],"새싹 골짜기 · 반짝 루트 아님")
        r["categories"]=["반짝 키보","알","채집"]
        self.assertEqual(catalog._task_genres(r),{"반짝","키보","알","채집"})
        r["categories"]=["지도 탐색"]
        r["entry"]={"source":"apbettermap-builtin","route_id":"gzhzr-xysg-1-full.apbroute"}
        self.assertEqual(catalog._task_genres(r),{"리셋런"})
        r["entry"]["route_id"]="gzhzr-xysg-2-mini.apbroute"
        self.assertEqual(catalog._task_genres(r),set())

if __name__=="__main__":unittest.main()
