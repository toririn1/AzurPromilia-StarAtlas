import json,unittest
from types import SimpleNamespace as S
from ap_map_overlay.kibo_preset_core import BUILTIN_PRESETS,preview,decode_custom,encode_custom,USER_SCHEMA

def point(pid,name,cat="capturable_kibo",area=101000):
    return S(id=pid,name=name,species=(name,),category=cat,area_id=area)

class PresetTests(unittest.TestCase):
    def test_verified_roles_and_provenance(self):
        self.assertEqual(len({p.key for p in BUILTIN_PRESETS}),len(BUILTIN_PRESETS))
        self.assertEqual(sum(p.kind=="housing" for p in BUILTIN_PRESETS),9)
        for p in BUILTIN_PRESETS:
            self.assertTrue(p.sources and p.reviewed_at and p.version)
    def test_exact_lookup_region_dedup_and_boss_separation(self):
        p=next(p for p in BUILTIN_PRESETS if p.key=="mine")
        rows=[point("a","sapphire"),point("a","sapphire"),point("b","sapphire","boss"),
              point("c","yak","boss"),point("d","sapphire","capturable_kibo",100000),
              point("e","looks-like-sapphire"),point("f","sapphire","kibo_spawn")]
        identity={"sapphire":"500713","yak":"500082"}.get
        a,b=preview(p,101000,rows,identity=identity)
        self.assertEqual(a.group.ids,("a",));self.assertIsNone(b.group)
        a,b=preview(p,101000,rows,acquisition="boss",identity=identity)
        self.assertIsNone(a.group);self.assertEqual(b.group.ids,("c",))
    def test_information_never_routeable(self):
        p=next(p for p in BUILTIN_PRESETS if p.key=="chiyo-crit")
        a,b=preview(p,100000,[],identity=lambda _:None)
        self.assertIsNone(a.group);self.assertIsNone(b.group)
    def test_user_preset_separate_and_safe(self):
        doc={"schema":USER_SCHEMA,"presets":[{"key":"user-test","title":"내 추천","condition":"조건",
            "candidates":[{"key":"candidate","name":"키보","species_ids":["500097"],"acquisition":"ordinary","note":"직접 선택"}]}]}
        raw=json.dumps(doc).encode()
        user=decode_custom(raw)
        self.assertEqual(decode_custom(encode_custom((*BUILTIN_PRESETS,*user))),user)
        self.assertIsNone(preview(user[0],101000,[point("fake","키보")],identity=lambda _:None)[0].group)
        doc["presets"][0]["key"]="water"
        with self.assertRaises(ValueError):decode_custom(json.dumps(doc).encode())
if __name__=="__main__":unittest.main()
