"""Offline actual native progress storage regression. No UI/game runtime."""
import hashlib,json,os,pathlib,sys,tempfile,unittest
from unittest.mock import patch

ROOT=pathlib.Path(os.environ.get("STARATLAS_TEST_ROOT",pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0,str(ROOT))
import ap_map_overlay
if os.environ.get("STARATLAS_TEST_STAGE"):
    ap_map_overlay.__path__.insert(0,os.environ["STARATLAS_TEST_STAGE"])
from ap_map_overlay.database import MapDatabase
from ap_map_overlay import regional_import_service as service
from ap_map_overlay import profiles

class ImportFeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Explicit isolated F: dummy profile. Never use real user state.
        work=pathlib.Path(__file__).resolve().parent
        cls.tmp=tempfile.TemporaryDirectory(prefix="region-import-test-",dir=work)
        cls.base=pathlib.Path(cls.tmp.name)
        cls.db=MapDatabase(state_file=cls.base/"dummy.json")
        cls.reg=next(r for r in service.available_regions(cls.db) if r["region_id"]==101001)
        # Synthetic counts (not user values): only puzzles fully done; all other groups partially/zero.
        cls.counts={cat:[(n if cat=="puzzle" else 0),n] for cat,n in cls.reg["groups"].items()}
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def make(self,confirm=False,accept=False,counts=None):
        return service.preview(self.db,self.reg["area_id"],self.reg["region_id"],counts if counts is not None else self.counts,confirm,accept)
    def test_01_missing_confirm_never_applies(self):
        p=self.make();self.assertFalse(p["eligible_apply"]);self.assertFalse(p["source_version_verified"])
        before=self.db.state_file.read_bytes()
        with self.assertRaises(ValueError):service.apply_confirmed(self.db,p)
        self.assertEqual(before,self.db.state_file.read_bytes())
    def test_02_count_mismatch_never_applies(self):
        c={**self.counts,"puzzle":[23,24]};p=self.make(True,True,c)
        self.assertFalse(p["all_denominators_match"]);self.assertFalse(p["eligible_apply"])
    def test_03_missing_group_never_applies(self):
        c={k:v for k,v in self.counts.items() if k!="boss"}
        self.assertFalse(self.make(True,True,c)["eligible_apply"])
    def test_04_stale_preview_rejected(self):
        p=self.make(True,True);self.db._invalidate()
        with self.assertRaises(ValueError):service.apply_confirmed(self.db,p)
    def test_05_disk_failure_no_memory_change(self):
        p=self.make(True,True);self.assertTrue(p["eligible_apply"])
        before=self.db.state_file.read_bytes(); prior=dict(self.db.done_map)
        with patch.object(self.db,"_write_progress",side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):service.apply_confirmed(self.db,p)
        self.assertEqual(before,self.db.state_file.read_bytes());self.assertEqual(prior,self.db.done_map)
    def test_06_save_atomic_and_export(self):
        p=self.make(True,True);self.assertTrue(p["eligible_apply"])
        before=json.loads(self.db.state_file.read_text(encoding="utf-8"))
        expected={r["poi_id"] for r in p["plan"]["candidates"] if r["completed"] is True}
        self.assertEqual(len(expected),23)
        zero={r["poi_id"] for r in p["plan"]["candidates"] if r["completed"] is False}
        self.assertTrue(zero)
        r=service.apply_confirmed(self.db,p)
        self.assertEqual(r["imported"],23)
        self.assertEqual(set(self.db.done_map),expected)
        self.assertFalse(set(self.db.verified_undone)&zero)
        self.assertFalse(set(self.db.done_map)&zero)
        self.assertEqual(self.db.auto_history,[])
        bk=pathlib.Path(r["backup"])
        self.assertEqual(json.loads(bk.read_text(encoding="utf-8")),before)
        profile_backup=pathlib.Path(r["profile_backup"])
        _,pre_bundle=profiles.load_bundle(profile_backup,self.db._defaults,__import__("ap_map_overlay.database",fromlist=["GROUP_META"]).GROUP_META)
        self.assertEqual(pre_bundle["done_map"],before["done_map"])
        loaded=MapDatabase(state_file=self.db.state_file)
        self.assertEqual(set(loaded.done_map),expected)
        for rec in loaded.done_map.values():
            self.assertEqual(rec["source"],"regional_aggregate")
            self.assertFalse(rec["regional_provenance"]["individually_seen"])
            self.assertFalse(rec["regional_provenance"]["source_version_verified"])
        self.assertFalse(self.make(True,True)["eligible_apply"])
        export=self.base/"export.json"; self.db.export_profile_bundle(export)
        _,bundle=profiles.load_bundle(export,self.db._defaults,__import__('ap_map_overlay.database',fromlist=['GROUP_META']).GROUP_META)
        self.assertEqual(set(bundle["done_map"]),expected)
    def test_07_hash_change_rejected(self):
        p=self.make(True,True); p["token"]="bad"
        with self.assertRaises(ValueError):service.apply_confirmed(self.db,p)

if __name__=="__main__":unittest.main(verbosity=2)
