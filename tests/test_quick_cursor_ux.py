"""Real offscreen Qt quick widgets with a synthetic bound viewport; no game input."""
import os
from pathlib import Path
from types import SimpleNamespace as S
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import Qt, QPoint, QPointF, QRect, QEvent, QTimer
from PyQt6.QtGui import QEnterEvent, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget
from ap_map_overlay.alert_drag_editor import Viewport
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay.map_quick_tools import MapQuickTools, FLOAT_OPTIONS


class QuickCursorUXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_application_font(cls.app)

    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("AP_QUICK_PANEL_SOFT_CURSOR",None)
        self.hub = QWidget()
        self.addCleanup(self.hub.deleteLater)
        self.hub.db = S(**{field: True for field in FLOAT_OPTIONS.values()},
                        toast_display_mode="detail", profile_revision=1)
        self.hub.engine = S(capture=S(last_hwnd=7,binding_current=lambda:True))
        self.hub.gps = S(get_snapshot=lambda:S(active=True,paused=False))
        self.hub.restore = Mock()
        self.hub.open_tracking_recovery = Mock()
        self.hub.set_option = Mock(side_effect=lambda k,v:setattr(self.hub.db,k,v))
        self.hub.set_toast_display_mode = Mock(side_effect=lambda m:setattr(self.hub.db,"toast_display_mode",m))
        self.foreground=7
        self.view = Viewport(7,(0,0,1920,1080),(0,0,1280,720),1.5)
        self.snap = S(window_found=True,window_hwnd=7,mode="idle",big_map_view=None,
                      capture_mono=1.,viewport_screen_rect=self.view.physical)
        self.quick = MapQuickTools(self.hub,read_view=lambda _:self.view,
                                  read_foreground=lambda:self.foreground,clock=lambda:30.,global_menu=True)
        self.addCleanup(self.quick.dispose)

    def enter(self,widget,point=None):
        point=widget.rect().center() if point is None else point
        gp=widget.mapToGlobal(point)
        event=QEnterEvent(QPointF(point),QPointF(widget.mapTo(widget.window(),point)),QPointF(gp))
        QApplication.sendEvent(widget,event)
        return gp

    def click(self,widget):
        QTest.mouseClick(widget,Qt.MouseButton.LeftButton)
        self.app.processEvents()

    def shot(self,widget,name):
        output=os.environ.get("ORCH_CURSOR_QA")
        if output:
            path=Path(output)
            path.mkdir(parents=True,exist_ok=True)
            self.assertTrue(widget.grab().save(str(path/(name+".png"))))

    def open_menu(self):
        self.quick.refresh(self.snap)
        self.assertTrue(self.quick.button.isVisible())
        self.click(self.quick.button)
        self.assertTrue(self.quick.panel.isVisible())
        return self.quick.panel

    def test_default_enter_hotspot_no_double_local_and_no_focus(self):
        self.quick.refresh(self.snap)
        trigger=self.quick.button
        scope=trigger._local_cursor_scope
        self.enter(trigger)
        self.assertTrue(scope.marker.isVisible())
        self.assertEqual(trigger.cursor().shape(),Qt.CursorShape.BlankCursor)
        self.shot(trigger,"trigger")
        self.click(trigger)
        p=self.quick.panel
        QApplication.sendEvent(trigger,QEvent(QEvent.Type.Leave))
        self.assertFalse(scope.marker.isVisible())
        self.assertEqual(trigger.cursor().shape(),Qt.CursorShape.ArrowCursor)
        child=p.actions["display"]
        child.setCursor(Qt.CursorShape.PointingHandCursor)
        gp=self.enter(child)
        scope=p._local_cursor_scope
        m=scope.marker
        self.assertTrue(m.isVisible())
        self.assertEqual(m.pos()+m.hotspot(),p.mapFromGlobal(gp))
        self.assertEqual(child.cursor().shape(),Qt.CursorShape.BlankCursor)
        self.assertEqual(p.cursor().shape(),Qt.CursorShape.BlankCursor)
        self.assertIs(p.childAt(p.mapFromGlobal(gp)),child)
        self.assertTrue(m.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertFalse(m.hasFocus())
        self.assertTrue(p.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertTrue(p.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertEqual(p.focusPolicy(),Qt.FocusPolicy.NoFocus)
        self.assertEqual(child.focusPolicy(),Qt.FocusPolicy.NoFocus)
        self.assertIsNone(QApplication.overrideCursor())
        self.assertFalse(scope.findChildren(QTimer))
        child.setCursor(Qt.CursorShape.CrossCursor)
        self.assertEqual(child.cursor().shape(),Qt.CursorShape.BlankCursor)
        child.setCursor(Qt.CursorShape.PointingHandCursor)
        self.assertEqual(child.cursor().shape(),Qt.CursorShape.BlankCursor)
        self.shot(p,"menu-enter")
        # Leaving a child does not close the menu or blank the pointer.
        QApplication.sendEvent(child,QEvent(QEvent.Type.Leave))
        self.assertTrue(m.isVisible())
        gp=self.enter(p.title)
        self.assertEqual(m.pos()+m.hotspot(),p.mapFromGlobal(gp))
        edge=p.rect().bottomRight()
        self.enter(p,edge)
        self.assertEqual(m.pos()+m.hotspot(),edge)
        intersection=p.rect().intersected(m.geometry())
        self.assertGreaterEqual(intersection.width(),16)
        self.assertGreaterEqual(intersection.height(),22)
        self.shot(p,"edge-pointer")
        QApplication.sendEvent(p,QEvent(QEvent.Type.Leave))
        self.assertFalse(m.isVisible())
        self.assertTrue(p.isVisible())
        self.assertEqual(child.cursor().shape(),Qt.CursorShape.PointingHandCursor)
        self.assertEqual(p.cursor().shape(),Qt.CursorShape.ArrowCursor)
        self.enter(child)
        self.click(child)
        self.assertTrue(p.actions["overlay"].isVisible())
        self.enter(p.actions["overlay"])
        self.shot(p,"display")
        self.click(p.actions["overlay"])
        self.assertFalse(self.hub.db.overlay_enabled)
        self.assertIn("꺼짐",p.actions["overlay"].text())
        self.quick.refresh(self.snap)
        self.assertTrue(p.isVisible())
        self.enter(p.close_button)
        self.click(p.close_button)
        self.assertFalse(m.isVisible())
        self.assertFalse(p.isVisible())
        self.assertEqual(p.cursor().shape(),Qt.CursorShape.ArrowCursor)
        self.quick.toggle()
        self.enter(p.title)
        self.foreground=8
        self.quick.refresh(self.snap)
        self.assertFalse(m.isVisible())
        self.assertFalse(p.isVisible())
        self.assertIsNone(QApplication.overrideCursor())

    def test_reflow_deactivate_and_reenter(self):
        p=self.open_menu()
        scope=p._local_cursor_scope
        gp=self.enter(p.title)
        p.move(p.pos()+QPoint(2,2))
        self.assertEqual(scope.marker.pos()+scope.marker.hotspot(),p.mapFromGlobal(gp))
        QApplication.sendEvent(p,QEvent(QEvent.Type.WindowDeactivate))
        self.assertFalse(scope.marker.isVisible())
        self.assertEqual(p.cursor().shape(),Qt.CursorShape.ArrowCursor)
        self.enter(p.title)
        self.assertTrue(scope.marker.isVisible())
        self.quick.refresh(self.snap)
        self.assertTrue(scope.marker.isVisible())
        self.view=Viewport(7,(0,0,1280,720),(0,0,1280,720),1.)
        self.quick.refresh(self.snap)
        self.assertFalse(scope.marker.isVisible())
        self.assertFalse(p.isVisible())

    def test_filter_viewport_and_scrollbar_pointer(self):
        # Exercise the real list/scrollbar children, not only direct buttons.
        self.hub.db.get_filter_state=lambda:{"active_groups":[],"selected_kibo_species":[],"selected_collect_items":[]}
        self.hub.db.kibo_species_by_area={}
        self.hub.db.collect_items_by_area={}
        p=self.open_menu()
        self.click(p.actions["filter"])
        self.assertTrue(p.filter_box.isVisible())
        m=p._local_cursor_scope.marker
        viewport=p.filter_list.viewport()
        self.enter(viewport)
        self.assertTrue(m.isVisible())
        self.assertEqual(viewport.cursor().shape(),Qt.CursorShape.BlankCursor)
        bar=p.filter_list.verticalScrollBar()
        self.assertTrue(bar.isVisible())
        gp=self.enter(bar)
        self.assertEqual(m.pos()+m.hotspot(),p.mapFromGlobal(gp))
        self.assertEqual(bar.cursor().shape(),Qt.CursorShape.BlankCursor)
        self.shot(p,"filter-scrollbar")
        self.enter(p.filter_title)
        self.shot(p,"filter-title")
        local=viewport.rect().center()
        gp=viewport.mapToGlobal(local)
        wheel=QWheelEvent(QPointF(local),QPointF(gp),QPoint(),QPoint(0,-120),
                          Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,
                          Qt.ScrollPhase.NoScrollPhase,False)
        before=bar.value()
        QApplication.sendEvent(viewport,wheel)
        self.assertGreater(bar.value(),before)
        self.assertEqual(m.pos()+m.hotspot(),p.mapFromGlobal(gp))
        QApplication.sendEvent(p,QEvent(QEvent.Type.Leave))
        self.assertFalse(m.isVisible())
        self.assertNotEqual(viewport.cursor().shape(),Qt.CursorShape.BlankCursor)
        self.assertTrue(p.filter_box.isVisible())
        self.assertIsNotNone(self.quick.filter_draft)
        self.enter(p.close_button)
        self.click(p.close_button)
        self.assertFalse(m.isVisible())

    def test_small_viewport_scroll_and_existing_recovery(self):
        self.view=Viewport(7,(0,0,640,360),(0,0,427,240),1.5)
        self.snap.viewport_screen_rect=self.view.physical
        p=self.open_menu()
        # A compact page that fully fits should not be required to scroll.
        if p.scroll.widget().height()>p.scroll.viewport().height():
            self.assertGreater(p.scroll.verticalScrollBar().maximum(),0)
        else:
            for action in p.actions.values():
                if action.isVisible():
                    self.assertTrue(p.scroll.viewport().rect().contains(QRect(action.mapTo(p.scroll.viewport(),QPoint(0,0)),action.size())))
        self.assertTrue(QRect(*self.view.logical).contains(p.geometry()))
        self.assertTrue(p.close_button.isVisible())
        self.enter(p.actions["display"])
        self.shot(p,"compact-home")
        self.click(p.actions["display"])
        self.click(p.actions["overlay"])
        self.assertFalse(self.hub.db.overlay_enabled)
        self.quick.refresh(self.snap)
        self.assertTrue(p.isVisible())
        self.assertTrue(self.quick.button.isVisible())
        # Back/recovery remain reachable at a small logical viewport.
        p.scroll.ensureWidgetVisible(p.actions["back"])
        self.app.processEvents()
        self.assertTrue(p.scroll.viewport().rect().contains(
            QRect(p.actions["back"].mapTo(p.scroll.viewport(),QPoint()),p.actions["back"].size())))
        self.enter(p.actions["back"])
        self.shot(p,"compact-display-scrolled")
        self.click(p.actions["back"])
        p.scroll.ensureWidgetVisible(p.actions["recovery"])
        self.app.processEvents()
        self.enter(p.actions["recovery"])
        self.shot(p,"compact-recovery")
        self.click(p.actions["recovery"])
        self.hub.open_tracking_recovery.assert_not_called()
        QTest.qWait(110)
        self.hub.open_tracking_recovery.assert_called_once()
        self.hub.restore.assert_called_once()
        self.assertFalse(p.isVisible())
        self.assertFalse(p._local_cursor_scope.marker.isVisible())

    def test_native_opt_out_and_binding_loss(self):
        with patch.dict(os.environ,{"AP_QUICK_PANEL_SOFT_CURSOR":"0"}):
            p=self.open_menu()
            self.enter(p.title)
            self.assertFalse(hasattr(p,"_local_cursor_scope"))
            self.assertEqual(p.cursor().shape(),Qt.CursorShape.ArrowCursor)
            self.hub.engine.capture.last_hwnd=8
            self.quick.refresh(self.snap)
            self.assertFalse(p.isVisible())
            self.assertFalse(self.quick.button.isVisible())


if __name__=="__main__":
    unittest.main()
