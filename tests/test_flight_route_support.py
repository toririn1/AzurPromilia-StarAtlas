"""Synthetic optional flight advice integration, no GUI/account/game state."""
from types import SimpleNamespace as NS
from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
from ap_map_overlay.flight_route_support import static_rows,extra_prompt,compare_order,remember_terrain,remembered_terrain,load_terrain

def points():
    return [NS(id=f"private-{i}",area_id=100000,world_x=x,world_z=0,world_y=y,name_ko="Synthetic",name="Synthetic")
            for i,(x,y) in enumerate([(0,0),(2,100),(1,0),(4,2)],1)]
class IntegrationTests(unittest.TestCase):
    def test_prompt_alias_no_raw_ids(self):
        s=extra_prompt("CTX: synthetic",points(),terrain=None,weight=1,clearance=5)
        self.assertIn("A001",s);self.assertNotIn("private-",s);self.assertLessEqual(len(s),12000)
    def test_keep_starts_segments_and_all_goals(self):
        p=points();ids=[x.id for x in p]
        r=compare_order(p,ids,[2],terrain=None,weight=1,clearance=5)
        self.assertEqual(r["breaks"],[2]);self.assertEqual(r["order"][0],ids[0]);self.assertEqual(r["order"][2],ids[2])
        self.assertEqual(set(r["order"]),set(ids));self.assertLessEqual(r["local_cost"],r["ai_cost"])
    def test_unknown_coverage_not_invented(self):
        p=points();ids=[x.id for x in p]
        r=compare_order(p,ids,[],terrain=lambda a,b:{"complete":False},weight=1,clearance=5)
        self.assertIsNone(r["order"]);self.assertIsNone(r["ai_cost"])
    def test_preference_roundtrip_and_missing(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            path=Path(td)/"pref.json"
            with patch("ap_map_overlay.flight_route_support.preference_file",return_value=path):
                self.assertEqual(remembered_terrain(),"")
                remember_terrain(td);self.assertEqual(remembered_terrain(),td)
                path.write_text("{bad");self.assertEqual(remembered_terrain(),"")
    def test_missing_terrain_fallback(self):
        t,status=load_terrain("",100000)
        self.assertIsNone(t);self.assertIn("endpoint-only",status)
if __name__=="__main__":unittest.main()
