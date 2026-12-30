"""App-owned text scaling tests; Qt offscreen only, no game/capture/network."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
os.environ["AP_DISABLE_UPDATE_CHECK"]="1"
os.environ["AP_DISABLE_RELEASE_NOTES"]="1"
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication,QWidget,QPushButton,QLabel,QVBoxLayout,QListWidget
from PyQt6.QtCore import QSize,Qt
from ap_map_overlay import ui_text_scale as scale
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay import app_meta,control_hub_window as control,workshop_client
from ap_map_overlay.capture_visibility import CaptureVisibilityPreference
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator

class TextScaleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["text-scale-offscreen"])
        install_application_font(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)
    def setUp(self):
        old=scale._current;scale._current=100
        self.addCleanup(setattr,scale,"_current",old)
    def test_persistence_qss_and_no_compound(self):
        with TemporaryDirectory() as td:
            p=Path(td)/"pref.json"
            self.assertEqual(scale.load_text_scale(p),100)
            self.assertTrue(scale.save_text_scale(140,p));self.assertEqual(scale.load_text_scale(p),140)
            self.assertFalse(scale.save_text_scale(999,p))
            self.assertEqual(scale.scale_qss("QLabel{font-size:14px; padding:4px;}",150),"QLabel{font-size:21px; padding:4px;}")
            w=QWidget();layout=QVBoxLayout(w);btn=QPushButton("알림 위치 편집");btn.setFixedHeight(28);layout.addWidget(btn)
            v=QListWidget();v.setIconSize(QSize(26,26));layout.addWidget(v)
            w.setStyleSheet("QWidget{font-size:14px;}");scale.register_window(w)
            appfont=self.app.font().toString()
            for percent in (150,100,120,150):
                scale.apply_window(w,percent)
                self.assertEqual(btn.font().pixelSize(),round(14*percent/100))
                self.assertEqual(v.iconSize().width(),round(26*percent/100))
                self.assertGreaterEqual(btn.height(),btn.fontMetrics().height())
            self.assertEqual(self.app.font().toString(),appfont)
            w.deleteLater()
    def test_real_mock_hub_builder_and_linked_selectors(self):
        with TemporaryDirectory() as td:
            state=Path(td);pref=CaptureVisibilityPreference(state/"capture_visibility.json")
            with patch.object(app_meta,"state_dir",lambda:state), patch.object(control.DesktopGameWindowCapture,"list_candidate_windows",side_effect=AssertionError("capture forbidden")), patch.object(control.DesktopGameWindowCapture,"capture_foreground_candidate",side_effect=AssertionError("capture forbidden")),patch("socket.socket",side_effect=AssertionError("network forbidden")):
                workshop_client.configure_private_access(state/"workshop_access.json")
                db=MapDatabase(state_file=state/"progress.json");db.auto_check_update=False
                gps=GpsNavigator(db,state/"gps.json")
                hub=control.ControlHubWindow(db,None,gps,tray_enabled=False,show_startup_notes=False,capture_preference=pref)
                for t in (hub.timer,hub.startup_check,hub.startup_notes_timer,hub._opacity_save,hub._pick_fg_timer):t.stop()
                hub.resize(1000,660);hub.show();self.app.processEvents()
                builder=hub.open_ai_route_direct();self.app.processEvents()
                catalog=hub.open_public_route_catalog();self.app.processEvents()
                hub.open_native_map();native=hub._native_map_dialog;self.app.processEvents()
                # Offscreen screen reports a small synthetic work area. Resize after
                # initial placement recovery to exercise requested logical layouts.
                hub.resize(1000,660);builder.resize(2560,1440)
                catalog.resize(1000,660);native.resize(1000,660);self.app.processEvents()
                before=gps.get_snapshot()
                try:
                    for p in (100,120,150,100):
                        selector=builder.text_scale_select;idx=selector.findData(p)
                        selector.setCurrentIndex(idx);selector.activated.emit(idx);self.app.processEvents()
                        for window in (hub,builder,catalog,native):
                            self.assertEqual(window.text_scale_select.currentData(),p)
                        self.assertEqual(hub.alert_drag_btn.font().pixelSize(),round(12*p/100))
                        self.assertEqual(builder.query.font().pixelSize(),round(13*p/100))
                        self.assertEqual(builder.matches.iconSize().width(),round(26*p/100))
                        self.assertGreaterEqual(hub.alert_drag_btn.height(),hub.alert_drag_btn.fontMetrics().height())
                        self.assertGreaterEqual(builder.query.height(),builder.query.fontMetrics().height())
                        self.assertTrue(hub.alert_drag_btn.isVisible())
                        for btn in (hub.alert_drag_btn,hub.global_map_btn,hub.global_connect_btn,hub.pin_btn):
                            self.assertGreaterEqual(btn.width(),btn.fontMetrics().horizontalAdvance(btn.text()),btn.text())
                        if builder.matches.count():
                            self.assertGreaterEqual(builder.matches.sizeHintForRow(0),builder.matches.fontMetrics().height())
                        output=os.environ.get("UI_SCALE_QA_PATH")
                        if output and p==120:
                            for name,window in (("hub",hub),("builder",builder)):
                                shot=window.grab()
                                if shot.width()>1600:shot=shot.scaledToWidth(1600,Qt.TransformationMode.SmoothTransformation)
                                self.assertTrue(shot.save(str(Path(output)/("ui-text-"+name+".png"))))
                        self.assertFalse(hub.toast_advanced_controls.isVisible())
                        self.assertEqual(gps.get_snapshot(),before)
                        print("DPR",hub.devicePixelRatioF(),"scale",p,"hub",hub.size().width(),hub.size().height(),"button/font",hub.alert_drag_btn.height(),hub.alert_drag_btn.font().pixelSize(),"builder/font",builder.query.font().pixelSize(),"icons",builder.matches.iconSize().width())
                    self.assertEqual(scale.load_text_scale(state/scale.PREF),100)
                finally:
                    builder.reject();catalog.reject();native.close();hub.close();self.app.processEvents()
if __name__=="__main__":unittest.main()
