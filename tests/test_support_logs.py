"""Local image-free diagnostic export and direct quick menu action."""
import os,unittest,json,zipfile
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace as S
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
import numpy as np
from ap_map_overlay import diagnostics as diag
from ap_map_overlay.control_hub_window import ControlHubWindow
from ap_map_overlay.map_quick_tools import MapQuickTools
import test_diagnostics as dfix
import test_map_quick_tools as qfix

class Export(unittest.TestCase):
    def setUp(self):dfix.DiagnosticsTests.setUp(self)
    def test_logs_only_even_when_crops_enabled(self):
        db=dfix.DiagnosticsTests.database(self);db.update_filters(debug_attach_crops=True)
        self.assertTrue(self.session.attach_crops)
        self.session.crops.append(('minimap',np.zeros((20,20,3),np.uint8)))
        testdata='uid=123456789 password=secret987 user@example.com C:\\Users\\FriendName\\overlay.log'
        diag.logger.warning(testdata);self.session.pending.join()
        with patch('cv2.imencode',side_effect=AssertionError('must not touch crops')):
            p=diag.export_diagnostics_zip(include_crops=False)
        with zipfile.ZipFile(p) as z:
            self.assertIsNone(z.testzip());self.assertFalse(any('crop' in n for n in z.namelist()));self.assertFalse(json.loads(z.read('env_summary.json'))['attach_crops'])
            log=z.read(diag.RUNTIME).decode();self.assertNotIn('123456789',log);self.assertNotIn('secret987',log);self.assertNotIn('user@example.com',log);self.assertNotIn('FriendName',log)
        self.assertTrue(self.session.attach_crops);self.assertEqual(len(self.session.crops),1)
        with zipfile.ZipFile(diag.export_diagnostics_zip()) as z:self.assertTrue(any(n.endswith('.jpg') for n in z.namelist()))
        fake=S(export_logs=Mock());ControlHubWindow.export_support_logs(fake);fake.export_logs.assert_called_once_with(include_crops=False)
    def test_log_export_and_reopen_preserve_progress(self):
        from ap_map_overlay.database import MapDatabase
        from ap_map_overlay.gps_router import GpsNavigator
        db=dfix.DiagnosticsTests.database(self)
        gps_path=self.root/"state"/"gps.json"
        gps=GpsNavigator(db,gps_path)
        for x in (20,40,60):gps.add_waypoint_world(100000,x,10)
        gps.skip_current_waypoint()
        pid=next(p.id for p in db.poi_by_id.values() if p.category=="chest")
        db.mark_done(pid,source="manual_hotkey")
        db.update_filters(hide_done=True,hotkey_skip_gps="Ctrl+9",debug_attach_crops=True)
        expected=gps.get_snapshot()
        self.assertEqual(expected.active_idx,1)
        self.assertTrue(expected.active)
        filters=db.get_filter_state()
        done=dict(db.done_map)
        files=(self.state,gps_path)
        original=[p.read_bytes() for p in files]
        with zipfile.ZipFile(diag.export_diagnostics_zip(include_crops=False)) as z:
            self.assertIsNone(z.testzip())
            self.assertFalse(any(n.endswith(".jpg") for n in z.namelist()))
        reopened=MapDatabase(state_file=self.state)
        restored=GpsNavigator(reopened,gps_path)
        self.assertEqual(restored.get_snapshot(),expected)
        self.assertEqual(reopened.done_map,done)
        self.assertEqual(reopened.get_filter_state(),filters)
        self.assertEqual([p.read_bytes() for p in files],original)
    def test_reported_identity_allowlist(self):
        commit='1'*40;build='v1.2.0-ko.g'+commit[:12]+'.'+'2'*12;p=self.root/'BUILD_PROVENANCE.json'
        data={'schema':'staratlas-release-provenance-v1','stage':'local_package_validated','package_validated':True,'source_commit_binding_verified':True,'source_commit':commit,'candidate_build_id':build,'secret':'DO_NOT_EXPORT'}
        p.write_text(json.dumps(data));self.assertEqual(diag._reported_build_identity(self.root),{'build_identity_source':'local_package_manifest','candidate_build_id':build,'source_commit':commit})
        data['candidate_build_id']='foo@example.com';p.write_text(json.dumps(data));self.assertEqual(diag._reported_build_identity(self.root),{'build_identity_source':'invalid'})
        p.write_text('[]');self.assertEqual(diag._reported_build_identity(self.root),{'build_identity_source':'unavailable'})
class Quick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qfix.MapQuickTests.setUpClass.__func__(cls)
        from ap_map_overlay.font_ko import install_application_font
        assert install_application_font(cls.app)
    def setUp(self):qfix.MapQuickTests.setUp(self)
    def test_direct_quick_action(self):
        self.quick.dispose();self.quick=MapQuickTools(self.hub,read_view=lambda hwnd:self.view,read_foreground=lambda:self.foreground,clock=lambda:self.now,global_menu=True);self.addCleanup(self.quick.dispose)
        self.snap.mode='overworld';self.snap.big_map_view=None;self.hub.export_support_logs=Mock();self.hub.db.profile_revision=1
        self.quick.refresh(self.snap);QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton);p=self.quick.panel
        self.assertIn('supportlog',p.actions);self.assertTrue(p.actions['supportlog'].isVisible());self.app.processEvents()
        self.assertEqual(p.actions['supportlog'].toolTip(),"이미지 없이 로그 ZIP을 저장합니다. 자동 전송되지 않아요.")
        p.scroll.ensureWidgetVisible(p.actions['supportlog']);self.app.processEvents()
        output=os.environ.get("FRIEND_QA_OUTPUT")
        if output:
            out=Path(output);out.mkdir(parents=True,exist_ok=True);self.assertTrue(p.grab().save(str(out/"quick-log-action.png")))
        QTest.mouseClick(p.actions['supportlog'],Qt.MouseButton.LeftButton);self.hub.export_support_logs.assert_called_once();self.assertFalse(p.isVisible());self.hub.restore.assert_not_called()
        self.foreground=8;self.quick.action('supportlog');self.hub.export_support_logs.assert_called_once()
