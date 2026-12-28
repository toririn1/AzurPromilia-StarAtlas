import unittest,copy
import os,pathlib,sys
ROOT=pathlib.Path(os.environ.get("STARATLAS_TEST_ROOT",pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0,str(ROOT))
import ap_map_overlay
if os.environ.get("STARATLAS_TEST_STAGE"):
    ap_map_overlay.__path__.insert(0,os.environ["STARATLAS_TEST_STAGE"])
from ap_map_overlay.region_progress_plan import region_plan
H="a"*64
P={"id":"p","game":[1,2,3],"marker":{"category":"kibo_puzzle"},"completionKeys":["p"]}
G={"key":"g","category":"puzzle","points":[P]}
D={"maps":{"tc-100000":[{"id":100001,"name":"raw-region","goals":[G]}]}}
C={"p":{"id":"p","area_id":100000,"category":"kibo_puzzle","world_xyz":[1,2,3]}}
O={"area_id":100000,"region_id":100001,"source_region_name":"raw-region","counts":{"puzzle":[1,1]},"evidence_ref":"fixture","goal_table_sha256":H}
class Tests(unittest.TestCase):
    def runplan(self,d=D,c=C,o=O,**kw):return region_plan(d,c,o,actual_goal_table_sha256=H,**kw)
    def test_full(self):
        p=self.runplan();self.assertEqual(p["state_counts"],{"candidate_done":1});self.assertFalse(p["candidates"][0]["individually_seen"]);self.assertEqual(p["results"][0]["status"],"version_review_required")
    def test_zero(self):self.assertEqual(self.runplan(o={**O,"counts":{"puzzle":[0,1]}})["state_counts"],{"candidate_not_completed":1})
    def test_confirmed_still_dry_run(self):
        p=self.runplan(version_confirmed=True);self.assertEqual(p["mode"],"dry_run_no_writes");self.assertEqual(p["results"][0]["status"],"review_ready")
    def test_bad_hash(self):
        with self.assertRaises(ValueError):self.runplan(o={**O,"goal_table_sha256":"b"*64})
    def test_wrong_region(self):
        with self.assertRaises(ValueError):self.runplan(o={**O,"source_region_name":"different"})
    def test_wrong_count(self):self.assertFalse(self.runplan(o={**O,"counts":{"puzzle":[2,2]}})["candidates"])
    def test_partial(self):
        d=copy.deepcopy(D);g=copy.deepcopy(G);g["key"]="g2";g["points"][0]["id"]="q";g["points"][0]["completionKeys"]=["q"];d["maps"]["tc-100000"][0]["goals"].append(g)
        p=self.runplan(d=d,o={**O,"counts":{"puzzle":[1,2]}});self.assertFalse(p["candidates"]);self.assertEqual(p["results"][0]["status"],"aggregate_only")
    def test_duplicate_region_membership(self):
        d=copy.deepcopy(D);d["maps"]["tc-100000"].append({"id":100002,"name":"other","goals":[G]})
        self.assertFalse(self.runplan(d=d)["candidates"])
    def test_wrong_coordinate(self):self.assertFalse(self.runplan(c={"p":{**C["p"],"world_xyz":[1,20,3]}})["candidates"])
    def test_wrong_overlay_category(self):self.assertFalse(self.runplan(c={"p":{**C["p"],"category":"wumi"}})["candidates"])
    def test_missing_key(self):
        d=copy.deepcopy(D);d["maps"]["tc-100000"][0]["goals"][0]["points"][0].pop("completionKeys")
        self.assertFalse(self.runplan(d=d)["candidates"])
    def test_unsupported_boss(self):
        d=copy.deepcopy(D);d["maps"]["tc-100000"][0]["goals"][0]["category"]="boss"
        self.assertFalse(self.runplan(d=d,o={**O,"counts":{"boss":[1,1]}})["candidates"])
    def test_conflicting_existing_undone(self):self.assertFalse(self.runplan(existing_undone={"p"})["candidates"])
    def test_conflicting_zero_done(self):self.assertFalse(self.runplan(o={**O,"counts":{"puzzle":[0,1]}},existing_done={"p"})["candidates"])
    def test_existing_done_not_rewritten(self):self.assertFalse(self.runplan(existing_done={"p"})["candidates"])
    def test_invalid_count(self):
        p=self.runplan(o={**O,"counts":{"puzzle":[2,1]}});self.assertEqual(p["results"][0]["status"],"rejected")
if __name__=="__main__":unittest.main(verbosity=2)
