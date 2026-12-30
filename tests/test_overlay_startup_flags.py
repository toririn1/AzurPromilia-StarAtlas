"""Constructor smoke against actual application class without Windows calls/GPU."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from ap_map_overlay import gpu_overlay_controller as overlay

class OverlayStartupFlagsTests(unittest.TestCase):
    def test_constructor_env_flags_both_modes(self):
        for flag in ("0","1"):
            with self.subTest(flag=flag), patch.dict(os.environ,{"AP_DISPLAY_PERSISTENCE":flag,"AP_ROI_STAGING_REUSE":flag}), \
                 patch.object(overlay.ctypes,"WinDLL",return_value=Mock()), \
                 patch.object(overlay,"is_win11_or_newer",return_value=False), \
                 patch.object(overlay,"ForegroundHotkeys",return_value=Mock()), \
                 patch.object(overlay,"WNDPROC_TYPE",return_value=Mock()), \
                 patch.object(overlay,"D3D11GpuEngine") as device:
                obj=overlay.D3D11FrameLockedOverlay(SimpleNamespace(),SimpleNamespace(gps=None))
                self.assertEqual(obj._minimap_hold.persistence,flag=="1")
                self.assertFalse(obj._running)
                self.assertIsNone(obj._thread)
                device.assert_not_called()
if __name__=="__main__":unittest.main()
