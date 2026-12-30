import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from tempfile import TemporaryDirectory
from ap_map_overlay.farm_timer import TimerStore,Target,Record,choices,timer_status

class ManualFarmTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"farm.json"
        self.a=Target("profile",1,"habitat","p1","alpha")
    def test_no_write_until_explicit_action(self):
        s=TimerStore(self.path)
        self.assertIsNone(s.current(self.a))
        self.assertFalse(self.path.exists())
        self.assertFalse(s.reset(self.a))
        self.assertFalse(self.path.exists())
    def test_capture_kill_distinct_prefs(self):
        s=TimerStore(self.path)
        s.record(self.a,"capture",None,"unknown",100)
        self.assertEqual(timer_status(s.current(self.a),110),("elapsed",10,None))
        s.record(self.a,"kill",600,"community",120)
        self.assertEqual(timer_status(s.current(self.a),130),("waiting",10,590))
        self.assertEqual(timer_status(s.current(self.a),720),("check",600,0))
        s=TimerStore(self.path)
        self.assertEqual(s.preference(self.a,"capture")["seconds"],None)
        self.assertEqual(s.preference(self.a,"kill")["seconds"],600)
        self.assertTrue(s.undo(self.a));self.assertEqual(s.current(self.a).action,"capture")
        self.assertFalse(s.undo(self.a))
    def test_reset_undo(self):
        s=TimerStore(self.path)
        rec=s.record(self.a,"capture",180,"manual",100)
        self.assertTrue(s.reset(self.a))
        self.assertIsNone(s.current(self.a))
        self.assertTrue(s.undo(self.a));self.assertEqual(s.current(self.a),rec)
    def test_profile_species_area_separation(self):
        s=TimerStore(self.path);s.record(self.a,"kill",now=100)
        for t in (Target("other",1,"habitat","p1","alpha"),
                  Target("profile",2,"habitat","p1","alpha"),
                  Target("profile",1,"habitat","p1","beta"),
                  Target("profile",1,"boss","p1","alpha")):
            self.assertIsNone(s.current(t))
    def test_community_no_capture_or_boss(self):
        s=TimerStore(self.path)
        with self.assertRaises(ValueError):s.record(self.a,"capture",600,"community",100)
        with self.assertRaises(ValueError):s.record(Target("p",1,"boss","x","a"),"kill",600,"community",100)
        self.assertFalse(self.path.exists())
    def test_bad_file_never_overwritten(self):
        self.path.write_text('{"schema":99,"rows":{}}')
        with self.assertRaises(ValueError):TimerStore(self.path)
        self.assertIn("99",self.path.read_text())
    def test_concurrent_external_edit_preserved(self):
        a=TimerStore(self.path);b=TimerStore(self.path)
        a.record(self.a,"kill",now=100)
        with self.assertRaises(ValueError):b.record(self.a,"capture",now=101)
        self.assertEqual(TimerStore(self.path).current(self.a).action,"kill")
    def test_backward_clock(self):
        r=Record("capture",120,600,"manual")
        self.assertEqual(timer_status(r,100)[0],"clock")
    def test_route_targets_only_stable_ids(self):
        def w(uid,pid=None,x=1.,warp=None):
            return NS(uid=uid,poi_id=pid,area_id=1,world_x=x,world_z=2.,warp_anchor_id=warp,label="지점")
        db=NS(active_profile_id="profile",poi_by_id={
            "p":NS(area_id=1,category="capturable_kibo",species=("alpha","beta"),tier="normal"),
            "b":NS(area_id=1,category="boss",species=(),name="boss",name_ko="보스"),
            "r":NS(area_id=1,category="capturable_kibo",species=("네뷸라 이온",),tier="normal"),
            "x":NS(area_id=1,category="chest",species=())})
        route=NS(route_id="r",waypoints=[w("u","p"),w("v","b"),w("x","x"),w("r","r"),w("z"),w("warp",warp="tele")])
        rows=choices(db,route)
        self.assertEqual([x[0].kind for x in rows],["habitat","habitat","boss","special","waypoint"])
        self.assertNotEqual(rows[0][0],rows[1][0])
        local=rows[-1][0];route.waypoints[4]=w("z",x=2.)
        self.assertNotEqual(local,choices(db,route)[-1][0])
        route.route_id="copy"
        self.assertEqual(rows[0][0],choices(db,route)[0][0])
        self.assertNotEqual(local,choices(db,route)[-1][0])
