"""Display-only connection recovery classification and existing-action routing."""
import unittest
from ap_map_overlay.connection_recovery import recovery_plan
class ConnectionRecoveryTests(unittest.TestCase):
    def test_waiting_local_and_remote(self):
        local=recovery_plan("target_missing")
        manual=recovery_plan("target_missing",manual=True)
        self.assertTrue(local.emphasize)
        self.assertEqual((local.button,local.page),("게임 연결","connection"))
        self.assertIn("이 PC",local.note)
        self.assertIn("목록",manual.note)
    def test_loss_and_error_direct_diagnostics(self):
        for s in ("lost","coast","map_hold"):
            with self.subTest(s=s):
                r=recovery_plan(s)
                self.assertEqual((r.button,r.page,r.diagnostic_page),("인식 점검","diagnostics","connection"))
                self.assertTrue(r.emphasize)
        error=recovery_plan("fix",gpu_error=True)
        self.assertEqual(error.page,"diagnostics")
        self.assertIn("전체 지도",error.note)
        self.assertNotIn("웹 지도",error.note)
    def test_route_mismatch_not_capture_error(self):
        for s in ("route_mismatch","map_mismatch"):
            p=recovery_plan(s)
            self.assertEqual((p.page,p.diagnostic_page),("routes","routes"))
            self.assertIn("유지",p.note)
    def test_healthy_and_overlay_paused_retain_web_map_priority(self):
        for s in ("paused","fix","map"):
            p=recovery_plan(s,gpu_error=s=="paused")
            self.assertFalse(p.emphasize)
            self.assertEqual(p.page,"connection")
            if s=="paused":self.assertIn("스위치",p.note)
if __name__=="__main__":unittest.main()
