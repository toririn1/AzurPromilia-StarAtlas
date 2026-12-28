import copy
import json
import tempfile
import unittest
from pathlib import Path
from ap_map_overlay.route_catalog import *

def sample(source="a", route_id="r", version="1", region=100000, frame=NATIVE):
    return {"schema":SCHEMA,"source":source,"route_id":route_id,"version":version,"name":"route",
            "region":region,"coord_frame":frame,"provenance":{"url":"https://example.org/routes","revision":version,
            "retrieved_at":"2026-12-28T00:00:00Z","author":source,"rights":"unknown"},
            "strokes":[{"id":"one","closed":False,"points":[[1,2],[1,2],[3,4]],"label":"A"},
                       {"id":"two","closed":None,"points":[[3,4],[5,6],[3,4]],"label":"B"}]}

class CatalogTest(unittest.TestCase):
    def test_hash_exact_and_aliases(self):
        a=sample()
        b=sample(source="b")
        b["strokes"][0]["points"][0]=[1.0,2.0]
        b["strokes"][1]["label"]="other"
        i,p=build_index([a,a,b])
        self.assertEqual(len(i["entries"]),2)
        self.assertEqual(len(i["exact_geometry_groups"]),1)
        self.assertEqual(len(p),2)
        self.assertEqual(json.loads(p[validate(b)["key"]])["strokes"][1]["label"],"other")
        self.assertEqual({e["provenance"]["author"] for e in i["entries"].values()},{"a","b"})

    def test_distinct_geometry(self):
        a=sample()
        variations=[sample(region=101000),sample(frame="source-v1")]
        for mutate in (lambda x:x["strokes"].reverse(),lambda x:x["strokes"][0]["points"].pop(1),
                       lambda x:x["strokes"][1].update(closed=True),lambda x:x["strokes"][1]["points"].reverse(),
                       lambda x:x["strokes"][1]["points"].__setitem__(1,[5,6.000000001]),
                       lambda x:x["strokes"].__setitem__(slice(None),[{"points":x["strokes"][0]["points"]+x["strokes"][1]["points"]}])):
            b=copy.deepcopy(a); mutate(b); variations.append(b)
        # Reverse a palindromic sequence is exactly equal; use reversal of nonpalindrome below.
        variations.pop(5)
        b=copy.deepcopy(a);b["strokes"][0]["points"].reverse();variations.append(b)
        for b in variations:
            self.assertNotEqual(validate(a)["geometry_sha256"],validate(b)["geometry_sha256"])

    def test_conflict_and_new_version(self):
        a=sample(); b=copy.deepcopy(a);b["name"]="new name"
        with self.assertRaises(ValueError): build_index([a,b])
        b["version"]="2"
        i,_=build_index([a,b]);self.assertEqual(len(i["entries"]),2)

    def test_no_simplification_or_clamping(self):
        a=sample(region=200000)
        pts=[[i, i*0.5] for i in range(101)]+[[2048,0]]
        a["strokes"][0]["points"]=pts
        x=preview(a)
        self.assertFalse(x["native_previewable"])
        self.assertEqual(x["route"],a)
        self.assertEqual(len(x["route"]["strokes"][0]["points"]),102)
        self.assertFalse(x["gps_import_implemented"])
        self.assertIn("outside native extent",x["entry"]["warnings"])

    def test_source_warning_preserved(self):
        a=sample(); a["provenance"]["source_warnings"]=["polygon mismatch", "revised marker"]
        p=preview(a)
        self.assertEqual(p["entry"]["warnings"],["polygon mismatch","revised marker"])
        self.assertFalse(p["native_previewable"])

    def test_raw_frame_and_geometry_guard(self):
        a=sample(frame="vibe-unknown")
        self.assertFalse(preview(a)["native_previewable"])
        a["strokes"][0]["points"][0]=[True,2]
        with self.assertRaises(ValueError): validate(a)
        a["strokes"][0]["points"][0]=[float("nan"),2]
        with self.assertRaises(ValueError): validate(a)

    def test_lazy_verified_selected_read(self):
        i,p=build_index([sample(),sample(source="b")])
        keys=list(p)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            root=Path(d);(root/"routes").mkdir()
            (root/"index.json").write_text(json.dumps(i),encoding="utf8")
            # Missing second payload does not block index browse or selected route.
            path=root/"routes"/(keys[0]+".json")
            path.write_bytes(p[keys[0]])
            idx=read_index(root)
            a,e=load_selected(root,idx,keys[0])
            self.assertEqual(a,sample())
            self.assertEqual(e,i["entries"][keys[0]])
            with self.assertRaises(ValueError):load_selected(root,idx,"../bad")
            with self.assertRaises(FileNotFoundError):load_selected(root,idx,keys[1])
            a["name"]="tampered";path.write_text(json.dumps(a),encoding="utf8")
            with self.assertRaises(ValueError):load_selected(root,idx,keys[0])

if __name__ == "__main__":
    unittest.main()
