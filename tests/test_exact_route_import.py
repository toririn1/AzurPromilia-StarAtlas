import copy
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from ap_map_overlay.database import MapProjection
from ap_map_overlay.gps_router import GpsNavigator
from ap_map_overlay.exact_route_import import prepare_exact_import,confirm_exact_import
from ap_map_overlay.route_catalog import NATIVE,SCHEMA

def route():
    return {"schema":SCHEMA,"source":"fixture","route_id":"1","version":"1","name":"same name","region":100000,
            "coord_frame":NATIVE,"provenance":{"url":"https://example.org/route","revision":"1","retrieved_at":"2026-12-28",
            "geometry_status":"verified_exact","author":"fixture"},
            "strokes":[{"label":"A","closed":False,"points":[[100.125,100],[100.125,100],[150,200]]},
                       {"label":"B","closed":False,"points":[[150,200],[300,300]]}]}

class TestExactImport(unittest.TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.path=self.temp/"gps_route.json"
        proj=MapProjection(8192,8192,8192,8192,0,0,0)
        area=SimpleNamespace(area_id=100000,projection=proj,boundary_z7=[(10,10),(700,10),(700,700),(10,700)])
        self.db=SimpleNamespace(areas={100000:area},pois_by_area={},gps_follow_mode="strict")
        self.nav=GpsNavigator(self.db,self.path)
        self.enterContext(patch("ap_map_overlay.exact_route_import.is_enabled",return_value=True))
        self.enterContext(patch("ap_map_overlay.gps_router.is_enabled",return_value=True))
        self.enterContext(patch("ap_map_overlay.modules.route_segments.is_enabled",return_value=True))

    def apply_route(self,a,**kw):
        token=prepare_exact_import(self.nav,a,**kw)
        return confirm_exact_import(self.nav,a,confirmation=token)

    def test_preserve_backup_reload_duplicate_and_archive(self):
        self.nav.add_waypoint_native(100000,40,40)
        old=self.nav.get_snapshot(); before=self.path.read_bytes()
        a=route()
        token=prepare_exact_import(self.nav,a)
        self.assertEqual(self.path.read_bytes(),before)
        new,receipt_path=confirm_exact_import(self.nav,a,confirmation=token)
        self.assertEqual(new.saved_routes,(old.as_saved(),))
        self.assertNotEqual(new.route_id,old.route_id)
        self.assertEqual(new.active_idx,0)
        self.assertEqual([(p.native_px,p.native_py,p.segment_id) for p in new.waypoints],
                         [(100.125,100,0),(100.125,100,0),(150,200,0),(150,200,1),(300,300,1)])
        self.assertEqual(len({p.uid for p in new.waypoints}),5)
        self.assertFalse(new.connected(2))
        rec=json.loads(receipt_path.read_text(encoding="utf8"));self.assertEqual(rec["original_payload"],a)
        self.assertEqual((receipt_path.parent/(new.route_id+".before.json")).read_bytes(),before)
        loaded=GpsNavigator(self.db,self.path)
        self.assertEqual(loaded.get_snapshot(),new)
        # Duplicate vertices are distinct stations; exactly one advances per observation.
        first=new.waypoints[0]
        event=loaded.update_player_position(100000,first.wx,first.wz)
        self.assertEqual(event["reached_index"],0)
        event=loaded.update_player_position(100000,first.wx,first.wz)
        self.assertEqual(event["reached_index"],1)
        self.assertEqual(loaded.get_snapshot().waypoints,new.waypoints)

    def test_polygon_warning_reject(self):
        for change in (lambda a:a["strokes"][0]["points"].__setitem__(0,[701,700]),
                       lambda a:a["strokes"][0]["points"].__setitem__(0,[10,20]),
                       lambda a:a["provenance"].update(source_warnings=["outside polygon"]),
                       lambda a:a["provenance"].update(geometry_status="corrected"),
                       lambda a:a["strokes"][0].update(poi_ids=["unverified",None,None])):
            a=route();change(a)
            with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)
        self.assertFalse(self.path.exists())

    def test_closed_unknown_requires_one_pass(self):
        a=route();a["strokes"][0]["closed"]=None;a["strokes"][1]["closed"]=True
        with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)
        new,rec=self.apply_route(a,allow_one_pass=True)
        self.assertEqual(len(new.waypoints),5)
        self.assertEqual(json.loads(rec.read_text(encoding="utf8"))["original_payload"],a)

    def test_coordinate_only_explicit_and_preserves_source(self):
        a=route()
        # Known/canonical and unknown IDs both require explicit disclosure.
        self.db.pois_by_area[100000]=[SimpleNamespace(id="canonical-known", native_px=100.125, native_py=100)]
        a["strokes"][0]["poi_ids"]=["canonical-known",None,"unknown-external"]
        a["strokes"][1]["poi_ids"]=[123,None]
        with self.assertRaises(ValueError):
            prepare_exact_import(self.nav,a)
        with self.assertRaises(ValueError):
            prepare_exact_import(self.nav,a,allow_one_pass=True)
        self.assertFalse(self.path.exists())
        token=prepare_exact_import(self.nav,a,allow_coordinate_only=True)
        self.assertTrue(token["requires_coordinate_only"])
        self.assertTrue(token["allow_coordinate_only"])
        self.assertFalse(token["requires_one_pass"])
        self.assertIn("완료 기록 연동 없음",token["coordinate_warning"])
        self.assertFalse(self.path.exists())
        new,rec=confirm_exact_import(self.nav,a,confirmation=token)
        self.assertEqual([(p.native_px,p.native_py,p.segment_id) for p in new.waypoints],
                         [(100.125,100,0),(100.125,100,0),(150,200,0),(150,200,1),(300,300,1)])
        self.assertTrue(all(p.poi_id is None for p in new.waypoints))
        self.assertEqual(GpsNavigator(self.db,self.path).get_snapshot(),new)
        receipt=json.loads(rec.read_text(encoding="utf8"))
        self.assertEqual(receipt["original_payload"],a)
        self.assertEqual(receipt["confirmation"],token)
        first=new.target
        # A linked POI marked completed must not advance a coordinate-only waypoint
        # from the existing wider POI completion radius.
        event=self.nav.update_player_position(100000,first.wx+20,first.wz,
                                              done_poi_ids={"canonical-known"})
        self.assertIsNone(event)
        self.assertEqual(self.nav.get_snapshot().active_idx,0)

    def test_coordinate_choice_stale_and_independent(self):
        a=route()
        a["strokes"][0]["closed"]=None
        a["strokes"][0]["poi_ids"]=["source-one",None,None]
        with self.assertRaises(ValueError):
            prepare_exact_import(self.nav,a,allow_one_pass=True)
        with self.assertRaises(ValueError):
            prepare_exact_import(self.nav,a,allow_coordinate_only=True)
        tok=prepare_exact_import(self.nav,a,allow_one_pass=True,allow_coordinate_only=True)
        for edits in ({"allow_coordinate_only":False},{"allow_one_pass":False},
                      {"requires_coordinate_only":False},{"coordinate_warning":""}):
            with self.assertRaises(ValueError):
                confirm_exact_import(self.nav,a,confirmation={**tok,**edits})
        a["strokes"][0]["poi_ids"][0]="different-source"
        with self.assertRaises(ValueError):
            confirm_exact_import(self.nav,a,confirmation=tok)
        self.assertFalse(self.path.exists())
        # Source linkage choice never waives native bounds/registration rules.
        a["strokes"][0]["points"][0]=[701,700]
        with self.assertRaises(ValueError):
            prepare_exact_import(self.nav,a,allow_one_pass=True,allow_coordinate_only=True)


    def test_raw_exact_transform_only(self):
        a=route();st=a["strokes"][0];st["points_map"]=[[x*2,y*2] for x,y in st["points"]];st["map_frame"]="example"
        with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)
        a["provenance"]["native_transform"]={"source_frame":"example","scale":[0.5,0.5],"offset":[0,0],"evidence":"fixture"}
        prepare_exact_import(self.nav,a)
        st["points"][0]=[100.124,100]
        with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)

    def test_guide_affine_roundoff_only_not_correction(self):
        a=route()
        a["source"]="promilia-guide"
        st=a["strokes"][0]
        st["points_map"]=[[x,y] for x,y in st["points"]]
        st["map_frame"]="promilia-guide-uv10000-v1"
        trans={"source_frame":"promilia-guide-uv10000-v1","scale":[1,1],"offset":[0,0],"evidence":"verified source"}
        a["provenance"]["native_transform"]=trans
        st["points"][0][0]+=9.095e-13
        orig=st["points"][0][0]
        with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)
        trans["algorithm"]="guide-uv-world-native-v1"
        a["source"]="unrelated-source"
        with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)
        a["source"]="promilia-guide"
        token=prepare_exact_import(self.nav,a)
        self.assertEqual(st["points"][0][0],orig)
        for diff in (1e-6,0.1):
            st["points"][0][0]=100.125+diff
            with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)
        st["points"][0][0]=orig
        new,rec=confirm_exact_import(self.nav,a,confirmation=token)
        self.assertEqual(new.waypoints[0].native_px,orig)
        self.assertEqual(json.loads(rec.read_text(encoding="utf8"))["original_payload"],a)

    def test_stale_and_same_name_do_not_reuse(self):
        a=route();tok=prepare_exact_import(self.nav,a)
        self.nav.add_waypoint_native(100000,40,40)
        with self.assertRaises(ValueError):confirm_exact_import(self.nav,a,confirmation=tok)
        first,_=self.apply_route(a)
        a["version"]="2";a["strokes"][0]["points"][0]=[101,102]
        second,_=self.apply_route(a)
        self.assertNotEqual(first.route_id,second.route_id)
        self.assertEqual((second.target.native_px,second.target.native_py),(101,102))
        self.assertIn(first.as_saved(),second.saved_routes)

    def test_payload_changed_and_module_disabled_and_publish_failure(self):
        a=route();tok=prepare_exact_import(self.nav,a)
        a["strokes"][0]["label"]="other"
        with self.assertRaises(ValueError):confirm_exact_import(self.nav,a,confirmation=tok)
        with patch("ap_map_overlay.exact_route_import.is_enabled",return_value=False):
            with self.assertRaises(ValueError):prepare_exact_import(self.nav,a)
        self.nav.add_waypoint_native(100000,40,40)
        old=self.nav.get_snapshot(); before=self.path.read_bytes()
        token=prepare_exact_import(self.nav,a)
        with patch.object(self.nav,"_publish",side_effect=OSError("failure")):
            with self.assertRaises(OSError):confirm_exact_import(self.nav,a,confirmation=token)
        self.assertEqual(self.nav.get_snapshot(),old)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(len(list((self.path.parent/"catalog_imports").glob("*.receipt.json"))),0)
        self.assertEqual(len(list((self.path.parent/"catalog_imports").glob("*.before.json"))),1)

    def test_import_labels_follow_known_provenance(self):
        a=route();a["source"]="local-route-draft";a["provenance"].update(source_kind="local recommendation",url="local://staratlas/easy-route")
        local,_=self.apply_route(a)
        self.assertEqual(local.route_name,"내 경로 · same name")
        public,_=self.apply_route(route())
        self.assertEqual(public.route_name,"공개 · same name")
        self.assertEqual(public.saved_routes[-1],local.as_saved())

if __name__=="__main__":
    unittest.main()
