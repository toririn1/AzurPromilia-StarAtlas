"""Offscreen tests of manual timer UI; no live game or capture."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from PyQt6.QtWidgets import QApplication
from ap_map_overlay.farm_timer_dialog import FarmTimerDialog
from ap_map_overlay.farm_timer import TimerStore
from ap_map_overlay.workspace_windows import configure_workspace

class FarmTimerDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def test_manual_record_and_idle_timer(self):
        folder=Path(self.enterContext(TemporaryDirectory(prefix="farm-timer-ui-")))
        path=folder/"farm-timers.json"
        db=NS(active_profile_id="default",profile_revision=1,poi_by_id={
            "p":NS(area_id=100000,category="capturable_kibo",species=("alpha",),tier="normal")})
        wp=NS(uid="a",poi_id="p",area_id=100000,world_x=1.,world_z=2.,warp_anchor_id=None,label="alpha")
        route=NS(route_id="example",waypoints=(wp,),active_idx=0)
        gps=NS(get_snapshot=lambda:route)
        d=FarmTimerDialog(db,gps,path)
        configure_workspace(d)
        try:
            self.assertFalse(path.exists())
            self.assertFalse(d.tick.isActive())
            d.show();self.app.processEvents();self.assertTrue(d.tick.isActive())
            d.capture.click();self.assertTrue(path.exists())
            self.assertEqual(TimerStore(path).current(d._target()).action,"capture")
            d.community.click();d.kill.click()
            self.assertEqual(TimerStore(path).current(d._target()).source,"community")
            d.hide();self.app.processEvents();self.assertFalse(d.tick.isActive())
            db.profile_revision=2
            before=path.read_bytes();d.record("kill");self.assertEqual(before,path.read_bytes())
        finally:d.close();d.deleteLater()
