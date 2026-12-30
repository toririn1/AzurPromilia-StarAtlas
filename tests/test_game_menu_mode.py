import os,sys,unittest,json,hashlib,subprocess,importlib.abc,importlib.util,tempfile
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace as S
repo=Path(__file__).resolve().parents[1];os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from ap_map_overlay import app_meta,game_menu_mode,control_hub_window as control,workshop_client,ui_text_scale
from ap_map_overlay.map_quick_tools import MapQuickTools
from ap_map_overlay.font_ko import install_application_font
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QSystemTrayIcon
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator
from ap_map_overlay.capture_visibility import CaptureVisibilityPreference
import test_map_quick_tools as qfix
class Mode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);cls.app.setQuitOnLastWindowClosed(False);assert install_application_font(cls.app)
    def setUp(self):self.state=Path(self.enterContext(tempfile.TemporaryDirectory()));self.enterContext(patch.object(app_meta,'state_dir',lambda:self.state));self.enterContext(patch('socket.socket',side_effect=AssertionError('network forbidden')))
    def test_preference_and_corruption(self):
        self.assertEqual(game_menu_mode.load_game_menu_mode(),'named');self.assertTrue(game_menu_mode.save_game_menu_mode('icon'));self.assertEqual(game_menu_mode.load_game_menu_mode(),'icon');self.assertFalse(game_menu_mode.save_game_menu_mode('bad'));(self.state/'game_menu_mode.txt').write_bytes(b'invalid');self.assertEqual(game_menu_mode.load_game_menu_mode(),'named')
    def test_actual_game_menu_actions(self):
        qfix.MapQuickTests.setUp(self);self.quick.dispose();game_menu_mode.save_game_menu_mode('label');self.quick=MapQuickTools(self.hub,read_view=lambda _:self.view,read_foreground=lambda:self.foreground,clock=lambda:self.now,global_menu=True);self.addCleanup(self.quick.dispose);self.snap.mode='overworld';self.hub.db.profile_revision=1;self.quick.refresh(self.snap);self.assertTrue(self.quick.button.isVisible());QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton);self.quick.action('display');QTest.mouseClick(self.quick.panel.actions['menu_style'],Qt.MouseButton.LeftButton);self.assertEqual(self.quick.launcher_mode,'icon');self.assertEqual(self.quick.button.text(),'');self.assertTrue(self.quick.button.icon().isNull());self.assertEqual(self.quick.button.width(),225);self.app.processEvents();QTest.mouseClick(self.quick.button.direct_buttons['menu'],Qt.MouseButton.LeftButton);self.quick.action('display');QTest.mouseClick(self.quick.panel.actions['menu_hide'],Qt.MouseButton.LeftButton);self.assertTrue(self.quick.set_launcher_mode('hidden'));self.quick.refresh(self.snap);self.assertFalse(self.quick.button.isVisible());self.assertTrue(self.quick.set_launcher_mode('icon'));self.assertTrue(self.quick.button.isVisible());self.foreground=8;self.quick.refresh(self.snap);self.assertFalse(self.quick.button.isVisible());self.hub.set_option.assert_not_called()
    def test_real_hub_restore_and_route_unchanged(self):
        self.enterContext(patch.dict(os.environ,{'AP_COMPACT_HOME':'1','AP_FLOATING_MENU':'1','AP_DISABLE_RELEASE_NOTES':'1','AP_DISABLE_UPDATE_CHECK':'1'}));self.enterContext(patch.object(ui_text_scale,'_current',100));self.enterContext(patch.object(workshop_client,'_private_access',None));self.enterContext(patch.object(control.DesktopGameWindowCapture,'list_candidate_windows',side_effect=AssertionError('capture forbidden')));workshop_client.configure_private_access(self.state/'workshop.json');db=MapDatabase(state_file=self.state/'progress.json');gps=GpsNavigator(db,self.state/'gps.json');gps.add_waypoint_world(100000,10,10);gps.add_waypoint_world(100000,20,20);gps.set_active_index(1);gps.set_paused(True);before=gps.get_snapshot();filters=db.get_filter_state();self.enterContext(patch.object(QSystemTrayIcon,'isSystemTrayAvailable',return_value=True));self.enterContext(patch.object(QSystemTrayIcon,'show',return_value=None));h=control.ControlHubWindow(db,None,gps,tray_enabled=True,show_startup_notes=False,capture_preference=CaptureVisibilityPreference(self.state/'visibility.json'));self.addCleanup(h.close)
        for timer in (h.timer,h.startup_check,h.startup_notes_timer,h._opacity_save,h._pick_fg_timer):timer.stop()
        h.show();h._compact_home.display.click();self.app.processEvents();btn=h.game_menu_mode_buttons;self.assertTrue(btn['named'].isChecked());btn['collapsed'].click();self.assertTrue(btn['collapsed'].isChecked());btn['icon'].click();self.assertTrue(btn['icon'].isChecked());btn['hidden'].click();self.assertTrue(btn['hidden'].isChecked());self.assertTrue(h.tray_game_menu_action.isVisible());h.tray_game_menu_action.trigger();self.assertFalse(h.tray_game_menu_action.isVisible());self.assertTrue(btn['named'].isChecked());btn['hidden'].click();btn['icon'].click();self.assertTrue(btn['icon'].isChecked());self.assertEqual(gps.get_snapshot(),before);self.assertEqual(db.get_filter_state(),filters);self.assertEqual(game_menu_mode.load_game_menu_mode(),'icon');self.app.processEvents()
if __name__=='__main__':unittest.main(verbosity=2)