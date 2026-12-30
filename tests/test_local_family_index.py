"""Offline optional family index tests; no account/GPU/network."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import os,tempfile,unittest,hashlib
from ap_map_overlay.local_family_index import validate_index,family_groups,load_family_index,remember_index,remembered_index,_source_matches,SCOPE
from ap_map_overlay.easy_route_core import recommend
from ap_map_overlay.mcp_static_catalog import StaticCatalog,in_bounds
def fixture():
    by={i:NS(id=i,area_id=r,category=c) for i,r,c in (("a",100000,"capturable_kibo"),("b",100000,"capturable_kibo"),("c",101000,"capturable_kibo"),("boss",100000,"boss"),("d",100000,"capturable_kibo"),("e",100000,"capturable_kibo"))}
    families=[
        dict(family_id="12",name_ko="가족가",member_ids=["11","12"],names_ko=["하위가","가족가"],ordinary_ids=["a","b","c"],lower_ids=["a"],boss_ids=["boss"],area_counts={"100000":2,"101000":1}),
        dict(family_id="22",name_ko="가족나",member_ids=["21","22"],names_ko=["하위나","가족나"],ordinary_ids=["d"],lower_ids=["d"],boss_ids=[],area_counts={"100000":1}),
        dict(family_id="32",name_ko="가족다",member_ids=["31","32"],names_ko=["하위다","가족다"],ordinary_ids=["e"],lower_ids=[],boss_ids=[],area_counts={"100000":1})]
    return dict(schema="local-family-index-v1",scope=SCOPE,source={},families=families),by,{"11":{"a"},"12":{"b","c"},"21":{"d"},"32":{"e"}},{"12":{"boss"}},{i:p.area_id for i,p in by.items()}
class FamilyTests(unittest.TestCase):
    def test_three_families_region_member_search(self):
        d,by,o,b,a=fixture();f=validate_index(d,by,o,b,a)
        self.assertEqual(len(f),3)
        self.assertEqual([g.ids for g in family_groups(f,100000,"하위가",by)],[("a","b"),("a",)])
        self.assertEqual([g.ids for g in family_groups(f,101000,"가족가",by)],[("c",)])
        self.assertEqual([g.ids for g in family_groups(f,100000,"가족다",by)],[("e",)])
        self.assertEqual(len(family_groups(f,100000,"",by,skip_final=("12",))),2)
        self.assertEqual(family_groups(f,100000,"알전용 미확인",by),[])
    def test_bad_join(self):
        for field,value in (("ordinary_ids",["a","boss"]),("lower_ids",["b"]),("boss_ids",[]),("area_counts",{"100000":3})):
            d,by,o,b,a=fixture();d["families"][0][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):validate_index(d,by,o,b,a)
    def test_category_region(self):
        d,by,o,b,a=fixture();by["a"].category="boss"
        with self.assertRaises(ValueError):validate_index(d,by,o,b,a)
        d,by,o,b,a=fixture();by["c"].area_id=100000
        with self.assertRaises(ValueError):validate_index(d,by,o,b,a)
    def test_duplicates(self):
        d,by,o,b,a=fixture();d["families"][0]["member_ids"]=["12","12"]
        with self.assertRaises(ValueError):validate_index(d,by,o,b,a)
        d,by,o,b,a=fixture();d["families"].append(deepcopy(d["families"][0]))
        with self.assertRaises(ValueError):validate_index(d,by,o,b,a)
    def test_untrusted_file_and_preference(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            p=Path(td)/"index.json";p.write_text("{}")
            with self.assertRaises(ValueError):load_family_index(p,{})
            pref=Path(td)/"pref.json"
            with patch("ap_map_overlay.local_family_index.preference_file",return_value=pref):
                self.assertEqual(remembered_index(),"");remember_index(p);self.assertEqual(remembered_index(),str(p))
                pref.write_text("{bad");self.assertEqual(remembered_index(),"")
    def test_crlf_only(self):
        key=hashlib.sha256(b"a\nb").hexdigest()
        self.assertTrue(_source_matches(b"a\r\nb",key));self.assertFalse(_source_matches(b"a \nb",key))
    def test_actual_optional_local_index(self):
        path=os.environ.get("STARATLAS_LOCAL_FAMILY_INDEX")
        if not path:self.skipTest("No user-provided local family index")
        s=StaticCatalog();by={};areas={}
        for rid in (100000,101000,200000):
            area,pts=s.get(rid);areas[rid]=area;by.update((p.id,p) for p in pts)
        f=load_family_index(path,by);self.assertEqual(len(f),55)
        self.assertEqual(len({i for x in f for i in x.ordinary}),997)
        self.assertEqual(len({i for x in f for i in x.lower}),867)
        for name,count in (("워터킹",12),("파이어킹",3),("나이트폴",10),("팬텀플라이",18)):
            g=family_groups(f,100000,name,by)[0];self.assertEqual(len(g.ids),count)
            r=recommend(list(g.ids),100000,g.ids[0],by,areas[100000],in_bounds)
            self.assertEqual(set(r["ids"]),set(g.ids));self.assertEqual(r["ids"][0],g.ids[0])
        differing=next(x for x in f if x.lower and set(x.lower)!=set(x.ordinary))
        self.assertTrue(any(len(family_groups(f,rid,differing.name,by))>=2 for rid in areas))
if __name__=="__main__":unittest.main()
