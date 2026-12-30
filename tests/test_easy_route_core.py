"""Offline intent/grouping/order tests, no account/game/GUI."""
from types import SimpleNamespace as NS
import os,unittest
from ap_map_overlay import route_catalog as rc
from ap_map_overlay.easy_route_core import groups_for,union_ids,recommend,local_route,FAMILIES
from ap_map_overlay.mcp_static_catalog import StaticArea,in_bounds
area=StaticArea(100000,8192,8192,((0,0),(8192,0),(8192,8192),(0,8192)))
def fixture():
    out=[]
    for key,f in FAMILIES.items():
        sp=sorted(f["species"])
        for i,num in enumerate(f["ids"]):
            out.append(NS(id=f"worldmap_100.json:{num}",area_id=100000,category="capturable_kibo",
                          name=sp[i%len(sp)],name_ko=key,species=(sp[i%len(sp)],),world_x=float(i),world_y=1.,
                          world_z=float(i+1),native_px=100.+i,native_py=200.+i))
    out.append(NS(id="boss",area_id=100000,category="boss",name="나이트폴",name_ko="나이트폴",species=(),
                  world_x=1.,world_y=2.,world_z=3.,native_px=123.,native_py=234.))
    return out
class EasyTests(unittest.TestCase):
    def test_exact_family_and_aliases(self):
        p=fixture()
        for q in ("나이트폴","나폴","Nightfall"):
            self.assertEqual(len(groups_for(p,100000,"shiny",q)[0].ids),10)
        for q in ("팬텀플라이","팬플","Phantomfly","panfl"):
            self.assertEqual(len(groups_for(p,100000,"shiny",q)[0].ids),18)
        self.assertEqual(groups_for(p,100000,"boss","나이트폴")[0].ids,("boss",))
    def test_no_wrong_region_or_guess(self):
        self.assertEqual(groups_for(fixture(),101000,"shiny","나이트폴"),[])
        self.assertEqual(groups_for(fixture(),100000,"shiny","not-existing"),[])
        p=fixture();p[0].species=("unverified",)
        self.assertEqual(len(groups_for(p,100000,"shiny","나폴")[0].ids),9)
    def test_union_and_fixed_first(self):
        p=fixture();by={x.id:x for x in p}
        a=groups_for(p,100000,"shiny","나폴")[0];b=groups_for(p,100000,"shiny","팬플")[0]
        ids=union_ids([a,b,a]);self.assertEqual(len(ids),28)
        r=recommend(ids,100000,ids[-1],by,area,in_bounds)
        self.assertEqual(set(r["ids"]),set(ids));self.assertEqual(r["ids"][0],ids[-1])
        route=local_route(r["ids"],100000,"Sample",by,area,in_bounds)
        self.assertEqual(route["source"],"local-route-draft")
        self.assertEqual(route["strokes"][0]["points"],[[by[i].native_px,by[i].native_py] for i in r["ids"]])
        self.assertNotIn("poi_ids",route["strokes"][0]);self.assertFalse(route["strokes"][0]["closed"])
        self.assertFalse(rc.validate(route)["warnings"])
    def test_one_point_and_no_cross_region(self):
        p=fixture();by={x.id:x for x in p}
        with self.assertRaises(ValueError):recommend(["boss"],100000,"boss",by,area,in_bounds)
        ids=[p[0].id,p[1].id];p[1].area_id=101000
        with self.assertRaises(ValueError):recommend(ids,100000,ids[0],by,area,in_bounds)
    def test_large_distance_order_deterministic_preserves_start(self):
        import random,math,time
        rng=random.Random(42)
        pts=[NS(id=str(i),area_id=100000,world_x=rng.random()*5000,world_z=rng.random()*5000,
                 native_px=100.+i,native_py=200.+i) for i in range(200)]
        by={p.id:p for p in pts};ids=list(by);start=ids[47]
        def distance(a,b):
            return math.hypot(by[a].world_x-by[b].world_x,by[a].world_z-by[b].world_z)
        nearest=[start];remaining=set(ids)-{start}
        while remaining:
            i=min(remaining,key=lambda i:(distance(nearest[-1],i),i))
            nearest.append(i);remaining.remove(i)
        base=sum(distance(a,b) for a,b in zip(nearest,nearest[1:]))
        t=time.perf_counter()
        r=recommend(ids,100000,start,by,area,in_bounds)
        print("200-target optimizer ms:",round((time.perf_counter()-t)*1000,2))
        self.assertLess(r["distance"],base)
        self.assertEqual(r["ids"][0],start)
        self.assertEqual(len(r["ids"]),len(ids));self.assertEqual(set(r["ids"]),set(ids))
        self.assertEqual(r["ids"],recommend(ids[::-1],100000,start,by,area,in_bounds)["ids"])
        self.assertFalse(r["flight"]);self.assertIsNone(r["cost"])
        with self.assertRaises(ValueError):recommend(ids,100000,start,by,area,in_bounds,flight=True)
    def test_large_coincident_points_no_regression(self):
        p=[NS(id=str(i),area_id=100000,world_x=10.,world_z=10.,native_px=100.,native_py=200.) for i in range(33)]
        by={x.id:x for x in p};ids=list(by)
        r=recommend(ids,100000,ids[-1],by,area,in_bounds)
        self.assertEqual(r["distance"],0.)
        self.assertEqual(r["ids"],[ids[-1]]+sorted(ids[:-1]))
    def test_actual_static_if_enabled(self):
        if os.environ.get("STARATLAS_TEST_ACTUAL_STATIC")!="1":self.skipTest("Optional actual bundled static map test")
        from ap_map_overlay.mcp_static_catalog import StaticCatalog
        _,p=StaticCatalog().get(100000)
        a=groups_for(p,100000,"shiny","나이트폴")[0];b=groups_for(p,100000,"shiny","팬플")[0]
        self.assertEqual((len(a.ids),len(b.ids),len(union_ids([a,b]))),(10,18,28))
        import time
        c=groups_for(p,100000,"shiny","악소로드")[0]
        ids=union_ids([a,b,c]);self.assertEqual(len(ids),33)
        catalog_area=StaticCatalog().get(100000)[0]
        by={x.id:x for x in p};t=time.perf_counter()
        r=recommend(ids,100000,ids[0],by,catalog_area,in_bounds)
        print("actual 33 target cost/ms:",r["distance"],round((time.perf_counter()-t)*1000,2))
        self.assertAlmostEqual(r["distance"],3205.953,places=3)
        self.assertEqual(r["ids"][0],ids[0]);self.assertEqual(set(r["ids"]),set(ids))

if __name__=="__main__":unittest.main()
