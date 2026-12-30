import os,unittest,tempfile,json
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import route_catalog as rc
from ap_map_overlay import reset_run_recommendations as rr

def fixture_route(rid="197",x=100,warning=False):
    return {"schema":rc.SCHEMA,"source":"promilia-guide","route_id":rid,"version":"1","name":"fixture "+rid,
            "region":100000,"coord_frame":rc.NATIVE,
            "provenance":{"url":"https://example.invalid","revision":"1","retrieved_at":"2026-12-29T00:00:00Z","author":"fixture","rights":"unknown","geometry_status":"verified_exact","source_warnings":["review"] if warning else []},
            "strokes":[{"points":[[x,100],[x+100,100]]}]}

def fixture_db():
    pts=[N(id=i,category=c,area_id=100000,native_px=x,native_py=y) for i,c,x,y in
         (("k1","capturable_kibo",120,100),("k2","kibo_spawn",200,180),("d1","daily_chest",150,100),("ch","chest",150,100),("e1","refresh_egg",150,100),("eg","egg",150,100))]
    return N(areas={100000:N(projection=N(scale=1.0))},pois_by_area={100000:pts})

class ResetRecommendationsTests(unittest.TestCase):
    def test_measure_and_repeatable_only(self):
        r=fixture_route();m=rr.measure(fixture_db(),r,rc.validate(r))
        self.assertEqual(m,(100.,frozenset(["k1"]),2,frozenset(["e1"]),1,frozenset(["d1"]),1))
        with self.assertRaises(ValueError):rr.measure(fixture_db(),r,rc.validate(fixture_route("22")))
    def test_catalog_fallback_overlap_and_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"routes").mkdir()
            idx,payload=rc.build_index([fixture_route(),fixture_route("22",150),fixture_route("25",warning=True)])
            p=root/"index.json";p.write_text(json.dumps(idx),encoding="utf8")
            for k,v in payload.items():(root/"routes"/(k+".json")).write_bytes(v)
            before={f:f.read_bytes() for f in root.rglob("*.json")}
            rows=rr.load_recommendations(fixture_db(),100000,[root/"missing"/"index.json",p])
            self.assertEqual([r.role for r in rows],["quick","normal"])
            self.assertAlmostEqual(rows[0].moving_minutes(8),100/480)
            self.assertEqual(rr.overlap(rows[0],rows[1])["daily"],{"shared":1,"additional":0,"union":1})
            self.assertEqual(before,{f:f.read_bytes() for f in root.rglob("*.json")})
            self.assertEqual(rr.load_recommendations(fixture_db(),101000,[p]),[])
            self.app=QApplication.instance() or QApplication([])
            from ap_map_overlay.reset_recommendation_dialog import ResetRecommendationDialog
            with patch("ap_map_overlay.reset_recommendation_dialog._read_preview_map",return_value=None):
                d=ResetRecommendationDialog(None,"fixture",rows)
                self.assertFalse(d.start.isEnabled())
                d.buttons.button(0).click()
                self.assertTrue(d.start.isEnabled());self.assertIs(d.choice,rows[0])
                d.speed.setValue(10)
                self.assertIn("150m",d.timing_note.text())
                d.buttons.button(1).click();self.assertIs(d.choice,rows[1])
                d.reject()
                self.assertFalse(d.legacy)
