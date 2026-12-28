"""Offline persistence and source wiring checks. No Qt, capture or game launch."""
from __future__ import annotations
import ast
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ap_map_overlay.capture_visibility import CaptureVisibilityPreference, read_mode, write_mode

ROOT=Path(__file__).resolve().parent.parent
class CaptureVisibilityTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"capture_visibility.json"
    def test_default_and_invalid_state(self):
        for data in (None,"not json","[]",'{"mode": "bogus"}','{"mode": []}'):
            if data is not None: self.path.write_text(data,encoding="utf-8")
            pref=CaptureVisibilityPreference(self.path)
            self.assertEqual(pref.selected_mode,"pc")
            self.assertEqual(pref.session_mode,"pc")
            self.assertFalse(pref.allow_capture)
    def test_select_persists_but_never_changes_session(self):
        a=CaptureVisibilityPreference(self.path)
        a.select("moonlight")
        self.assertFalse(a.allow_capture)
        self.assertTrue(a.restart_required)
        b=CaptureVisibilityPreference(self.path)
        self.assertTrue(b.allow_capture)
        self.assertFalse(b.restart_required)
        b.select("pc")
        self.assertTrue(b.allow_capture)
        self.assertTrue(b.restart_required)
        self.assertFalse(CaptureVisibilityPreference(self.path).allow_capture)
    def test_record_demo_overrides_without_write(self):
        write_mode(self.path,"pc")
        a=CaptureVisibilityPreference(self.path,record_demo=True,override="pc")
        self.assertTrue(a.allow_capture)
        self.assertEqual(a.selected_mode,"pc")
        self.assertEqual(read_mode(self.path),"pc")
    def test_cli_pc_overrides_saved_moonlight(self):
        write_mode(self.path,"moonlight")
        a=CaptureVisibilityPreference(self.path,override="pc")
        self.assertFalse(a.allow_capture)
        self.assertTrue(a.restart_required)
        self.assertEqual(read_mode(self.path),"moonlight")
    def test_store_replaces_only_preference(self):
        profile=self.path.parent/"profile.json"
        profile.write_bytes(b"existing progress")
        write_mode(self.path,"moonlight")
        self.assertEqual(json.loads(self.path.read_text()),{"mode":"moonlight"})
        self.assertEqual(profile.read_bytes(),b"existing progress")
        self.assertEqual(len(list(self.path.parent.iterdir())),2)
    def test_save_failure_maintains_previous_mode_and_cleans_temp(self):
        write_mode(self.path,"pc")
        a=CaptureVisibilityPreference(self.path)
        with patch("ap_map_overlay.capture_visibility.os.replace",side_effect=OSError("test")):
            with self.assertRaises(OSError): a.select("moonlight")
        self.assertEqual(a.selected_mode,"pc")
        self.assertEqual(read_mode(self.path),"pc")
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])
    def test_invalid_selection_rejected(self):
        a=CaptureVisibilityPreference(self.path)
        with self.assertRaises(ValueError): a.select("invalid")
        self.assertFalse(self.path.exists())
    def test_actual_wiring_startup_only(self):
        tree=ast.parse((ROOT/"run_overlay.py").read_text(encoding="utf-8"))
        constructors=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and
                       isinstance(n.func,ast.Name) and n.func.id=="D3D11FrameLockedOverlay"]
        self.assertEqual(len(constructors),1)
        k=next(k for k in constructors[0].keywords if k.arg=="allow_capture")
        self.assertEqual(ast.unparse(k.value),"capture_preference.allow_capture")
        ui=ast.parse((ROOT/"ap_map_overlay/control_hub_window.py").read_text(encoding="utf-8"))
        fn=next(n for n in ast.walk(ui) if isinstance(n,ast.FunctionDef) and n.name=="_select_capture_visibility")
        self.assertIn("pref.select(mode)",ast.unparse(fn))
        self.assertNotIn("SetWindowDisplayAffinity",ast.unparse(fn))
        self.assertNotIn("overlay.start",ast.unparse(fn))
        self.assertNotIn("overlay.stop",ast.unparse(fn))
