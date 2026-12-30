"""Pure ETA arithmetic + actual static route metrics, no capture/state."""
import math,os,unittest
from ap_map_overlay.route_eta import estimate_route_time,estimate_recommendation

class EtaTests(unittest.TestCase):
    def test_range_components(self):
        r=estimate_route_time(1000,10,2,speed_mps=(5,10),stop_seconds=(2,5),warp_seconds=(3,10))
        self.assertEqual(r["movement_seconds"],(100,200))
        self.assertEqual(r["goal_seconds"],(20,50))
        self.assertEqual(r["manual_warp_seconds"],(6,20))
        self.assertEqual(r["total_seconds"],(126,270))
        self.assertFalse(r["verified_travel"]);self.assertFalse(r["includes_cooldown"])
    def test_no_assumption_defaults(self):
        for args,kw,reason in (
            ((100,2),{},"effective_speed_missing"),
            ((100,2),dict(speed_mps=5),"stop_duration_missing"),
            ((100,2,1),dict(speed_mps=5,stop_seconds=2),"warp_duration_missing"),
            ((None,2),dict(speed_mps=5,stop_seconds=2),"distance_missing"),
            ((0,0),dict(stop_seconds=0),"empty_route"),
            ((100,2),dict(speed_mps=5,stop_seconds=2,repeats=2),"repeat_or_cooldown_unknown"),
            ((100,2),dict(speed_mps=5,stop_seconds=2,unknown_breaks=1),"unclassified_segment_breaks")):
            r=estimate_route_time(*args,**kw)
            self.assertFalse(r["available"]);self.assertEqual(r["reason"],reason);self.assertIsNone(r["total_seconds"])
    def test_zero_and_slow(self):
        self.assertEqual(estimate_route_time(0,2,stop_seconds=0)["total_seconds"],(0,0))
        self.assertEqual(estimate_route_time(100,2,speed_mps=.05,stop_seconds=0)["total_seconds"],(2000,2000))
        self.assertEqual(estimate_route_time(0,2,1,stop_seconds=2,warp_seconds=10)["total_seconds"],(14,14))
    def test_bounded_finite(self):
        for arg in (False,-1,math.inf,math.nan,10**500):
            with self.assertRaises(ValueError):estimate_route_time(arg,2)
        for kw in (dict(speed_mps=0),dict(speed_mps=(10,1)),dict(speed_mps=800),dict(speed_mps=True),
                   dict(stop_seconds=-1),dict(warp_seconds=math.inf),dict(warp_seconds=(0,4000)),
                   dict(repeats=0),dict(unknown_breaks=True),dict(assumptions="verified")):
            with self.assertRaises(ValueError):estimate_route_time(1,2,**kw)
        with self.assertRaises(ValueError):estimate_route_time(1,2,2)
        with self.assertRaises(ValueError):estimate_route_time(1,False)
    def test_normal_and_unknown_shapes(self):
        p={"ids":["a","b"],"distance":100,"cost":1000,"flight":True}
        self.assertEqual(estimate_recommendation(p,speed_mps=10,stop_seconds=0)["total_seconds"],(10,10))
        with self.assertRaises(ValueError):estimate_recommendation({"ids":["a","a"],"distance":100})
        p={"goal_ids":["a","b"],"goal_count":2,"anchor_count":0,"breaks":[],"manual_warps":[],
           "route":{"strokes":[{},{}]},"moving_m":100}
        self.assertEqual(estimate_recommendation(p,speed_mps=10,stop_seconds=0)["reason"],"unclassified_segment_breaks")
    def test_actual33(self):
        if os.environ.get("STARATLAS_TEST_ACTUAL_STATIC")!="1":self.skipTest("optional actual static map")
        from ap_map_overlay.mcp_static_catalog import StaticCatalog,in_bounds
        from ap_map_overlay.easy_route_core import groups_for,union_ids,recommend
        from ap_map_overlay.manual_warp_route import build
        region=100000;area,pois=StaticCatalog().get(region);by={p.id:p for p in pois}
        ids=union_ids([groups_for(pois,region,"shiny",q)[0] for q in ("nightfall","phantomfly","\uc545\uc18c\ub85c\ub4dc")])
        self.assertEqual(len(ids),33)
        params=dict(speed_mps=(5,10),stop_seconds=(2,5),warp_seconds=(5,20),assumptions="illustrative")
        rec=recommend(ids,region,ids[0],by,area,in_bounds)
        t=estimate_recommendation(rec,**params)
        self.assertAlmostEqual(rec["distance"],3205.953,places=3)
        self.assertEqual(t["goal_count"],33);self.assertEqual(t["manual_warp_count"],0)
        self.assertAlmostEqual(t["total_seconds"][0],386.595346,places=5)
        self.assertAlmostEqual(t["total_seconds"][1],806.190693,places=5)
        warps=[p.id for p in pois if p.category=="teleport" and in_bounds(area,p.native_px,p.native_py)]
        draft=build(ids,region,ids[0],"ETA fixture",by,area,in_bounds,confirmed_warp_ids=warps,manual_warp_from_current=True,penalty=400)
        t=estimate_recommendation(draft,**params)
        self.assertEqual(t["goal_count"],33);self.assertEqual(t["manual_warp_count"],1)
        self.assertAlmostEqual(t["moving_m"],2663.873881,places=5)
        self.assertAlmostEqual(t["total_seconds"][0],337.387388,places=5)
        self.assertAlmostEqual(t["total_seconds"][1],717.774776,places=5)
        print("33 goal illustrated timing:",t["total_seconds"])
if __name__=="__main__":unittest.main()
