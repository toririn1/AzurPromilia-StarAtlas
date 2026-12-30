"""Tiny filter recovery, real Qt clicks with synthetic state and viewport."""
from pathlib import Path
import os,unittest
from types import SimpleNamespace as S
from unittest.mock import Mock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from ap_map_overlay.map_quick_tools import MapQuickTools
from ap_map_overlay import ui_text_scale
from ap_map_overlay.alert_drag_editor import Viewport
from ap_map_overlay.font_ko import install_application_font
from PyQt6.QtCore import Qt,QPoint,QPointF,QRect
from PyQt6.QtGui import QEnterEvent
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
import test_map_quick_tools as fixture

class TinyRecovery(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    fixture.MapQuickTests.setUpClass.__func__(cls)
    install_application_font(cls.app)
    cls.app.setQuitOnLastWindowClosed(False)
 def setUp(self):
    fixture.MapQuickTests.setUp(self)
    self.enterContext(patch.object(ui_text_scale,"_current",150))
    db=self.hub.db;db.profile_revision=1
    self.state={"active_groups":["capturable_kibo"],"selected_kibo_species":["other"],"selected_collect_items":[]}
    db.kibo_species_by_area={1:[{"name":"local_a","name_ko":"로컬 키보","count":2}],2:[{"name":"other","name_ko":"다른 지역","count":1}]}
    db.collect_items_by_area={1:[{"name":"herb","name_ko":"약초","count":2}]}
    db.get_filter_state=lambda:{k:list(v) for k,v in self.state.items()}
    db.update_filters=Mock(side_effect=lambda **kw:self.state.update(kw))
    db.set_group_enabled=Mock()
    self.hub.route_action=Mock(side_effect=lambda fn,*a,**k:(fn(*a,**k),True)[1])
    self.snap.big_map_view=S(area_id=1)
 def start(self,w,h,global_menu):
    self.quick.dispose()
    self.quick=MapQuickTools(self.hub,read_view=lambda _:self.view,read_foreground=lambda:self.foreground,clock=lambda:self.now,global_menu=global_menu)
    self.addCleanup(self.quick.dispose)
    self.view=Viewport(7,(0,0,round(w*1.5),round(h*1.5)),(0,0,w,h),1.5)
    self.snap.viewport_screen_rect=self.view.physical
    self.quick.refresh(self.snap)
    self.assertTrue(self.quick.button.isVisible())
    QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton)
    p=self.quick.panel;self.app.processEvents()
    self.assertTrue(p.isVisible())
    p.scroll.ensureWidgetVisible(p.actions["filter"]);self.app.processEvents()
    self.click(p.actions["filter"])
    return p
 def click(self,w):
    self.assertTrue(w.isVisible() and w.isEnabled())
    QTest.mouseClick(w,Qt.MouseButton.LeftButton);self.app.processEvents()
 def untouched(self):
    self.hub.db.update_filters.assert_not_called()
    self.hub.db.set_group_enabled.assert_not_called()
    self.hub.route_action.assert_not_called()
    self.assertEqual(self.state,{"active_groups":["capturable_kibo"],"selected_kibo_species":["other"],"selected_collect_items":[]})
 def screenshot(self,p,name):
    output=os.environ.get("RECOVERY_QA_OUTPUT")
    if not output:return
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    self.assertTrue(p.grab().save(str(out/(name+".png"))))
 def assert_recovery(self,p):
    self.assertTrue(p.isVisible())
    self.assertTrue(self.quick._filter_recovery)
    self.assertIsNone(self.quick.filter_draft)
    self.assertFalse(p.filter_box.isVisible())
    self.assertEqual(p.title.text(),"필터 공간 부족")
    self.assertEqual(p.actions["filter"].text(),"전체 지도 표시 설정")
    self.assertIn("지역",p.filter_recovery_note.text())
    self.assertTrue(p.filter_recovery_note.isVisible())
    self.assertTrue(QRect(*self.view.logical).contains(p.geometry()),p.geometry())
    for w in (p.title,p.close_button,p.actions["filter"],p.filter_recovery_note):
        self.assertTrue(p.rect().contains(QRect(w.mapTo(p,QPoint()),w.size())),(w.text(),w.geometry(),p.geometry()))
        self.assertGreaterEqual(w.width(),w.fontMetrics().horizontalAdvance(w.text()),w.text())
        self.assertGreaterEqual(w.height(),w.fontMetrics().height(),w.text())
    self.assertTrue(p.scroll.viewport().rect().contains(QRect(p.actions["filter"].mapTo(p.scroll.viewport(),QPoint()),p.actions["filter"].size())))
    self.assertFalse(p.scroll.horizontalScrollBar().isVisible())
    self.assertTrue(p.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
    self.assertIsNone(QApplication.overrideCursor())
    self.untouched()
    self.hub.restore.assert_not_called();self.hub.select_page.assert_not_called()
 def test_tiny_actual_click_and_recovery_action(self):
    for global_menu in (False,True):
        for w,h in ((400,210),(400,190),(360,180),(320,180)):
            with self.subTest(global_menu=global_menu,w=w,h=h):
                self.hub.restore.reset_mock();self.hub.select_page.reset_mock()
                p=self.start(w,h,global_menu)
                self.assert_recovery(p)
                self.quick.refresh(self.snap);self.app.processEvents()
                self.assert_recovery(p)
                btn=p.actions["filter"]
                pt=btn.rect().center();gp=btn.mapToGlobal(pt)
                QApplication.sendEvent(btn,QEnterEvent(QPointF(pt),QPointF(btn.mapTo(p,pt)),QPointF(gp)))
                marker=p._local_cursor_scope.marker
                self.assertTrue(marker.isVisible())
                self.assertEqual(marker.pos()+marker.hotspot(),p.mapFromGlobal(gp))
                self.screenshot(p,("global" if global_menu else "local")+f"-{w}x{h}")
                self.click(btn)
                self.hub.restore.assert_called_once();self.hub.select_page.assert_called_once_with("layers")
                self.assertFalse(p.isVisible());self.assertFalse(marker.isVisible())
                self.untouched()
 def test_normal_compact_regional_global_scope(self):
    for global_menu in (False,True):
        with self.subTest(global_menu=global_menu):
            p=self.start(427,240,global_menu)
            self.assertTrue(p.filter_box.isVisible())
            self.assertFalse(self.quick._filter_recovery)
            self.click(p.filter_tabs["kibo"])
            rows={p.filter_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(p.filter_list.count())}
            self.assertEqual(rows,{"local_a","other"} if global_menu else {"local_a"})
            self.screenshot(p,("global" if global_menu else "local")+"-normal")
            self.click(p.filter_back)
            self.assertFalse(p.filter_box.isVisible());self.untouched()
 def test_context_and_cancel_never_open_settings(self):
    p=self.start(320,180,False);self.assert_recovery(p)
    self.snap.big_map_view=S(area_id=2)
    self.click(p.actions["filter"])
    self.assertFalse(p.isVisible());self.assertFalse(self.quick._filter_recovery)
    self.hub.restore.assert_not_called();self.untouched()
    self.snap.big_map_view=S(area_id=1)
    p=self.start(320,180,True);self.assert_recovery(p)
    self.hub.db.profile_revision+=1
    self.click(p.actions["filter"])
    self.assertFalse(p.isVisible())
    self.hub.restore.assert_not_called();self.untouched()
    p=self.start(320,180,True);self.assert_recovery(p)
    self.click(p.close_button)
    self.assertFalse(p.isVisible());self.assertFalse(self.quick._filter_recovery)
    self.click(self.quick.button)
    self.assertEqual(p.actions["filter"].text(),"표시 항목")
    self.hub.restore.assert_not_called();self.untouched()
    p=self.start(320,180,False);self.assert_recovery(p)
    self.view=Viewport(7,(0,0,600,285),(0,0,400,190),1.5)
    self.snap.viewport_screen_rect=self.view.physical
    self.click(p.actions["filter"])
    self.assertFalse(p.isVisible());self.assertFalse(self.quick._filter_recovery)
    self.hub.restore.assert_not_called();self.untouched()
    p=self.start(320,180,False);self.assert_recovery(p)
    self.foreground=8;self.quick.refresh(self.snap)
    self.assertFalse(p.isVisible());self.assertFalse(self.quick._filter_recovery)
    self.hub.restore.assert_not_called();self.untouched()
