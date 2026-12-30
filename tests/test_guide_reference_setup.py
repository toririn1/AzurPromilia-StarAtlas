"""Bounded local setup, strict pinned hashes, and native Guide import UX."""
import hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication,QFileDialog,QMessageBox,QDialog
from ap_map_overlay import guide_reference_preferences as pref
from ap_map_overlay.guide_reference_dialog import GuideReferenceDialog
from ap_map_overlay import shared_route_import_dialog as sharing
from ap_map_overlay.font_ko import install_application_font

class ReferenceSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False);install_application_font(cls.app)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="guide-ref-")
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.guide=self.root/"guide-map-data.json";self.atlas=self.root/"atlas-static-catalog.json"
        self.guide.write_bytes(b'{"guide":1}');self.atlas.write_bytes(b'{"atlas":1}')
        self.path=self.root/"state"/"guide_reference_preferences.json"
        self.digests={"guide":hashlib.sha256(self.guide.read_bytes()).hexdigest(),"atlas":hashlib.sha256(self.atlas.read_bytes()).hexdigest()}
        p=patch.object(pref,"DIGESTS",self.digests);p.start();self.addCleanup(p.stop)
    def refs(self):
        return {"guide":pref.validate_reference("guide",self.guide),"atlas":pref.validate_reference("atlas",self.atlas)}
    def test_path_only_save_reopen_and_forget(self):
        refs=self.refs()
        pref.save_preferences(refs,True,path=self.path)
        data=json.loads(self.path.read_bytes())
        self.assertEqual(set(data["references"]["guide"]),{"path","sha256"})
        self.assertNotIn(b'"guide":1',self.path.read_bytes())
        self.assertEqual(pref.load_preferences(self.path),{"guide":str(self.guide),"atlas":str(self.atlas)})
        pref.save_preferences(refs,False,path=self.path)
        self.assertEqual(pref.load_preferences(self.path),{})
    def test_corrupt_stale_and_untrusted_paths(self):
        refs=self.refs();pref.save_preferences(refs,True,path=self.path)
        data=json.loads(self.path.read_bytes())
        data["references"]["guide"]["sha256"]="0"*64
        self.path.write_text(json.dumps(data),encoding="utf8")
        self.assertEqual(pref.load_preferences(self.path),{})
        self.path.write_bytes(b'{"version":1,"version":1,"references":{}}')
        self.assertEqual(pref.load_preferences(self.path),{})
        for p in ("relative.json",r"\\server\share\file.json",r"\\?\F:\file.json",r"F:\file.json:stream",r"F:\a\..\file.json",r"F:\CON.json"):
            with self.subTest(path=p),self.assertRaises((ValueError,OSError)):pref.validate_reference("guide",p)
        self.guide.write_bytes(b"changed")
        with self.assertRaises(ValueError):pref.validate_reference("guide",self.guide)
    def test_size_and_nonregular_refused(self):
        with patch("ap_map_overlay.route_catalog.MAX_BYTES",4),self.assertRaises(ValueError):
            pref.validate_reference("guide",self.guide)
        folder=self.root/"folder.json";folder.mkdir()
        with self.assertRaises((ValueError,OSError)):pref.validate_reference("guide",folder)
    def test_native_dialog_saved_revalidation_and_cancel(self):
        d=GuideReferenceDialog(preference=self.path);d.show();self.app.processEvents()
        self.assertFalse(d.continue_btn.isEnabled());self.assertFalse(d.remember.isChecked())
        d.set_file("guide",self.guide);self.assertFalse(d.continue_btn.isEnabled())
        d.set_file("atlas",self.atlas);self.assertTrue(d.continue_btn.isEnabled())
        self.assertFalse(self.path.exists())
        d.remember.setChecked(True);d.reject();self.assertFalse(self.path.exists())
        pref.save_preferences(self.refs(),True,path=self.path)
        d=GuideReferenceDialog(preference=self.path);d.show();self.app.processEvents()
        self.assertTrue(d.continue_btn.isEnabled());self.assertTrue(d.remember.isChecked())
        out=os.environ.get("STARATLAS_GUIDE_SETUP_QA")
        if out:
            Path(out).mkdir(parents=True,exist_ok=True);self.assertTrue(d.grab().save(str(Path(out)/"remembered.png")))
        d.close()
        self.guide.unlink()
        stale=GuideReferenceDialog(preference=self.path);stale.show();self.app.processEvents()
        self.assertFalse(stale.continue_btn.isEnabled());self.assertIn("다시 선택",stale.status_labels["guide"].text())
        self.assertIn("검증 완료",stale.status_labels["atlas"].text())
        if out:self.assertTrue(stale.grab().save(str(Path(out)/"missing.png")))
        stale.close()
        self.assertTrue(self.path.is_file())

BASE=os.environ.get("GUIDE_SHARED_FIXTURE_ROOT")
@unittest.skipUnless(BASE,"User-provided pinned reference fixture not installed")
class ActualGuideSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False);install_application_font(cls.app)
    def test_real_import_preview_uses_saved_references_and_no_route_write(self):
        root=Path(BASE)
        with tempfile.TemporaryDirectory(prefix="guide-ref-actual-") as tmp:
            state=Path(tmp)/"guide_reference_preferences.json"
            paths={"guide":root/"interop-guide-preview/guide-map-data.json","atlas":root/"interop-guide-preview/atlas-static-catalog.json"}
            refs={k:pref.validate_reference(k,p) for k,p in paths.items()}
            pref.save_preferences(refs,True,path=state)
            d=GuideReferenceDialog(preference=state)
            self.assertTrue(d.continue_btn.isEnabled())
            self.assertTrue(d.remember.isChecked())
            before=state.read_bytes()
            def cancel(msg):
                self.assertIn("125",msg.text())
                self.assertIn("가이드",msg.text())
                self.assertNotIn("Vibe",msg.text())
                return int(QDialog.DialogCode.Rejected)
            with patch.object(sharing,"_choose_source",return_value=(sharing.GUIDE,True)),patch.object(sharing,"_pick",return_value=str(root/"public-routes-guide/guide-public-list.json")),patch("ap_map_overlay.guide_reference_dialog.choose_guide_references",return_value=(d.refs,True)),patch.object(pref,"preference_file",return_value=state),patch.object(QMessageBox,"exec",cancel),patch("socket.socket",side_effect=AssertionError("network forbidden")),patch.object(QFileDialog,"getExistingDirectory",side_effect=AssertionError("unexpected save folder")):
                self.assertIsNone(sharing.import_shared_catalog(None,None,None))
            self.assertEqual(state.read_bytes(),before)
            self.assertEqual(list(Path(tmp).iterdir()),[state])
            d.close()
if __name__=="__main__":unittest.main()
