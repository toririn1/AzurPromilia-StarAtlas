"""Route-only runtime slot export; actual static map and isolated GPS store."""
import copy,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
from PyQt6.QtWidgets import QApplication,QInputDialog,QDialog,QFileDialog,QMessageBox,QComboBox
from ap_map_overlay import route_catalog as rc
from ap_map_overlay.font_ko import install_application_font
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator,native_point_in_bounds
from ap_map_overlay.easy_route_core import groups_for,union_ids
from ap_map_overlay.manual_warp_route import build
from ap_map_overlay.exact_route_import import prepare_exact_import,confirm_exact_import
from ap_map_overlay.guidance_route_export import export_payload
from ap_map_overlay.guidance_route_export_dialog import export_guidance_dialog
from ap_map_overlay import guidance_route_export_dialog as export_ui
from ap_map_overlay.staratlas_route_files import load_route_files

class TestGuidanceExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_application_font(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="guidance-export-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.db=MapDatabase(state_file=self.root/"progress.json")
        self.gps=GpsNavigator(self.db,self.root/"gps.json")
        self.area=self.db.areas[100000]
        self.points=self.db.pois_by_area[100000]
    def fixture(self):
        aid=100000
        ids=union_ids([groups_for(self.points,aid,"shiny",q)[0] for q in ("nightfall","phantomfly","\uc545\uc18c\ub85c\ub4dc")])
        anchors=[p.id for p in self.points if p.category=="teleport" and native_point_in_bounds(self.area,p.native_px,p.native_py)]
        plan=build(ids,aid,ids[0],"fixture warp",self.db.poi_by_id,self.area,native_point_in_bounds,confirmed_warp_ids=anchors,manual_warp_from_current=True,penalty=400)
        self.assertGreater(plan["anchor_count"],0)
        route=plan["route"]
        token=prepare_exact_import(self.gps,route,allow_coordinate_only=True,allow_manual_warps=True)
        snap,receipt=confirm_exact_import(self.gps,route,confirmation=token)
        return route,snap,receipt
    def state(self):
        return (self.gps.get_snapshot(),(self.root/"gps.json").read_bytes(),(self.root/"progress.json").read_bytes())
    def test_imported_saved_and_current_identical(self):
        route,snap,receipt=self.fixture()
        before=self.state()
        with patch("socket.socket",side_effect=AssertionError("network forbidden")):
            exported=export_payload(self.gps,snap.route_id)
        self.assertEqual(exported,route)
        self.assertEqual(load_route_files([rc._encode(exported)],db=self.db),[route])
        self.assertEqual(self.state(),before)
        self.gps.start_new_route()
        before=self.state()
        self.assertEqual(export_payload(self.gps,snap.route_id),route)
        self.assertEqual(self.state(),before)
        self.assertNotIn("active_idx",exported)
        self.assertNotIn("backup_sha256",exported)
    def test_tampered_receipt_and_edited_geometry(self):
        route,snap,receipt=self.fixture()
        before=self.state()
        original=receipt.read_bytes()
        record=rc._read(receipt)
        record["original_payload"]["name"]="changed"
        receipt.write_bytes(rc._encode(record))
        with self.assertRaises(ValueError):export_payload(self.gps,snap.route_id)
        self.assertEqual(self.state(),before)
        receipt.write_bytes(original)
        p=snap.waypoints[0]
        self.gps.add_waypoint_native(p.area_id,p.native_px,p.native_py,snap_poi_radius_px=0)
        before=self.state()
        with self.assertRaises(ValueError):export_payload(self.gps,snap.route_id)
        self.assertEqual(self.state(),before)
    def test_single_destination_imported_original(self):
        from ap_map_overlay.native_map_dialog import _single_destination_payload
        p=next(p for p in self.points if native_point_in_bounds(self.area,p.native_px,p.native_py))
        route=_single_destination_payload(self.db,p.id,p.area_id)
        token=prepare_exact_import(self.gps,route,allow_coordinate_only=True)
        snap,_=confirm_exact_import(self.gps,route,confirmation=token)
        before=self.state()
        exported=export_payload(self.gps,snap.route_id)
        self.assertEqual(exported,route)
        self.assertEqual(load_route_files([rc._encode(exported)],db=self.db),[route])
        self.assertEqual(self.state(),before)
    def test_local_geometry_and_unsafe_roles(self):
        valid=[p for p in self.points if native_point_in_bounds(self.area,p.native_px,p.native_py)]
        for p in valid[:2]:self.gps.add_waypoint_native(p.area_id,p.native_px,p.native_py,snap_poi_radius_px=0)
        before=self.state()
        selected=self.gps.get_snapshot()
        exported=export_payload(self.gps,selected.route_id)
        self.assertEqual(exported["source"],"local-route-draft")
        self.assertEqual(exported["strokes"][0]["points"],[[p.native_px,p.native_py] for p in selected.waypoints])
        self.assertEqual(load_route_files([rc._encode(exported)],db=self.db),[exported])
        self.assertEqual(self.state(),before)
        p=valid[2];self.gps.add_waypoint_native(p.area_id,p.native_px,p.native_py,snap_poi_radius_px=0,label="different")
        with self.assertRaises(ValueError):export_payload(self.gps,selected.route_id)
    def test_actual_dialog_saved_selection_and_no_overwrite(self):
        route,snap,receipt=self.fixture()
        self.gps.start_new_route()
        before=self.state();target=self.root/"export.json"
        def choose(dialog):
            dialog.show();self.app.processEvents()
            combo=dialog.findChild(QComboBox)
            self.assertEqual(combo.count(),1)
            self.assertIn("fixture warp",combo.currentText())
            out=os.environ.get("STARATLAS_GUIDANCE_EXPORT_QA")
            if out:
                Path(out).mkdir(parents=True,exist_ok=True)
                dialog.grab().save(str(Path(out)/"slot.png"))
            dialog.close()
            return int(QDialog.DialogCode.Accepted)
        def accept(msg):
            self.assertIn("fixture warp",msg.text())
            msg.show();self.app.processEvents()
            out=os.environ.get("STARATLAS_GUIDANCE_EXPORT_QA")
            if out:msg.grab().save(str(Path(out)/"preview.png"))
            next(b for b in msg.buttons() if msg.buttonRole(b)==QMessageBox.ButtonRole.AcceptRole).click()
            return int(QDialog.DialogCode.Accepted)
        with patch.object(QInputDialog,"exec",choose),patch.object(QMessageBox,"exec",accept),patch.object(QFileDialog,"getSaveFileName",return_value=(str(target),"")),patch("ap_map_overlay.guidance_route_export_dialog._notice"):
            self.assertEqual(export_guidance_dialog(None,self.gps),target)
            self.assertEqual(target.read_bytes(),rc._encode(route))
            self.assertIsNone(export_guidance_dialog(None,self.gps))
            self.assertEqual(target.read_bytes(),rc._encode(route))
        with patch.object(QInputDialog,"exec",return_value=int(QDialog.DialogCode.Rejected)):
            self.assertIsNone(export_guidance_dialog(None,self.gps))
        self.assertEqual(self.state(),before)
    def test_empty_dialog_explains_next_action(self):
        snapshot=self.gps.get_snapshot()
        path=self.root/"gps.json";before=path.read_bytes() if path.exists() else None
        progress=(self.root/"progress.json").read_bytes()
        notices=[]
        def accept_notice(msg):
            msg.show();self.app.processEvents()
            notices.append((msg.windowTitle(),msg.text()))
            next(b for b in msg.buttons() if msg.buttonRole(b)==QMessageBox.ButtonRole.AcceptRole).click()
            return int(QDialog.DialogCode.Accepted)
        with patch.object(QMessageBox,"exec",accept_notice),patch.object(QInputDialog,"exec",side_effect=AssertionError("empty picker forbidden")),patch.object(QFileDialog,"getSaveFileName",side_effect=AssertionError("empty save forbidden")):
            self.assertIsNone(export_guidance_dialog(None,self.gps))
        self.assertEqual(len(notices),1)
        self.assertIn("내보낼 안내 경로 없음",notices[0][0])
        self.assertIn("파밍 경로",notices[0][1])
        self.assertEqual(self.gps.get_snapshot(),snapshot)
        self.assertEqual(path.read_bytes() if path.exists() else None,before)
        self.assertEqual((self.root/"progress.json").read_bytes(),progress)

    def test_suffix_confirmation_final_path_cancel_and_collision(self):
        valid=[p for p in self.points if native_point_in_bounds(self.area,p.native_px,p.native_py)]
        for p in valid[:2]:self.gps.add_waypoint_native(p.area_id,p.native_px,p.native_py,snap_poi_radius_px=0)
        before=self.state()
        folder=self.root/("길고 읽을 수 있어야 하는 저장 위치 "*3).strip();folder.mkdir()
        original=folder/"경로 테스트.txt";target=original.with_suffix(".json")
        messages=[];allow_suffix=[False]
        def choose(dialog):
            dialog.show();self.app.processEvents();dialog.close()
            return int(QDialog.DialogCode.Accepted)
        def click(msg):
            msg.show();self.app.processEvents()
            messages.append((msg.windowTitle(),msg.text()))
            role=QMessageBox.ButtonRole.RejectRole if msg.windowTitle()=="JSON 파일 이름 확인" and not allow_suffix[0] else QMessageBox.ButtonRole.AcceptRole
            self.assertLessEqual(msg.width(),msg.screen().availableGeometry().width())
            out=os.environ.get("STARATLAS_GUIDANCE_EXPORT_QA")
            if out and msg.windowTitle()=="저장 완료":
                Path(out).mkdir(parents=True,exist_ok=True)
                name="success-suffix.png" if "확장자" in msg.text() else "success.png"
                msg.grab().save(str(Path(out)/name))
            next(b for b in msg.buttons() if msg.buttonRole(b)==role).click()
            return int(QDialog.DialogCode.Accepted)
        with patch.object(QInputDialog,"exec",choose),patch.object(QMessageBox,"exec",click),patch.object(QFileDialog,"getSaveFileName",return_value=(str(original),"")):
            self.assertIsNone(export_guidance_dialog(None,self.gps))
            self.assertFalse(target.exists());self.assertFalse(original.exists())
            self.assertIn(str(target),messages[-1][1])
            allow_suffix[0]=True
            self.assertEqual(export_guidance_dialog(None,self.gps),target)
            self.assertFalse(original.exists());raw=target.read_bytes()
            self.assertEqual(messages[-1][0],"저장 완료")
            self.assertIn(str(target),messages[-1][1]);self.assertIn("확장자",messages[-1][1])
            self.assertIsNone(export_guidance_dialog(None,self.gps))
            self.assertEqual(target.read_bytes(),raw)
            self.assertEqual(messages[-1][0],"저장 실패")
            self.assertIn(str(target),messages[-1][1]);self.assertIn("덮어쓰지",messages[-1][1])
        messages.clear()
        with patch.object(QInputDialog,"exec",choose),patch.object(QMessageBox,"exec",click),patch.object(QFileDialog,"getSaveFileName",return_value=("","")):
            self.assertIsNone(export_guidance_dialog(None,self.gps))
            self.assertEqual(len(messages),1) # existing preview, no success/error
        messages.clear()
        upper=self.root/"경로.JSON"
        with patch.object(QInputDialog,"exec",choose),patch.object(QMessageBox,"exec",click),patch.object(QFileDialog,"getSaveFileName",return_value=(str(upper),"")):
            self.assertEqual(export_guidance_dialog(None,self.gps),upper)
            self.assertEqual(upper.read_bytes(),raw)
            self.assertNotIn("확장자",messages[-1][1])
            self.assertIn(str(upper),messages[-1][1])
        failed=self.root/"failed.json"
        with patch.object(QInputDialog,"exec",choose),patch.object(QMessageBox,"exec",click),patch.object(QFileDialog,"getSaveFileName",return_value=(str(failed),"")),patch.object(export_ui.os,"fsync",side_effect=OSError("synthetic disk full")):
            self.assertIsNone(export_guidance_dialog(None,self.gps))
            self.assertFalse(failed.exists());self.assertFalse(list(self.root.glob(".StarAtlas-export-*.tmp")))
            self.assertEqual(messages[-1][0],"저장 실패")
            self.assertIn("저장 공간",messages[-1][1]);self.assertIn(str(failed),messages[-1][1])
        self.assertEqual(self.state(),before)

class TestAtomicGuidanceFile(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix="guidance-atomic-")
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.target=self.root/"route.json"
        self.payload=b'{"route":[1,2,3]}'
    def assert_no_temp(self):
        self.assertFalse(list(self.root.glob(".StarAtlas-export-*.tmp")))

    def test_atomic_success_and_existing_file(self):
        self.assertIsNone(export_ui._write_export_file(self.target,self.payload))
        self.assertEqual(self.target.read_bytes(),self.payload);self.assert_no_temp()
        with self.assertRaises(FileExistsError):
            export_ui._write_export_file(self.target,b"cannot replace")
        self.assertEqual(self.target.read_bytes(),self.payload);self.assert_no_temp()

    def test_partial_write_and_fsync_failure_never_publish(self):
        real=tempfile.NamedTemporaryFile
        @contextmanager
        def partial(*args,**kwargs):
            with real(*args,**kwargs) as stream:
                write=stream.write
                def fail(data):
                    write(data[:4])
                    raise OSError("synthetic write failure")
                stream.write=fail
                yield stream
        with patch.object(export_ui.tempfile,"NamedTemporaryFile",side_effect=partial):
            with self.assertRaises(OSError):export_ui._write_export_file(self.target,self.payload)
        self.assertFalse(self.target.exists());self.assert_no_temp()
        with patch.object(export_ui.os,"fsync",side_effect=OSError("synthetic disk full")):
            with self.assertRaises(OSError):export_ui._write_export_file(self.target,self.payload)
        self.assertFalse(self.target.exists());self.assert_no_temp()

    def test_collision_after_temp_fully_written(self):
        publish=export_ui._publish_no_overwrite
        def racer(source,destination):
            self.assertEqual(source.parent,destination.parent)
            self.assertEqual(source.read_bytes(),self.payload)
            self.assertFalse(destination.exists())
            destination.write_bytes(b"another writer")
            return publish(source,destination)
        with patch.object(export_ui,"_publish_no_overwrite",side_effect=racer):
            with self.assertRaises(FileExistsError):export_ui._write_export_file(self.target,self.payload)
        self.assertEqual(self.target.read_bytes(),b"another writer");self.assert_no_temp()

    def test_hardlink_publication_cleanup_when_supported(self):
        # Exercise the POSIX-style publication/cleanup path on the scratch
        # filesystem without mocking pathlib's platform selector for file IO.
        source=self.root/"probe";probe=self.root/"probe-link";source.write_bytes(b"probe")
        try:os.link(source,probe)
        except OSError:self.skipTest("scratch filesystem does not support hard links")
        probe.unlink();source.unlink()
        def publish(temp,target):
            os.link(temp,target)
            return False
        with patch.object(export_ui,"_publish_no_overwrite",side_effect=publish):
            self.assertIsNone(export_ui._write_export_file(self.target,self.payload))
            self.assertEqual(self.target.read_bytes(),self.payload);self.assert_no_temp()
            with self.assertRaises(FileExistsError):export_ui._write_export_file(self.target,b"replacement")
            self.assertEqual(self.target.read_bytes(),self.payload);self.assert_no_temp()

    def test_portable_publisher_uses_no_overwrite_link(self):
        # Paths are constructed before the short platform mock to avoid changing
        # pathlib's host class; verify dispatch without requiring a POSIX host.
        source=self.root/"source";source.write_bytes(self.payload)
        with patch.object(export_ui.os,"name","posix"),patch.object(export_ui.os,"link") as link,patch.object(export_ui.os,"rename",side_effect=AssertionError("POSIX rename may overwrite")):
            self.assertFalse(export_ui._publish_no_overwrite(source,self.target))
            link.assert_called_once_with(source,self.target)
        self.assertFalse(self.target.exists())

if __name__=="__main__":unittest.main()
