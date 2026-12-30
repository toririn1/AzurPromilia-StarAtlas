import unittest
from types import SimpleNamespace as N
from ap_map_overlay import route_preview_coverage as cov,route_catalog as rc,route_catalog_metadata as m

class CoverageTests(unittest.TestCase):
    def test_range_and_no_cross_gap(self):
        def p(x,y,cat="collect",aid=100000):
            return N(native_px=x,native_py=y,area_id=aid,category=cat)
        a,b,c,d,e=p(50,10),p(250,0),p(510,30),p(50,51),p(50,10,"boss")
        db=N(areas={100000:N(projection=N(scale=1.0))},pois_by_area={100000:[a,b,c,d,e]})
        r={"region":100000,"coord_frame":rc.NATIVE,"strokes":[{"points":[[0,0],[100,0]]},{"points":[[500,0],[550,0]]}]}
        entry={"coord_frame":rc.NATIVE,"warnings":[],"provenance":{"geometry_status":"verified_exact"}}
        points,radius=cov.candidates(db,r,entry,"collect",50)
        self.assertEqual(points,(a,c));self.assertEqual(radius,50)
        self.assertEqual(cov.candidates(db,r,entry,"collect",80)[0],(a,c,d))
        self.assertEqual(cov.candidates(db,r,entry,"boss",50)[0],(e,))
        entry["warnings"]=["unverified"]
        self.assertEqual(cov.candidates(db,r,entry,"collect",50),((),0.))
    def test_explicit_category_only(self):
        self.assertEqual(cov.default_group(["키보 파밍"]),"kibo")
        self.assertEqual(cov.default_group(["채집"]),"collect")
        self.assertEqual(cov.default_group(["지도 탐색"]),"")
        self.assertEqual(cov.default_group(["채집","키보"]),"")
    def test_metrics_not_invented_and_balanced(self):
        a={"source":"promilia-guide","route_id":"1","name":"A","provenance":{"description":"body"}}
        g={"1":{"title":"A","summary":"body","created_at":"2026-12-25T10:30:00Z","likes":0,"views":17}}
        x=m.metadata(a,g,{})
        self.assertEqual(x["likes"],0);self.assertEqual(x["views"],17);self.assertIsNone(x["downloads"])
        self.assertIsNone(m.metadata(dict(a,name="B"),g,{})["likes"])
        b={"source":"staratlas-workshop","route_id":"2","name":"B","provenance":{"created_at":"2026-12-21T10:00:00Z","description":"s"}}
        y=m.metadata(b,{},{"2":{"title":"B","summary":"s","downloads":12}})
        self.assertEqual(y["downloads"],12);self.assertIsNone(y["likes"])
        rows=[{"title":str(i),"entry":e,"meta":v} for i,(e,v) in enumerate([(b,y),(b,y),(a,x),(a,x)])]
        self.assertEqual([r["entry"]["source"] for r in m.order_rows(rows,"balanced")],["promilia-guide","staratlas-workshop","promilia-guide","staratlas-workshop"])
        self.assertEqual(m.order_rows(rows,"downloads")[0]["entry"]["source"],"staratlas-workshop")
