import os
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PyQt6.QtCore import Qt,QRect,QPoint
from PyQt6.QtTest import QTest
from ap_map_overlay.alert_drag_editor import Viewport
from ap_map_overlay.map_quick_tools import MapQuickTools
import test_map_quick_tools as fixture


class DirectToolbarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):fixture.MapQuickTests.setUpClass.__func__(cls)
    def setUp(self):
        fixture.MapQuickTests.setUp(self)
        self.quick.dispose()
        self.enterContext(patch("ap_map_overlay.map_quick_tools.load_game_menu_mode",return_value="icon"))
        self.enterContext(patch("ap_map_overlay.map_quick_tools.save_game_menu_mode",return_value=True))
        self.quick=MapQuickTools(self.hub,read_view=lambda hwnd:self.view,read_foreground=lambda:self.foreground,clock=lambda:self.now,global_menu=True)
        self.addCleanup(self.quick.dispose)
        self.snap.mode="overworld";self.snap.big_map_view=None
        self.hub.toggle_floating_map=Mock();self.hub.toggle_route_pause=Mock()
        db=self.hub.db;db.profile_revision=1;db.kibo_species_by_area={};db.collect_items_by_area={}
        db.get_filter_state=lambda:{"active_groups":[],"selected_kibo_species":[],"selected_collect_items":[]}
    def click(self,key):
        child=self.quick.button.direct_buttons[key];self.assertTrue(child.isVisible())
        QTest.mouseClick(child,Qt.MouseButton.LeftButton);self.app.processEvents()
    def test_one_click_tools_visibility_and_mode_recovery(self):
        self.quick.refresh(self.snap);self.app.processEvents()
        b=self.quick.button;panel=self.quick.panel
        self.assertEqual(b.width(),188);self.assertFalse(panel.isVisible())
        for child in b.direct_buttons.values():
            self.assertTrue(child.isVisible());self.assertTrue(b.rect().contains(QRect(child.mapTo(b,QPoint()),child.size())))
            self.assertFalse(child.icon().isNull());self.assertTrue(child.toolTip())
        path=os.environ.get("STARATLAS_TOOLBAR_TEST_SCREEN")
        if path:self.assertTrue(b.grab().save(path))
        self.click("map");self.hub.toggle_floating_map.assert_called_once();self.assertFalse(panel.isVisible())
        self.click("filter");self.assertTrue(panel.isVisible());self.assertTrue(panel.filter_box.isVisible())
        self.click("routes");self.assertTrue(panel.isVisible());self.assertEqual(self.quick.menu_page,"routes")
        self.click("position");self.hub._open_alert_drag.assert_called_once();self.assertFalse(b.isVisible())
        self.quick.refresh(self.snap);self.click("menu");self.assertTrue(panel.isVisible())
        self.assertTrue(self.quick.set_launcher_mode("label"));self.assertEqual(b.width(),108)
        self.assertTrue(all(c.isHidden() for c in b.direct_buttons.values()))
        self.assertTrue(self.quick.set_launcher_mode("hidden"));self.assertFalse(b.isVisible())
        self.assertTrue(self.quick.set_launcher_mode("icon"));self.assertTrue(b.isVisible());self.assertEqual(b.width(),188)
        self.foreground=8;self.quick.refresh(self.snap);self.assertFalse(b.isVisible())
    def test_tiny_view_falls_back_to_single_icon(self):
        self.view=Viewport(7,(0,0,390,300),(0,0,260,200),1.5)
        self.snap.viewport_screen_rect=self.view.physical
        self.quick.refresh(self.snap);self.app.processEvents()
        self.assertTrue(self.quick.button.isVisible());self.assertEqual(self.quick.button.width(),44)
        self.assertTrue(all(c.isHidden() for c in self.quick.button.direct_buttons.values()))


if __name__=="__main__":unittest.main()
