"""Offscreen-only quick button and action gating; no game windows."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock
from PyQt6.QtCore import Qt,QPoint,QEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QWidget,QPushButton
from ap_map_overlay.alert_drag_editor import Viewport
from ap_map_overlay.map_quick_tools import MapQuickTools,confirmed_big_map,quick_rects

class MapQuickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["quick-mock"])
    def setUp(self):
        self.hub=QWidget();self.addCleanup(self.hub.deleteLater)
        self.hub.db=S(overlay_enabled=True,overlay_bigmap_enabled=True,toast_display_mode="detail")
        self.hub.gps=S(get_snapshot=lambda:S(active=True))
        self.hub.set_option=Mock()
        self.hub._open_alert_drag=Mock();self.hub.restore=Mock();self.hub.select_page=Mock()
        self.hub.set_toast_display_mode=lambda mode:setattr(self.hub.db,"toast_display_mode",mode)
        self.now=10.;self.foreground=7
        self.view=Viewport(7,(-1920,0,1920,1080),(-1920,0,1280,720),1.5)
        self.snap=S(window_found=True,window_hwnd=7,mode="big_map",big_map_view=object(),big_map_hold_frame=False,capture_mono=9.9,viewport_screen_rect=self.view.physical)
        self.quick=MapQuickTools(self.hub,read_view=lambda hwnd:self.view,read_foreground=lambda:self.foreground,clock=lambda:self.now)
        self.addCleanup(self.quick.dispose)
    def test_named_toolbar_names_and_stable_hover_geometry(self):
        from unittest.mock import patch
        from ap_map_overlay.map_quick_tools import _QuickButton
        owner=S(global_menu=True,launcher_mode="named",toggle=Mock(),direct_action=Mock(),panel=None)
        b=_QuickButton(owner);self.addCleanup(b.close);b.show();self.app.processEvents()
        for scale in (100,150):
            with patch("ap_map_overlay.ui_text_scale.current_scale",return_value=scale):
                b.apply_mode("named");self.app.processEvents();child=b.direct_buttons["filter"];size=b.size()
                self.assertEqual(child.text(),"수집·탐험")
                self.assertTrue(child.isVisible());self.assertTrue(child.toolTip())
                b.eventFilter(child,QEvent(QEvent.Type.Enter));self.assertEqual(b.size(),size)
                b.eventFilter(child,QEvent(QEvent.Type.Leave));self.assertEqual(b.size(),size)
                owner.direct_action.assert_not_called()
        b.apply_mode("icon");self.assertEqual(b.width(),225);self.assertEqual(b.direct_buttons["filter"].text(),"")
        b.apply_mode("icon",narrow=True);self.assertEqual(b.width(),44)
        self.assertFalse(b._direct_caption.isVisible())

    def test_scene_gate_and_geometry(self):
        self.assertTrue(confirmed_big_map(self.snap,self.now))
        for key,bad in (("mode","overworld"),("big_map_view",None),("big_map_hold_frame",True),("capture_mono",8.)):
            values=dict(vars(self.snap));values[key]=bad
            self.quick.refresh(S(**values));self.assertIsNone(self.quick.button)
        a,b=quick_rects(self.view,(100,30),(180,190))
        self.assertTrue(a.bottom()<b.top())
        self.assertTrue(-1920<=a.left() and b.right()<-640)
        self.quick.refresh(self.snap)
        self.assertTrue(self.quick.button.isVisible())
        self.assertTrue(bool(self.quick.button.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus))
        self.assertTrue(bool(self.quick.panel.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus))
        self.foreground=8;self.quick.refresh(self.snap)
        self.assertFalse(self.quick.button.isVisible())
    def test_actions_existing_only_and_stale(self):
        self.quick.refresh(self.snap)
        self.assertTrue(self.quick.panel.actions["stop"].isHidden())
        self.quick.action("points");self.hub.set_option.assert_called_once_with("overlay_bigmap_enabled",False)
        self.quick.action("notice");self.assertEqual(self.hub.db.toast_display_mode,"off")
        self.quick.action("notice");self.assertEqual(self.hub.db.toast_display_mode,"detail")
        self.hub.stop_current_guidance=Mock()
        self.quick.refresh(self.snap)
        self.assertFalse(self.quick.panel.actions["stop"].isHidden())
        self.quick.action("stop");self.hub.stop_current_guidance.assert_called_once()
        self.now=11;self.quick.action("stop");self.hub.stop_current_guidance.assert_called_once()
        self.assertFalse(self.quick.button.isVisible())
    def test_visibility_logs_transition_and_rate_limit(self):
        # Existing refresh/clock only; no new timer, Win32 reads or capture.
        with self.assertLogs("ap_map_overlay.map_quick_tools",level="INFO") as events:
            self.quick.refresh(self.snap)
            self.quick.refresh(self.snap)
            self.foreground=8
            self.quick.refresh(self.snap)
            self.now=12.1;self.snap.capture_mono=12.0
            self.quick.refresh(self.snap)
            self.quick.refresh(self.snap)
            self.now=14.2;self.snap.capture_mono=14.1
            self.foreground=7;self.view=None
            self.quick.refresh(self.snap)
        self.assertEqual([r.getMessage() for r in events.records],[
            "map_quick_tools visibility=qt-visible",
            "map_quick_tools visibility=foreground-mismatch",
            "map_quick_tools visibility=viewport-unavailable"])
        self.assertFalse(self.quick.button.isVisible())
    def test_filter_mouse_panel_preserves_other_area_and_route(self):
        from ap_map_overlay.database import FILTER_GROUPS
        self.snap.big_map_view=S(area_id=1)
        db=self.hub.db;db.profile_revision=1
        group=next(g["id"] for g in FILTER_GROUPS if g["id"] not in ("capturable_kibo","collect"))
        values={"active_groups":[],"selected_kibo_species":["other"],"selected_collect_items":[]}
        db.kibo_species_by_area={1:[{"name":"local","name_ko":"로컬","count":2}],2:[{"name":"other","name_ko":"다른 지역","count":1}]}
        db.collect_items_by_area={1:[{"name":"herb","name_ko":"채집","count":3}]}
        db.get_filter_state=lambda:{k:list(v) for k,v in values.items()}
        def groups(key,checked):
            if checked and key not in values["active_groups"]:values["active_groups"].append(key)
            elif not checked and key in values["active_groups"]:values["active_groups"].remove(key)
        db.set_group_enabled=Mock(side_effect=groups)
        db.update_filters=Mock(side_effect=lambda **kw:values.update(kw))
        self.hub.route_action=lambda fn,*args,**kw:(fn(*args,**kw),True)[1]
        self.quick.refresh(self.snap)
        QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton)
        QTest.mouseClick(self.quick.panel.actions["filter"],Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertTrue(self.quick.panel.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
        rect=self.quick.panel.geometry();x,y,w,h=self.view.logical
        self.assertTrue(x<=rect.left() and rect.right()<x+w and y<=rect.top() and rect.bottom()<y+h)
        self.assertTrue(self.quick.panel.filter_box.isVisible())
        self.quick.apply_filter()
        db.update_filters.assert_not_called()
        self.assertNotIn("capturable_kibo",values["active_groups"])
        self.quick.action("filter")
        item=next(self.quick.panel.filter_list.item(i) for i in range(self.quick.panel.filter_list.count()) if self.quick.panel.filter_list.item(i).data(Qt.ItemDataRole.UserRole)==group)
        listing=self.quick.panel.filter_list
        listing.scrollToItem(item);self.app.processEvents()
        r=listing.visualItemRect(item)
        QTest.mouseClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(r.left()+10,r.center().y()))
        db.set_group_enabled.assert_called_once_with(group,True)
        QTest.mouseClick(self.quick.panel.filter_tabs["kibo"],Qt.MouseButton.LeftButton);self.assertEqual(self.quick.panel.filter_list.count(),1)
        QTest.mouseClick(next(b for b in self.quick.panel.filter_box.findChildren(QPushButton) if b.text()=="모두 선택"),Qt.MouseButton.LeftButton);db.update_filters.assert_not_called()
        QApplication.sendEvent(self.quick.panel,QEvent(QEvent.Type.Leave))
        self.assertTrue(self.quick.panel.isVisible())
        self.assertIn("local",self.quick.filter_draft["kibo"])
        db.update_filters.assert_not_called()
        values["selected_kibo_species"].append("other2") # unrelated change after panel opened
        QTest.mouseClick(next(b for b in self.quick.panel.filter_box.findChildren(QPushButton) if b.text()=="적용"),Qt.MouseButton.LeftButton);db.update_filters.assert_called_once()
        self.assertEqual(values["selected_kibo_species"],["local","other","other2"])
        self.assertIn(group,values["active_groups"]);self.assertIn("capturable_kibo",values["active_groups"])
        self.assertTrue(self.hub.gps.get_snapshot().active)
        self.quick.action("filter");db.profile_revision+=1;self.quick.refresh(self.snap)
        self.assertFalse(self.quick.button.isVisible());self.assertIsNone(self.quick.filter_draft)
        db.update_filters.reset_mock()
        self.quick.refresh(self.snap);self.quick.toggle();self.quick.action("filter")
        self.view=Viewport(7,(0,0,1920,1080),(0,0,1920,1080),1.)
        self.quick.apply_filter()
        db.update_filters.assert_not_called();self.assertIsNone(self.quick.filter_draft)

    def test_optional_local_cursor_scope_only_and_click_transparency(self):
        from unittest.mock import patch
        from PyQt6.QtCore import QEvent,QPointF
        from PyQt6.QtGui import QMouseEvent
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtTest import QTest
        with patch.dict(os.environ,{"AP_QUICK_PANEL_SOFT_CURSOR":"1"}):
            self.quick.refresh(self.snap)
            self.quick.toggle()
            panel=self.quick.panel;marker=panel._local_cursor_scope.marker
            self.assertEqual(panel.cursor().shape(),Qt.CursorShape.ArrowCursor)
            self.assertTrue(marker.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
            self.assertTrue(bool(panel.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus))
            child=panel.actions["points"];local=child.rect().center();global_pos=child.mapToGlobal(local)
            event=QMouseEvent(QEvent.Type.MouseMove,QPointF(local),QPointF(global_pos),
                              Qt.MouseButton.NoButton,Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(child,event)
            self.assertTrue(marker.isVisible())
            self.assertEqual(marker.pos()+marker.hotspot(),panel.mapFromGlobal(global_pos))
            self.assertEqual(panel.cursor().shape(),Qt.CursorShape.BlankCursor)
            QApplication.sendEvent(panel,QEvent(QEvent.Type.Leave))
            self.assertFalse(marker.isVisible())
            self.assertTrue(panel.isVisible()) # pointer leaving never closes panel
            QTest.mouseClick(child,Qt.MouseButton.LeftButton)
            self.hub.set_option.assert_called_once_with("overlay_bigmap_enabled",False)
            self.assertTrue(panel.isVisible())
            QTest.mouseClick(panel.close_button,Qt.MouseButton.LeftButton)
            self.assertFalse(panel.isVisible());self.assertFalse(marker.isVisible())
            self.quick.toggle()
            self.foreground=8;self.quick.refresh(self.snap)
            self.assertFalse(panel.isVisible());self.assertFalse(marker.isVisible())

    def test_global_floating_menu_overworld_direct_actions_and_global_filters(self):
        self.quick.dispose()
        self.quick=MapQuickTools(self.hub,read_view=lambda hwnd:self.view,
            read_foreground=lambda:self.foreground,clock=lambda:self.now,global_menu=True)
        self.snap.mode="overworld";self.snap.big_map_view=None
        self.hub.toggle_floating_map=Mock()
        self.hub.open_ai_route_direct=Mock()
        self.hub.toggle_route_pause=Mock()
        self.hub.db.star_compass_enabled=True
        self.hub.db.profile_revision=1
        db=self.hub.db
        values={"active_groups":[],"selected_kibo_species":[],"selected_collect_items":[]}
        db.kibo_species_by_area={1:[{"name":"local","name_ko":"로컬","count":2}],
                                  2:[{"name":"other","name_ko":"다른 지역","count":1}]}
        db.collect_items_by_area={2:[{"name":"herb","name_ko":"채집","count":3}]}
        db.get_filter_state=lambda:{k:list(v) for k,v in values.items()}
        db.update_filters=Mock(side_effect=lambda **kw:values.update(kw))
        self.hub.route_action=lambda fn,*args,**kw:(fn(*args,**kw),True)[1]
        self.quick.refresh(self.snap)
        self.assertTrue(self.quick.button.isVisible())
        QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton)
        p=self.quick.panel
        QTest.mouseClick(p.actions["map"],Qt.MouseButton.LeftButton)
        self.hub.toggle_floating_map.assert_not_called()
        QTest.qWait(110)
        self.hub.toggle_floating_map.assert_called_once()
        self.quick.refresh(self.snap)
        QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton)
        QTest.mouseClick(p.actions["routes"],Qt.MouseButton.LeftButton)
        QTest.mouseClick(p.actions["pause"],Qt.MouseButton.LeftButton)
        self.hub.toggle_route_pause.assert_called_once()
        QTest.mouseClick(p.actions["planner"],Qt.MouseButton.LeftButton)
        self.hub.open_ai_route_direct.assert_not_called()
        QTest.qWait(110)
        self.hub.open_ai_route_direct.assert_called_once()
        self.quick.refresh(self.snap)
        QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton)
        QTest.mouseClick(p.actions["display"],Qt.MouseButton.LeftButton)
        QTest.mouseClick(p.actions["compass"],Qt.MouseButton.LeftButton)
        self.hub.set_option.assert_called_with("star_compass_enabled",False)
        QTest.mouseClick(p.actions["back"],Qt.MouseButton.LeftButton)
        QTest.mouseClick(p.actions["filter"],Qt.MouseButton.LeftButton)
        QTest.mouseClick(p.filter_tabs["kibo"],Qt.MouseButton.LeftButton)
        self.assertEqual(p.filter_list.count(),2)
        self.quick.filter_bulk(True);self.quick.apply_filter()
        self.assertEqual(set(values["selected_kibo_species"]),{"local","other"})
        self.assertIn("capturable_kibo",values["active_groups"])
        self.hub.restore.assert_not_called()
        # Offscreen QWidget.winId() can be a small sequential integer,
        # so 8 may accidentally be one of the legitimately owned widgets.
        self.foreground=0x7FFFFFFF
        self.assertNotIn(self.foreground,{int(self.quick.button.winId()),int(self.quick.panel.winId()),self.snap.window_hwnd})
        self.quick.refresh(self.snap)
        self.assertFalse(self.quick.button.isVisible())

    def test_global_menu_survives_stale_capture_and_overlay_toggle(self):
        self.quick.dispose()
        self.quick=MapQuickTools(self.hub,read_view=lambda hwnd:self.view,
            read_foreground=lambda:self.foreground,clock=lambda:self.now,global_menu=True)
        self.hub.engine=S(capture=S(last_hwnd=7,binding_current=lambda:True))
        self.hub.set_compact_home=Mock()
        self.hub.open_tracking_recovery=Mock()
        self.hub.toggle_route_pause=Mock()
        self.hub.set_option=Mock(side_effect=lambda k,v:setattr(self.hub.db,k,v))
        self.snap.mode="idle";self.snap.big_map_view=None
        self.quick.refresh(self.snap)
        self.quick.toggle()
        self.quick.action("display")
        self.now=30.
        self.quick.refresh(self.snap)
        self.assertTrue(self.quick.button.isVisible())
        self.assertTrue(self.quick.panel.isVisible())
        self.quick.action("overlay")
        self.assertFalse(self.hub.db.overlay_enabled)
        self.quick.refresh(self.snap)
        self.assertTrue(self.quick.button.isVisible())
        self.assertTrue(self.quick.panel.isVisible())
        self.quick.action("overlay")
        self.assertTrue(self.hub.db.overlay_enabled)
        self.quick.action("back")
        self.quick.action("compact")
        self.hub.set_compact_home.assert_not_called()
        QTest.qWait(110)
        self.hub.set_compact_home.assert_called_once_with(True)
        self.quick.refresh(self.snap);self.quick.toggle()
        self.quick.action("recovery")
        self.hub.open_tracking_recovery.assert_not_called()
        QTest.qWait(110)
        self.hub.open_tracking_recovery.assert_called_once()
        self.quick.refresh(self.snap)
        self.hub.engine.capture.last_hwnd=8
        self.quick.refresh(self.snap)
        self.assertFalse(self.quick.button.isVisible())
        self.hub.engine.capture.last_hwnd=7
        self.quick.refresh(self.snap)
        self.foreground=8
        self.quick.refresh(self.snap)
        self.assertFalse(self.quick.button.isVisible())

    def test_explicit_native_only_opt_out(self):
        from unittest.mock import patch
        with patch.dict(os.environ,{"AP_QUICK_PANEL_SOFT_CURSOR":"0"}):
            self.quick.refresh(self.snap)
            self.assertEqual(self.quick.button.cursor().shape(),Qt.CursorShape.ArrowCursor)
            self.assertFalse(hasattr(self.quick.button,"_local_cursor_scope"))

    def test_sticky_main_panel_profile_and_map_area_guard(self):
        self.hub.db.profile_revision=1
        self.snap.big_map_view=S(area_id=1)
        self.quick.refresh(self.snap);self.quick.toggle()
        self.assertTrue(self.quick.panel.isVisible())
        self.hub.db.profile_revision=2
        self.quick.action("points")
        self.hub.set_option.assert_not_called();self.assertFalse(self.quick.panel.isVisible())
        self.quick.refresh(self.snap);self.quick.toggle()
        self.snap.big_map_view=S(area_id=2)
        self.quick.refresh(self.snap)
        self.assertFalse(self.quick.panel.isVisible())

    def test_viewport_binding_and_edit_hide(self):
        self.quick.refresh(self.snap)
        self.quick.toggle();self.assertTrue(self.quick.panel.isVisible())
        self.view=Viewport(7,(0,0,1920,1080),(0,0,1920,1080),1.)
        self.quick.refresh(self.snap)
        self.assertFalse(self.quick.panel.isVisible())
        self.snap.viewport_screen_rect=self.view.physical
        self.quick.refresh(self.snap)
        self.assertTrue(self.quick.button.isVisible())
        self.hub._alert_drag_editor=object()
        self.quick.refresh(self.snap)
        self.assertFalse(self.quick.button.isVisible())
if __name__=="__main__":unittest.main()
