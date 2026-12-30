"""Synthetic offline regression tests: no external account, fixture or network access."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from ap_map_overlay import route_catalog as rc
from ap_map_overlay.vibe_shared_routes import load_vibe_shared_routes
from ap_map_overlay.shared_route_snapshot import preview_changes,save_snapshot

CARD={"id":"synthetic-card","region":"valley","title":"Synthetic route","kind":"kibo",
      "memo":"Fictional test data only","by":"SYNTHETIC","stops":[
      {"x":100.0,"y":200.0,"n":"Start"},
      {"x":110.0,"y":210.0,"p":"100:999999999","n":"Source ID","c":"kibo"},
      {"x":300.0,"y":400.0,"n":"Teleport","c":"tp_minor"},
      {"x":305.0,"y":405.0,"n":"End"}]}

def parse(doc):
    return load_vibe_shared_routes(json.dumps(doc).encode(),retrieved_at="2026-12-28T00:00:00Z")

class VibeSharedTests(unittest.TestCase):
    def test_order_provenance_and_breaks(self):
        r=parse(CARD)[0]
        self.assertEqual(r["provenance"]["author"],"SYNTHETIC")
        self.assertEqual(r["provenance"]["url"],"https://azur.vibeattic.com/")
        self.assertEqual([len(s["points"]) for s in r["strokes"]],[2,2])
        self.assertEqual([p for s in r["strokes"] for p in s["points"]],
                         [[v["x"],v["y"]] for v in CARD["stops"]])
        self.assertEqual(r["strokes"][0]["poi_ids"],[None,"100:999999999"])
        self.assertTrue(all(s["closed"] is None for s in r["strokes"]))
        self.assertFalse(rc.validate(r)["warnings"])
    def test_array_and_duplicate(self):
        clone=deepcopy(CARD);clone["id"]="second"
        self.assertEqual(len(parse([CARD,clone])),2)
        with self.assertRaises(ValueError):parse([CARD,CARD])
    def test_invalid_coordinates(self):
        for x in (True,8192,-1,float("inf")):
            bad=deepcopy(CARD);bad["stops"][0]["x"]=x
            with self.subTest(x=x),self.assertRaises(ValueError):parse(bad)
    def test_unknown_region(self):
        bad=deepcopy(CARD);bad["region"]="housing"
        with self.assertRaises(ValueError):parse(bad)
    def test_unrecognized_sensitive_field(self):
        bad=deepcopy(CARD);bad["token"]="synthetic"
        with self.assertRaises(ValueError):parse(bad)
    def test_duplicate_json_key(self):
        with self.assertRaises(ValueError):load_vibe_shared_routes(b'{"id":"a","id":"b"}')
    def test_local_snapshot_immutable_and_combined(self):
        route=parse(CARD)[0]
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            parent=Path(td)
            first=save_snapshot(parent,None,None,[route],expected=preview_changes(None,[route]))
            idx=rc.read_index(first.parent); before=first.read_bytes()
            self.assertEqual(len(preview_changes(idx,[route])["same"]),1)
            other=deepcopy(CARD);other["id"]="second";other=parse(other)[0]
            changes=preview_changes(idx,[other])
            second=save_snapshot(parent,first.parent,idx,[other],expected=changes)
            self.assertEqual(first.read_bytes(),before)
            self.assertEqual(len(rc.read_index(second.parent)["entries"]),2)
            self.assertEqual(len(rc.read_index(first.parent)["entries"]),1)
    def test_snapshot_conflict_never_replaces(self):
        route=parse(CARD)[0];idx,_=rc.build_index([route])
        changed=deepcopy(route);changed["name"]="Contradictory name"
        changes=preview_changes(idx,[changed])
        self.assertEqual(len(changes["conflict"]),1)
        self.assertEqual(changes["add"],[])
        self.assertEqual(changes["revised"],[])
    def test_stale_preview_rejected(self):
        route=parse(CARD)[0]
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            parent=Path(td)
            bad=preview_changes(None,[route]); bad["add"]=[]
            with self.assertRaises(ValueError):
                save_snapshot(parent,None,None,[route],expected=bad)
            self.assertEqual(list(parent.iterdir()),[])

if __name__=="__main__":unittest.main()
