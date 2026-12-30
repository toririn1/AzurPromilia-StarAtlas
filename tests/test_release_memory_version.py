import os,runpy,unittest
from pathlib import Path
from unittest.mock import patch
from ap_map_overlay import app_meta

class ReleaseVersionMemory(unittest.TestCase):
    def test_korean_visible_version(self):
        self.assertEqual(app_meta.release_display_version("v1.2.0"),"1.20k")
        self.assertEqual(app_meta.release_display_version("v1.2.0-beta.4"),"1.20k beta.4")
        self.assertEqual(app_meta.APP_VERSION,"v1.2.0")
    def test_process_default_and_explicit_override(self):
        hook=Path(__file__).resolve().parents[1]/"scripts/runtime_memory_defaults.py"
        with patch.dict(os.environ,{},clear=True):
            runpy.run_path(str(hook));self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"],"1")
        with patch.dict(os.environ,{"OPENBLAS_NUM_THREADS":"4"},clear=True):
            runpy.run_path(str(hook));self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"],"4")
