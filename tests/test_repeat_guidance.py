"""Repeat guidance private mock GPS only; no live capture, inputs or progress writes."""
from types import SimpleNamespace as S
from unittest.mock import patch
import unittest
from ap_map_overlay.database import MapProjection
from ap_map_overlay.gps_router import GpsNavigator,GpsWaypoint,manual_warp_waypoint

class RepeatGuidanceTests(unittest.TestCase):
    def setUp(self):
        self.proj=MapProjection(1000,1000,500,500,0,0,0)
        x,y=self.proj.world_to_pixel(100,0)
        portal=S(id="portal",area_id=1,category="teleport",world_x=100.,world_z=0.,native_px=x,native_py=y,name_ko="Warp",name="warp")
        self.db=S(areas={1:S(projection=self.proj)},poi_by_id={"portal":portal},pois_by_area={},
                  is_done=lambda _:True,gps_follow_mode="strict",profile_revision=1)
        self.nav=GpsNavigator(self.db,None)
        self.t=100.
        self.enterContext(patch("ap_map_overlay.gps_router.time.perf_counter",lambda:self.t))
        self.nav._publish((self.wp("a",0,poi="a"),self.wp("b",50,poi="b")),0)
    def wp(self,uid,x,poi=None,seg=0):
        return GpsWaypoint(uid,1,x,0,*self.proj.world_to_pixel(x,0),poi_id=poi,segment_id=seg)
    def fix(self,x,*,advance=True,**kw):
        if advance:self.t+=.1
        return self.nav.update_player_position(1,x,0,observation_mono=self.t,**kw)
    def enable(self):
        s=self.nav.get_snapshot();self.nav.set_repeat_guidance(True,gps_version=s.gps_version,route_id=s.route_id)
    def test_default_off(self):
        self.fix(0);self.assertEqual(self.fix(50)["event"],"route_completed")
        self.assertTrue(self.nav.get_snapshot().completed)
    def test_loop_no_permanent_done_shortcut_and_fresh_move(self):
        self.enable()
        self.assertIsNone(self.fix(25,done_poi_ids={"a"}))
        self.fix(0);self.assertEqual(self.fix(50)["event"],"route_lap_completed")
        s=self.nav.get_snapshot();self.assertEqual((s.lap,s.active_idx),(2,0))
        self.assertIsNone(self.fix(0,advance=False))
        self.assertIsNone(self.fix(50))
        self.fix(0);self.assertEqual(self.fix(50)["event"],"route_lap_completed")
        self.assertEqual(self.nav.get_snapshot().lap,3)
        self.assertNotIn("repeat_enabled",self.nav.get_snapshot().to_api_dict(for_storage=True))
    def test_storage_equality_ignores_session_only_fields(self):
        from dataclasses import replace
        self.enable();self.fix(0);self.fix(50)
        active=self.nav.get_snapshot()
        self.assertTrue(active.repeat_enabled);self.assertEqual(active.lap,2)
        stored=replace(active,repeat_enabled=False,lap=1)
        self.assertEqual(active,stored)
        self.assertEqual(active.to_api_dict(for_storage=True),stored.to_api_dict(for_storage=True))
        self.assertNotEqual(active,replace(stored,active_idx=1))
    def test_update_repeat_handoff_requires_exact_persisted_route(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as d:
            p=Path(d)/"route.json";self.nav=GpsNavigator(self.db,p)
            self.nav._publish((self.wp("a",0),self.wp("b",50)),0);self.enable()
            self.fix(0);self.fix(50)
            self.assertTrue(self.nav.restart_ready())
            token=self.nav.update_resume_session();before=p.read_bytes()
            fresh=GpsNavigator(self.db,p);self.assertFalse(fresh.get_snapshot().repeat_enabled)
            self.assertFalse(fresh.restore_update_session({**token,"gps_version":token["gps_version"]+1}))
            self.assertTrue(fresh.restore_update_session(token))
            self.assertEqual(fresh.get_snapshot().lap,2);self.assertTrue(fresh.get_snapshot().repeat_enabled)
            self.assertEqual(p.read_bytes(),before)
            p.write_text("{}",encoding="utf8");self.assertFalse(self.nav.restart_ready())
    def test_free_repeat_rearms_first_point(self):
        from ap_map_overlay.feature_modules import override_modules
        self.db.gps_follow_mode="free"
        with override_modules(free_follow_compass=True):
            self.enable();self.fix(0);self.fix(50)
            self.assertEqual(self.nav.get_snapshot().lap,2)
            self.assertIsNone(self.fix(53))
            self.assertEqual(self.nav.get_snapshot().active_idx,0)
            self.fix(0);self.assertEqual(self.nav.get_snapshot().active_idx,1)
    def test_stop_pause_profile_and_shape(self):
        self.enable();self.nav.set_paused(True);self.assertIsNone(self.fix(0));self.nav.set_paused(False)
        self.fix(0);self.nav.stop_guidance();self.assertFalse(self.nav.get_snapshot().repeat_enabled)
        self.assertEqual(len(self.nav.get_snapshot().saved_routes[0].waypoints),2)
        self.nav.resume_saved_guidance(self.nav.get_snapshot().saved_routes[0].route_id);self.enable()
        self.db.profile_revision+=1;self.assertIsNone(self.fix(50));self.assertFalse(self.nav.get_snapshot().repeat_enabled)
        self.nav._publish((self.wp("single",0),),0)
        with self.assertRaises(ValueError):self.enable()
    def test_warp_barrier_repeated(self):
        anchor=manual_warp_waypoint(self.db,1,"portal",uid="warp",segment_id=1)
        self.nav._publish((self.wp("a",0),self.wp("b",50),anchor,self.wp("c",150,seg=1)),0)
        self.enable();self.fix(0);self.fix(50)
        self.assertTrue(self.nav.get_snapshot().at_manual_warp)
        self.assertIsNone(self.fix(150))
        self.fix(100);self.assertEqual(self.fix(150)["event"],"route_lap_completed")
        self.assertEqual(self.nav.get_snapshot().active_idx,0)
if __name__=="__main__":unittest.main()
