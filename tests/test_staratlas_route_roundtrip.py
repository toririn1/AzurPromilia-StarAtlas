"""Exact local route JSON roundtrip through actual native catalog dialog."""
import copy,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication,QDialog,QFileDialog,QInputDialog,QMessageBox
from ap_map_overlay import route_catalog as rc, public_route_catalog_dialog as catalog
from ap_map_overlay import route_catalog_bookmarks as bookmarks
from ap_map_overlay import shared_route_import_dialog as sharing
from ap_map_overlay.staratlas_route_files import load_route_files,MAX_FILES
from ap_map_overlay.shared_route_snapshot import preview_changes,save_snapshot
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator,native_point_in_bounds
from ap_map_overlay.easy_route_core import groups_for,union_ids
from ap_map_overlay.manual_warp_route import build
from ap_map_overlay.font_ko import install_application_font


def simple_route():
    return {"schema":rc.SCHEMA,"source":"fixture","route_id":"r","version":"1","name":"source route","region":100000,
            "coord_frame":rc.NATIVE,"provenance":{"url":"https://example.invalid/route","revision":"1","retrieved_at":"2026-12-28","author":"fixture","rights":"reference"},
            "strokes":[{"closed":False,"points":[[100,100],[200,200]],"poi_ids":[None,"point"]}]}

class RoundtripPure(unittest.TestCase):
    def test_semantic_bytes_and_exact_role_conflict(self):
        route=simple_route();index,_=rc.build_index([route])
        raw=json.dumps(route,indent=2).encode("utf-8")
        loaded=load_route_files([raw])
        self.assertEqual(loaded,[route])
        self.assertEqual(len(preview_changes(index,loaded,exact_payload=True)["same"]),1)
        other=copy.deepcopy(route);other["strokes"][0]["poi_ids"]=[None,"another"]
        self.assertEqual(rc.validate(other)["geometry_sha256"],rc.validate(route)["geometry_sha256"])
        self.assertEqual(len(preview_changes(index,[other],exact_payload=True)["conflict"]),1)
        self.assertEqual(len(preview_changes(index,[other])["same"]),1) # legacy external refresh only
        for changed in ("point_roles","manual_warps"):
            other=copy.deepcopy(route);other["provenance"][changed]=[]
            self.assertEqual(len(preview_changes(index,[other],exact_payload=True)["conflict"]),1)
        other=copy.deepcopy(route);other["version"]="2";other["provenance"]["revision"]="2"
        self.assertEqual(len(preview_changes(index,[other],exact_payload=True)["revised"]),1)

    def test_invalid_duplicate_limits(self):
        route=simple_route();raw=rc._encode(route)
        for files in ([b'{"schema":"x","schema":"y"}'],[b'[NaN]'],[b'{}'],[raw,raw],[],[raw]*(MAX_FILES+1)):
            with self.subTest(files=len(files)),self.assertRaises(ValueError):
                load_route_files(files)
        with patch.object(rc,"MAX_BYTES",len(raw)*2-1),self.assertRaises(ValueError):
            load_route_files([raw,raw])
        malformed=copy.deepcopy(route);malformed["strokes"][0]["points"][0]=[True,2]
        with self.assertRaises(ValueError):load_route_files([rc._encode(malformed)])
        tampered=copy.deepcopy(route);tampered["provenance"]["manual_warps"]=[]
        with self.assertRaises(ValueError):load_route_files([rc._encode(tampered)])
        second=copy.deepcopy(route);second["route_id"]="s"
        self.assertEqual(load_route_files([rc._encode([route,second])]),[route,second])
        self.assertEqual(load_route_files([raw,rc._encode(second)]),[route,second])

    def test_stale_and_conflict_preview_never_rewrites(self):
        route=simple_route()
        with tempfile.TemporaryDirectory(prefix="route-roundtrip-") as tmp:
            root=Path(tmp)
            initial=save_snapshot(root,None,None,[route],expected=preview_changes(None,[route],exact_payload=True),exact_payload=True)
            index=rc.read_index(initial.parent)
            before=initial.read_bytes()
            altered=copy.deepcopy(route);altered["strokes"][0]["poi_ids"]=[None,"x"]
            changes=preview_changes(index,[altered],exact_payload=True)
            self.assertEqual(len(changes["conflict"]),1)
            with self.assertRaises(ValueError):save_snapshot(root,initial.parent,index,[altered],expected=changes,exact_payload=True)
            self.assertEqual(initial.read_bytes(),before)
            revised=copy.deepcopy(route);revised["version"]="2"
            changes=preview_changes(index,[revised],exact_payload=True)
            changed_index=copy.deepcopy(index);changed_index["schema"]="wrong"
            initial.write_bytes(rc._encode(changed_index))
            with self.assertRaises(ValueError):save_snapshot(root,initial.parent,index,[revised],expected=changes,exact_payload=True)
            self.assertEqual(len(list(root.iterdir())),1)


class NativeRoundtrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False);install_application_font(cls.app)
    def test_source_chooser_is_readable_and_defaults_to_own_format(self):
        from PyQt6.QtWidgets import QComboBox
        def choose(dialog):
            self.assertLess(dialog.palette().window().color().lightness(),100)
            combo=dialog.findChild(QComboBox)
            self.assertEqual([combo.itemText(i) for i in range(combo.count())],
                             [sharing.STARATLAS,sharing.VIBE,sharing.GUIDE])
            self.assertEqual(combo.currentText(),sharing.STARATLAS)
            dialog.show();self.app.processEvents()
            output=os.environ.get("STARATLAS_ROUNDTRIP_QA")
            if output:
                Path(output).mkdir(parents=True,exist_ok=True)
                self.assertTrue(dialog.grab().save(str(Path(output)/"source-format.png")))
            dialog.close()
            return int(QDialog.DialogCode.Accepted)
        with patch.object(QInputDialog,"exec",choose):
            self.assertEqual(sharing._choose_source(None),(sharing.STARATLAS,True))
    def test_actual_export_import_warp_and_cancel(self):
        with tempfile.TemporaryDirectory(prefix="route-roundtrip-ui-") as tmp:
            root=Path(tmp);data=root/"data";data.mkdir()
            with patch.object(catalog,"_catalog_preference",return_value=data/"catalog.json"),patch.object(bookmarks,"preference_file",return_value=data/"bookmarks.json"),patch("socket.socket",side_effect=AssertionError("network forbidden")):
                db=MapDatabase(state_file=data/"progress.json")
                gps=GpsNavigator(db,data/"gps.json")
                aid=100000;area=db.areas[aid]
                pois=db.pois_by_area[aid]
                ids=union_ids([groups_for(pois,aid,"shiny",q)[0] for q in ("nightfall","phantomfly","악소로드")])
                anchors=[p.id for p in pois if p.category=="teleport" and native_point_in_bounds(area,p.native_px,p.native_py)]
                plan=build(ids,aid,ids[0],"actual private warp fixture",db.poi_by_id,area,native_point_in_bounds,confirmed_warp_ids=anchors,manual_warp_from_current=True,penalty=400)
                self.assertGreater(plan["anchor_count"],0)
                route=plan["route"]
                self.assertEqual(load_route_files([rc._encode(route)],db=db),[route])
                bad=copy.deepcopy(route);bad["provenance"]["manual_warps"][0]["warp_name"]="forged"
                with self.assertRaises(ValueError):load_route_files([rc._encode(bad)],db=db)
                gps.add_waypoint_native(aid,*route["strokes"][0]["points"][0])
                before_gps=gps.get_snapshot();gps_bytes=(data/"gps.json").read_bytes();progress_bytes=(data/"progress.json").read_bytes()
                source=save_snapshot(root,None,None,[route],expected=preview_changes(None,[route]))
                source_before=source.read_bytes()
                d=catalog.PublicRouteCatalogDialog(None,db=db,gps=gps);d.open_index(source);d.table_toggle.setChecked(True);d.show();self.app.processEvents();d.table.selectRow(0);self.app.processEvents()
                self.assertTrue(d.export_button.isEnabled())
                output=os.environ.get("STARATLAS_ROUNDTRIP_QA")
                if output:
                    Path(output).mkdir(parents=True,exist_ok=True)
                    self.assertTrue(d.grab().save(str(Path(output)/"catalog-export.png")))
                exported=root/"exported.json"
                with patch.object(QFileDialog,"getSaveFileName",return_value=(str(exported),"")),patch.object(QMessageBox,"information"):
                    d.export_button.click()
                self.assertEqual(exported.read_bytes(),rc._encode(route))
                # A second export at the same path is refused, not overwritten.
                with patch.object(QFileDialog,"getSaveFileName",return_value=(str(exported),"")),patch.object(QMessageBox,"warning") as warn:
                    d.export_button.click();warn.assert_called_once()
                self.assertEqual(exported.read_bytes(),rc._encode(route))
                # File receiver has its own existing catalog and active guidance.
                baseline=simple_route()
                dest=save_snapshot(root,None,None,[baseline],expected=preview_changes(None,[baseline]))
                old_dest=dest.read_bytes()
                d.open_index(dest)
                with patch.object(sharing,"_choose_source",return_value=(sharing.STARATLAS,True)),patch.object(QFileDialog,"getOpenFileNames",return_value=([],"")):
                    d.shared_import_button.click()
                self.assertEqual(d._root,dest.parent)
                def accept_preview(msg):
                    self.assertLess(msg.palette().window().color().lightness(),100)
                    self.assertIn("1",msg.text());self.assertIn(route["name"],msg.detailedText())
                    msg.show();self.app.processEvents()
                    if output:self.assertTrue(msg.grab().save(str(Path(output)/"import-preview.png")))
                    button=next(b for b in msg.buttons() if msg.buttonRole(b)==QMessageBox.ButtonRole.AcceptRole)
                    button.click();self.app.processEvents()
                    return int(QDialog.DialogCode.Accepted)
                with patch.object(sharing,"_choose_source",return_value=(sharing.STARATLAS,True)),patch.object(QFileDialog,"getOpenFileNames",return_value=([str(exported)],"")),patch.object(QFileDialog,"getExistingDirectory",return_value=str(root)),patch.object(QMessageBox,"exec",accept_preview):
                    d.shared_import_button.click()
                self.assertNotEqual(d._root,dest.parent)
                self.assertEqual(len(d._index["entries"]),2)
                key=rc.validate(route)["key"]
                recovered,entry=rc.load_selected(d._root,d._index,key)
                self.assertEqual(recovered,route)
                self.assertEqual(entry["payload_sha256"],rc.validate(route)["payload_sha256"])
                self.assertEqual(source.read_bytes(),source_before);self.assertEqual(dest.read_bytes(),old_dest)
                self.assertEqual(gps.get_snapshot(),before_gps)
                self.assertEqual((data/"gps.json").read_bytes(),gps_bytes)
                self.assertEqual((data/"progress.json").read_bytes(),progress_bytes)
                d.close()
if __name__=="__main__":unittest.main()
