import os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import Mock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication,QWidget,QVBoxLayout,QComboBox,QPushButton,QLabel
from ap_map_overlay.database import MapProjection
from ap_map_overlay.gps_router import GpsNavigator
from ap_map_overlay.control_hub_window import ControlHubWindow

class RecentGuidanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="recent-guidance-")))
        self.path=self.root/"gps.json";projection=MapProjection(1000,1000,500,500,0,0,0)
        self.db=S(areas={101000:S(projection=projection)},pois_by_area={},poi_by_id={},is_done=lambda _:False,
                  gps_follow_mode="strict",minimap_lane_enabled=True)
        self.gps=GpsNavigator(self.db,self.path)
        self.gps.add_waypoint_world(101000,0,0);self.gps.add_waypoint_world(101000,100,0)

    def completed(self):
        self.gps.skip_current_waypoint();self.gps.skip_current_waypoint()
        self.assertTrue(self.gps.get_snapshot().completed)
        return self.gps.get_snapshot()

    def test_closed_completed_replay_archive_kept_and_explicit(self):
        completed=self.completed();closed=self.gps.stop_guidance(route_id=completed.route_id)
        frozen=self.path.read_bytes();self.gps=GpsNavigator(self.db,self.path)
        self.assertEqual(self.gps.get_snapshot(),closed);self.assertEqual(self.path.read_bytes(),frozen)
        with self.assertRaises(ValueError):self.gps.replay_completed_guidance(completed.route_id,gps_version=closed.gps_version-1)
        self.assertEqual(self.path.read_bytes(),frozen)
        new=self.gps.replay_completed_guidance(completed.route_id,gps_version=closed.gps_version)
        self.assertEqual(new.saved_routes,closed.saved_routes)
        self.assertEqual(new.waypoints,completed.waypoints)
        self.assertEqual(new.active_idx,0);self.assertTrue(new.guidance_active)
        self.assertNotEqual(new.route_id,completed.route_id)
        self.assertFalse(new.repeat_enabled)
        self.assertEqual(GpsNavigator(self.db,self.path).get_snapshot(),new)

    def test_current_completed_replay_single_write_and_failure(self):
        old=self.completed();frozen=self.path.read_bytes()
        with patch("ap_map_overlay.gps_router.os.replace",side_effect=OSError("write failed")):
            with self.assertRaises(OSError):self.gps.replay_completed_guidance(old.route_id,gps_version=old.gps_version)
        self.assertEqual(self.gps.get_snapshot(),old);self.assertEqual(self.path.read_bytes(),frozen)
        n=self.gps.replay_completed_guidance(old.route_id,gps_version=old.gps_version)
        self.assertEqual(n.saved_routes[-1],old.as_saved());self.assertEqual(n.active_idx,0)

    def test_widgets_show_recent_and_click_real_handler(self):
        old=self.completed();closed=self.gps.stop_guidance(route_id=old.route_id)
        win=QWidget();layout=QVBoxLayout(win)
        layout.addWidget(QWidget());quick=QWidget();card=QWidget();layout.addWidget(quick);layout.addWidget(card)
        column=QVBoxLayout(card)
        h=S(gps=self.gps,last_gps=-1,home_col=layout,current_card=card,quick_card=quick,
            route_select=QComboBox(),route_action_panel=QWidget(),current_route=QLabel(),refresh_daily_quick=Mock())
        column.addWidget(h.route_select);column.addWidget(h.current_route);column.addWidget(h.route_action_panel)
        actions=QVBoxLayout(h.route_action_panel)
        for key in ("stop_route_btn","resume_saved_btn","skip","pause_route_btn","repeat_route_btn",
                    "guidance_export_btn","restart","delete"):
            b=QPushButton();setattr(h,key,b);actions.addWidget(b)
        h.replay=h.restart
        h.route_action=lambda action,*args,**kw: action(*args,**kw)
        h.resume_saved_btn.clicked.connect(lambda:ControlHubWindow.resume_saved_guidance(h))
        win.show();self.app.processEvents()
        frozen=self.path.read_bytes()
        ControlHubWindow._refresh_guidance_cards(h,closed)
        self.app.processEvents()
        self.assertEqual(layout.indexOf(card),1);self.assertTrue(h.resume_saved_btn.isVisible())
        self.assertEqual(h.resume_saved_btn.text(),"다시 안내")
        self.assertIn("완료 2/2",h.current_route.text())
        self.assertIn("플리스 성방",h.route_select.itemText(1))
        self.assertEqual(h.route_select.itemData(1),old.route_id)
        self.assertEqual(self.path.read_bytes(),frozen)
        h.resume_saved_btn.click()
        new=self.gps.get_snapshot()
        self.assertTrue(new.active);self.assertEqual(new.active_idx,0)
        self.assertEqual(new.saved_routes,closed.saved_routes)
        win.close();win.deleteLater()
