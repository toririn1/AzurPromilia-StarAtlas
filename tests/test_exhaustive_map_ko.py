"""Actual offline MapDatabase load + serialization; no constructor, capture, GPU or state."""
import dataclasses, hashlib, importlib.util, json, os, pathlib, re, sys, unittest

ROOT=pathlib.Path(os.environ.get('STARATLAS_TEST_ROOT',pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0,str(ROOT))

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module

def database_module():
    stage=os.environ.get('STARATLAS_TEST_STAGE')
    if stage:
        path=pathlib.Path(stage)
        load('ap_map_overlay.localization_ko',path/'localization_ko.py')
        return load('ap_map_overlay.database_staged',path/'database.py')
    from ap_map_overlay import database
    return database

class OfflineExhaustiveMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=database_module()
        m=cls.m
        db=m.MapDatabase.__new__(m.MapDatabase)
        for key in ('areas','pois_by_area','kibo_species_by_area','_kibo_species','collect_items_by_area','_collect_items','poi_by_id','auto_verify_pois_by_area','routes_by_area'):
            setattr(db,key,{})
        db._load_areas()
        db._load_pois()
        cls.db=db

    def test_raw_fields_identity_and_world_coordinates_unchanged(self):
        # Fingerprint independently captured from unmodified baseline 8acb532/Next bf0ebfd2.
        raw={str(aid):[{k:v for k,v in dataclasses.asdict(x).items() if k!='name_ko'} for x in ps] for aid,ps in self.db.pois_by_area.items()}
        digest=hashlib.sha256(json.dumps(raw,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        self.assertEqual(sum(map(len,raw.values())),12239)
        self.assertEqual(digest,'8ad7078027f69306edfaf980fd034f2778e82fdc69120567463af9120193a61e')

    def test_all_visible_serialized_display_fields_have_no_hanzi(self):
        db=self.db
        db.search_query=''
        db.active_groups=set(self.m.GROUP_META)
        db.selected_kibo_species=list(db._kibo_species)
        db.selected_collect_items=list(db._collect_items)
        db.hide_done=False
        db.done_map={}
        db.verified_undone={}
        rows=[x for aid in db.pois_by_area for x in db._build_visible_pois_unlocked(aid)]
        self.assertEqual(len(rows),12239)
        for row in rows:
            for key in ('name_ko','category_label_ko','subtitle_ko','display_species_ko','collect_cat_ko'):
                self.assertIsNone(re.search(r'[㐀-鿿]',str(row.get(key,''))),(row['id'],key,row.get(key)))
        self.assertEqual(len(db._collect_items),53)
        for raw,info in db._collect_items.items():
            self.assertEqual(raw,info['name'])
            self.assertIsNone(re.search(r'[㐀-鿿]',info['name_ko']))
            self.assertIsNone(re.search(r'[㐀-鿿]',info['cat_ko']))
        for raw,info in db._kibo_species.items():
            self.assertEqual(raw,info['name'])
            for k in ('e1_ko','e2_ko'):
                self.assertIsNone(re.search(r'[㐀-鿿]',info[k]))

if __name__=='__main__':
    unittest.main(verbosity=2)
