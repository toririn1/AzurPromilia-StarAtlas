"""Portable package manifest and diagnostic save path; no build or game I/O."""
from pathlib import Path
from types import SimpleNamespace
import unittest
import os
from unittest.mock import MagicMock,Mock,patch

from scripts import build_release as b
from ap_map_overlay import control_hub_window as hub

class PackageManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files=b.manifest()

    def test_localized_assets_explicit_and_complete(self):
        expected={b.STATIC/p for p in (
            "localized_names_ko.json","localized_poi_names_ko.json",
            "localized_exhaustive_map_ko.json","assets/ai_check.svg",
            "assets/ai_chevron_down.svg","assets/ai_chevron_up.svg",
            "assets/fonts/PretendardVariable.ttf","assets/fonts/PretendardVariable.woff2",
            "assets/fonts/Pretendard-OFL.txt","assets/fonts/FONT_SOURCE.json",
            "assets/fonts/NanumSquareRoundB.ttf","assets/fonts/NanumSquareRound-OFL.txt",
            "assets/fonts/NanumSquareRound-SOURCE.json")}
        self.assertEqual(expected,{b.STATIC/p for p in b.KOREAN_ASSETS})
        self.assertTrue(expected.issubset(self.files))
        self.assertEqual(len(self.files),len(set(self.files)))
        self.assertEqual(self.files,sorted(self.files))

    def test_private_never_selected_or_approved(self):
        for name in ("state/user_progress.json","logs/diagnostics.zip",".venv/a.dll",
                     "family-index-local.json","some/family-candidates-local.json",
                     "vibe-curated-route-index.json","terrain-elevation-source/data.json",
                     "any/guide-h-100.webp","height-raster-manifest.json","guide-map-height-meta.json",
                     "private/name_crosswalk_ko.json","public-routes-vibe/docs.txt",
                     "catalog_imports/receipt.json","browser/Login Data","secrets/.env.local","keys/example.pfx"):
            with self.subTest(name=name),self.assertRaises(ValueError):
                b.check_public_name(name)
        for name in self.files:b.check_public_name(name)
        self.assertTrue(all(name.is_relative_to(b.RAW) or name.is_relative_to(b.STATIC)
                            or name.is_relative_to(Path("native_atlas")) for name in self.files))

    def test_release_docs_including_original_license(self):
        for name in ("LICENSE","README_KO.md","README_EN.md","README_LOCAL_KO.md",
                     "ASSET_ATTRIBUTIONS.md","THIRD_PARTY_NOTICES.md",b.README):
            self.assertIn(name,b.RELEASE_DOCS)
            self.assertTrue((b.ROOT/name).is_file())
            b.check_public_name(name)
        self.assertEqual(b.DISTRIBUTION_REVIEW,"asset_and_dependency_rights_unverified")

    def test_workshop_hook_never_derives_from_update_test_endpoint(self):
        work=MagicMock()
        with patch.dict(os.environ,{"AP_WORKSHOP_API_URL":"","AP_UPDATE_CHECK_URL":"https://update.invalid/check"}):
            self.assertEqual(b.workshop_hook(work),[])
        work.__truediv__=Mock(return_value=Mock())
        with patch.dict(os.environ,{"AP_WORKSHOP_API_URL":"https://workshop.invalid/atlas/","AP_UPDATE_CHECK_URL":"https://update.invalid/check"}):
            args=b.workshop_hook(work)
        self.assertEqual(args[0],"--runtime-hook")
        self.assertIn("'https://workshop.invalid/atlas'",work.__truediv__.return_value.write_text.call_args.args[0])

    def test_diagnostic_chooses_portable_default_no_write_if_cancelled(self):
        diag=Mock()
        diag.sample_summary.return_value=(True,2,0)
        diag.stop.return_value=2
        fake=SimpleNamespace(engine=SimpleNamespace(camera_diagnostic=diag))
        folder=str(b.ROOT/"synthetic-documents")
        with patch.dict(os.environ,{"AP_DIAGNOSTIC_DRIVE":""}), \
             patch.object(hub.QStandardPaths,"writableLocation",return_value=folder), \
             patch.object(hub.QFileDialog,"getSaveFileName",return_value=("","")) as chooser:
            hub.ControlHubWindow.save_camera_diagnostic(fake)
        suggested=Path(chooser.call_args.args[2])
        self.assertEqual(suggested.parent,Path(folder))
        self.assertRegex(suggested.name,r"^StarAtlas-camera-\d{8}-\d{6}(?:-\d+)?\.zip$")
        diag.stop.assert_not_called()
        diag.export.assert_not_called()
        chosen=str(b.ROOT/"synthetic-selected"/"camera.zip")
        diag.export.return_value=2
        with patch.dict(os.environ,{"AP_DIAGNOSTIC_DRIVE":""}), \
             patch.object(hub.QStandardPaths,"writableLocation",return_value=""), \
             patch.object(hub.QFileDialog,"getSaveFileName",return_value=(chosen,"")) as chooser, \
             patch.object(hub.QMessageBox,"information"), \
             patch.object(hub,"diagnostic_zip_path",side_effect=Path):
            hub.ControlHubWindow.save_camera_diagnostic(fake)
        suggested=Path(chooser.call_args.args[2])
        self.assertEqual(suggested.parent,Path("."))
        self.assertRegex(suggested.name,r"^StarAtlas-camera-\d{8}-\d{6}(?:-\d+)?\.zip$")
        diag.export.assert_called_once_with(chosen)
if __name__=="__main__":
    unittest.main()
