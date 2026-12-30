"""Bounded isolated preference and start safety tests."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
from ap_map_overlay.manual_warp_preferences import confirmed_warps,remember_warps,unknown_route_warps
from ap_map_overlay.public_route_catalog_dialog import activate_route_ui

class WarpPreferencesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(TemporaryDirectory(prefix="warp-pref-")))
        self.db=NS(active_profile_id="default",profile_revision=1,state_file=self.tmp/"state.json",
                   poi_by_id={"w":NS(category="teleport",area_id=100000),
                              "v":NS(category="teleport",area_id=101000)})
        self.route={"region":100000,"strokes":[],"provenance":{"manual_warps":[{"warp_id":"w","warp_name":"warp"}]}}
    def test_region_profile_and_filter(self):
        self.assertTrue(remember_warps(self.db,100000,("w",),{"w"}))
        self.assertTrue(remember_warps(self.db,101000,("v",),{"v"}))
        self.assertEqual(confirmed_warps(self.db,100000),("w",))
        self.assertEqual(confirmed_warps(self.db,101000),("v",))
        self.assertEqual(confirmed_warps(self.db,100000,set()),())
        self.db.active_profile_id="a"*32
        self.assertEqual(confirmed_warps(self.db,100000),())
        self.db.active_profile_id="default"
        self.assertEqual(unknown_route_warps(self.db,self.route),())
        self.assertFalse(remember_warps(self.db,100000,("v",),{"w"}))
        self.assertEqual(confirmed_warps(self.db,100000),("w",))
        self.assertTrue(remember_warps(self.db,100000,(),{"w"}))
        self.assertEqual(unknown_route_warps(self.db,self.route),("w",))
    def test_start_confirm_only_for_unknown_or_existing_active(self):
        gps=NS(_db=self.db,get_snapshot=lambda:NS(waypoints=(),active=False))
        token={"requires_one_pass":False,"requires_coordinate_only":False,"requires_manual_warps":True,
               "vertices":2,"strokes":1,"goal_count":1,"anchor_count":1}
        ask=Mock(return_value=False)
        with patch("ap_map_overlay.exact_route_import.prepare_exact_import",return_value=token),patch("ap_map_overlay.manual_warp_route.has_manual_warp_metadata",return_value=True),patch("ap_map_overlay.exact_route_import.confirm_exact_import",return_value=("started",None)) as start:
            self.assertIsNone(activate_route_ui(None,gps,self.route,"test",confirm=ask,direct=True))
            ask.assert_called_once();self.assertTrue(ask.call_args.kwargs["requires_manual_warps"]);start.assert_not_called()
            self.assertTrue(remember_warps(self.db,100000,("w",),{"w"}))
            ask.reset_mock()
            self.assertEqual(activate_route_ui(None,gps,self.route,"test",confirm=ask,direct=True),"started")
            ask.assert_not_called();start.assert_called_once()
            gps.get_snapshot=lambda:NS(waypoints=(1,),active=True)
            self.assertIsNone(activate_route_ui(None,gps,self.route,"test",confirm=ask,direct=True))
            ask.assert_called_once();self.assertNotIn("requires_manual_warps",ask.call_args.kwargs)
            self.assertEqual(start.call_count,1)
