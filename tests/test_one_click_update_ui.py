"""Exact scratch UI candidate, real Qt and mocked updater; no network or launch."""
import os,sys,unittest,json,hashlib,subprocess,importlib.abc,importlib.util,time
from pathlib import Path
from types import SimpleNamespace as S
from threading import Event
from unittest.mock import Mock,patch
import tempfile
repo=Path(__file__).resolve().parents[1]
root=Path(tempfile.gettempdir())/'staratlas-update-ui-test'
sys.path[:0]=[str(repo),str(repo/'tests')]
import ap_map_overlay
from ap_map_overlay import app_meta
scratch=root/"tmp"/"state";scratch.mkdir(parents=True,exist_ok=True)
with patch.object(app_meta,"state_dir",lambda:scratch):
 from ap_map_overlay import update_strip as u,update_checker,ui_text_scale
 from ap_map_overlay.font_ko import install_application_font
 import test_compact_home as home
 from PyQt6.QtWidgets import QApplication,QMessageBox
 from PyQt6.QtCore import Qt,QRect,QPoint
 from PyQt6.QtTest import QTest
class UpdateUI(unittest.TestCase):
 @classmethod
 def setUpClass(cls):home.CompactHomeTests.setUpClass.__func__(cls)
 def setUp(self):
    home.CompactHomeTests.setUp(self)
    self.assertTrue(install_application_font(self.app))
    self.s=self.h.update_strip
    self.s._support_callback=Mock()
    self.db.update_filters(auto_check_update=True)
    self.h.refresh();self.app.processEvents()
    self.gps.add_waypoint_world(100000,20,10);self.gps.add_waypoint_world(100000,40,10);self.gps.add_waypoint_world(100000,60,10)
    self.gps.skip_current_waypoint()
    pid=next(p.id for p in self.db.poi_by_id.values() if p.category=="chest")
    self.db.mark_done(pid,source="manual_hotkey")
    self.h.refresh();self.app.processEvents()
    ui_text_scale.set_text_scale(int(os.environ.get("FRIEND_SCALE","100")));self.app.processEvents()
    self.before=self.gps.get_snapshot();self.done=dict(self.db.done_map);self.filters=self.db.get_filter_state()
    self.files=[self.db.state_file,self.db.state_file.parent/"gps.json"]
    self.bytes=[p.read_bytes() for p in self.files]
    self.offer=S(tag="v9.0.0",archive_url="fixture://never",archive_size=100,archive_sha256="a"*64,exe_sha256="b"*64,source_commit="c"*40,notes=("게임 중 화살표 흔들림 개선","작은 지도 필터를 보기 쉽게 수정","기존 진행도와 설정 유지"))
    self.pending=object()
    self.backend=S(installed_root=Mock(return_value=scratch),check_available=Mock(return_value=self.offer),prepare_update=Mock(return_value=self.pending),arm_restart=Mock(),cancel_restart=Mock())
    self.enterContext(patch.object(ap_map_overlay,"portable_update_controller",self.backend,create=True))
    self.enterContext(patch.object(QMessageBox,"warning",side_effect=AssertionError("unexpected modal")))
 def wait(self,phase):
    end=time.monotonic()+2
    while self.adapter.snapshot().phase!=phase and time.monotonic()<end:
        QTest.qWait(5)
    self.app.processEvents()
    self.assertEqual(self.adapter.snapshot().phase,phase)
 def bind(self,enabled=True):
    self.adapter=self.h.enable_portable_update(channel_enabled=enabled)
    return self.adapter
 def click(self,w):
    self.assertTrue(w.isVisible() and w.isEnabled(),w.text())
    QTest.mouseClick(w,Qt.MouseButton.LeftButton);self.app.processEvents()
 def unchanged(self):
    self.assertEqual(self.gps.get_snapshot(),self.before)
    self.assertEqual(self.db.done_map,self.done)
    self.assertEqual(self.db.get_filter_state(),self.filters)
    self.assertEqual([p.read_bytes() for p in self.files],self.bytes)
 def shot(self,name):
    out=root/"screens"/("dpi"+os.environ.get("QT_SCALE_FACTOR","1"));out.mkdir(parents=True,exist_ok=True)
    self.app.processEvents()
    self.assertTrue(self.h.grab().save(str(out/(name+".png"))))
 def geometry(self):
    self.assertTrue(self.h.rect().contains(QRect(self.s.mapTo(self.h,QPoint()),self.s.size())))
    for w in (self.s.title,self.s.action,self.s.details):
        if not w.isVisible():continue
        self.assertGreaterEqual(w.height(),w.fontMetrics().height(),w.text())
        self.assertTrue(self.s.rect().contains(QRect(w.mapTo(self.s,QPoint()),w.size())))
        if hasattr(w,"wordWrap") and w.wordWrap():self.assertGreaterEqual(w.height(),w.heightForWidth(w.width()),w.text())
        else:self.assertGreaterEqual(w.width(),w.fontMetrics().horizontalAdvance(w.text()),w.text())
    if self.h._compact_active:
        self.assertLess(self.h._compact_home.geometry().bottom(),self.s.geometry().top())
        self.assertTrue(self.h._compact_home.stop.isVisible())
        self.assertTrue(self.h._compact_home.stop.isEnabled())
 def test_auto_preferences_independent_and_persist(self):
    from ap_map_overlay.update_hud import load_preferences,UpdatePreferences
    self.assertEqual(self.h.update_preferences,UpdatePreferences(False,True))
    self.assertTrue(self.h._compact_home.game_update_notice.isChecked())
    self.h._compact_home.auto_install.setChecked(True)
    self.h._compact_home.game_update_notice.setChecked(False)
    self.assertEqual(load_preferences(self.h.update_preferences_path),UpdatePreferences(True,False))
    self.assertEqual(self.h.update_preferences,UpdatePreferences(True,False))
    self.h.update_shortcut.setCurrentText("F12")
    self.assertEqual(load_preferences(self.h.update_preferences_path),UpdatePreferences(True,False,"F12"))
    self.h.update_preferences_path.write_text('{"automatic":true,"notify":false}',encoding="utf-8")
    self.assertEqual(load_preferences(self.h.update_preferences_path),UpdatePreferences(True,False,"F10"))
    self.unchanged()
 def test_auto_waits_for_safe_state_and_no_retry_loop(self):
    self.bind();self.wait("available")
    with patch.object(self.h,"can_auto_install_update",return_value=False):
        self.adapter.request_auto_update();self.backend.prepare_update.assert_not_called()
    reached=Event();gate=Event()
    def prepare(offer,*,progress):
        reached.set();gate.wait(2);return self.pending
    self.backend.prepare_update.side_effect=prepare;self.addCleanup(gate.set)
    with patch.object(self.h,"can_auto_install_update",return_value=True),patch.object(self.h,"quit_application",return_value=True) as quit:
        self.adapter.request_auto_update();self.assertTrue(reached.wait(1))
        with patch.object(self.h,"can_auto_install_update",return_value=False):
            gate.set();self.wait("retryable");self.backend.arm_restart.assert_not_called()
        self.adapter.request_auto_update();self.wait("restarting")
        self.backend.prepare_update.assert_called_once();self.backend.arm_restart.assert_called_once();quit.assert_called_once()
 def test_auto_failure_not_retried(self):
    self.bind();self.wait("available")
    self.backend.prepare_update.side_effect=RuntimeError("fixture")
    with patch.object(self.h,"can_auto_install_update",return_value=True):
        self.adapter.request_auto_update();self.wait("failed")
        for _ in range(3):self.adapter.request_auto_update()
        self.backend.prepare_update.assert_called_once();self.backend.arm_restart.assert_not_called()
        from ap_map_overlay.update_hud import load_preferences
        self.h.update_preferences=load_preferences(self.h.update_preferences_path)
        self.assertTrue(self.h.update_preferences.last_automatic_offer)
        other=u.PortableUpdateAdapter(self.h,self.backend,channel_enabled=True)
        other.request_check();deadline=time.monotonic()+2
        while other.snapshot().phase=="checking" and time.monotonic()<deadline:QTest.qWait(5)
        self.assertEqual(other.snapshot().phase,"available")
        with patch.object(self.h,"can_auto_install_update",return_value=True):other.request_auto_update()
        self.backend.prepare_update.assert_called_once()
 def test_auto_install_guard_active_route(self):
    from ap_map_overlay.update_hud import UpdatePreferences
    self.h.update_preferences=UpdatePreferences(True,True)
    self.assertTrue(self.gps.get_snapshot().active)
    self.assertTrue(self.h.can_auto_install_update())
    with patch.object(self.gps,"restart_ready",return_value=False):self.assertFalse(self.h.can_auto_install_update())
    with patch.object(self.h,"quit_application",return_value=True) as quit:
        self.bind();self.wait("restarting");quit.assert_called_once()
    self.backend.arm_restart.assert_called_once()
    self.unchanged()
 def test_periodic_check_skips_offer_and_download(self):
    adapter=self.bind();self.wait("available")
    self.assertTrue(self.h.portable_update_check.isActive())
    with patch.object(adapter,"request_check") as ask:
        for phase in ("available","downloading","verifying","installing","restarting","unknown"):
            with patch.object(adapter,"snapshot",return_value=S(phase=phase)):
                self.h._periodic_portable_update()
        ask.assert_not_called()
        with patch.object(adapter,"snapshot",return_value=S(phase="current")):
            self.h._periodic_portable_update()
        ask.assert_called_once()
        self.db.update_filters(auto_check_update=False)
        with patch.object(adapter,"snapshot",return_value=S(phase="current")):
            self.h._periodic_portable_update()
        self.assertEqual(ask.call_count,1)

 def test_disabled_and_history(self):
    self.assertTrue(self.s.isHidden())
    self.h.check_update()
    self.assertIn("채널 없음",self.h.update_feedback.text())
    self.assertTrue(self.s.isHidden())
    self.h._show_startup_release_notes()
    self.assertTrue(self.s.isVisible());self.assertTrue(self.s.action.isHidden())
    self.assertIsNone(self.h.release_dialog)
    self.assertEqual(self.db.last_seen_version,"")
    self.click(self.s.details)
    self.assertIn(app_meta.APP_VERSION,self.s.notes.text())
    self.assertEqual(self.db.last_seen_version,app_meta.APP_VERSION)
    self.click(self.s.details);self.assertTrue(self.s.isHidden())
    self.bind(False);self.h.check_update();self.wait("blocked")
    self.backend.installed_root.assert_not_called();self.backend.check_available.assert_not_called()
    self.assertTrue(self.s.action.isHidden())
 def test_one_click_progress_cancel_retry(self):
    self.bind();self.wait("available")
    self.assertIsNone(self.h.release_dialog)
    self.h.resize(360,300);self.app.processEvents()
    self.geometry();self.shot("compact-badge")
    self.click(self.s.details);self.geometry();self.shot("compact-notes")
    bg=self.s.notes.grab().toImage().pixelColor(1,1)
    self.assertLess(max(bg.red(),bg.green(),bg.blue()),100)
    self.assertIn(self.offer.notes[0],self.s.notes.text())
    self.click(self.s.details)
    self.click(self.h._compact_home.manage);self.geometry();self.shot("expanded-badge")
    self.click(self.h.compact_home_btn);self.h.resize(360,300);self.app.processEvents()
    gate=Event();reached=Event()
    def prepare(offer,*,progress):
        self.assertIs(offer,self.offer);progress(40,100);reached.set()
        if not gate.wait(2):raise AssertionError("test did not release worker")
        progress(100,100);return self.pending
    self.backend.prepare_update.side_effect=prepare
    self.addCleanup(gate.set)
    with patch.object(self.h,"quit_application",side_effect=[False,True]) as quit:
        self.click(self.s.action)
        self.assertTrue(reached.wait(1))
        self.wait("downloading");self.assertIn("40%",self.s.title.text())
        self.assertTrue(self.s.action.isHidden())
        self.s._request();self.assertEqual(self.backend.prepare_update.call_count,1)
        self.adapter.request_update(self.adapter.snapshot().offer_id)
        self.adapter.request_update("stale offer")
        self.assertEqual(self.adapter.snapshot().phase,"downloading")
        self.adapter.request_check();self.assertEqual(self.backend.check_available.call_count,1)
        self.shot("progress")
        gate.set();self.wait("retryable")
        self.backend.arm_restart.assert_called_once_with(self.pending)
        self.backend.cancel_restart.assert_called_once()
        self.assertEqual(quit.call_count,1)
        self.click(self.s.details);self.geometry();self.shot("retry")
        self.click(self.s.action);self.wait("restarting")
        self.assertEqual(self.backend.prepare_update.call_count,1)
        self.assertEqual(self.backend.arm_restart.call_count,2)
        self.assertEqual(self.backend.cancel_restart.call_count,1)
        self.assertEqual(quit.call_count,2)
        self.assertTrue(self.s.action.isHidden())
        self.assertNotIn("완료",self.s.title.text())
    self.unchanged()
 def test_failed_check_and_prepare_and_unsupported(self):
    self.backend.check_available.side_effect=OSError("fixture")
    self.bind();self.wait("check_failed")
    self.assertEqual(self.s.action.text(),"다시 확인")
    self.backend.check_available.side_effect=None
    self.click(self.s.action);self.wait("available")
    self.backend.prepare_update.side_effect=ValueError("fixture verification")
    self.click(self.s.action);self.wait("failed")
    self.assertTrue(self.s.action.isVisible());self.assertEqual(self.s.action.text(),"다시 확인")
    self.backend.arm_restart.assert_not_called();self.backend.cancel_restart.assert_not_called()
    self.assertEqual(self.s.details.text(),"지원 로그")
    self.click(self.s.details);self.s._support_callback.assert_called_once_with();self.shot("error")
    self.backend.installed_root.return_value=None
    self.h.check_update();self.wait("blocked")
    self.assertEqual(self.backend.check_available.call_count,2)
    self.assertTrue(self.s.action.isHidden())
    self.unchanged()
 def test_disk_space_failure_has_direct_recheck(self):
    self.bind();self.wait("available")
    self.backend.prepare_update.side_effect=ValueError("not enough free space")
    self.click(self.s.action);self.wait("failed")
    self.assertEqual(self.adapter.snapshot().reason,"disk_space")
    self.assertIn("저장 공간 부족",self.s.title.text())
    self.assertTrue(self.s.action.isVisible())
    self.backend.prepare_update.side_effect=None
    self.click(self.s.action);self.wait("available")
    self.backend.arm_restart.assert_not_called()
    self.unchanged()
 def test_optout_and_unknown(self):
    self.bind();self.wait("available")
    self.db.update_filters(auto_check_update=False);self.h.refresh();self.app.processEvents()
    self.assertTrue(self.s.isHidden())
    self.s._request();self.backend.prepare_update.assert_not_called()
    self.db.update_filters(auto_check_update=True);self.h.refresh();self.app.processEvents()
    self.backend.arm_restart.side_effect=ValueError("ambiguous")
    self.click(self.s.action);self.wait("unknown")
    self.assertTrue(self.s.action.isHidden())
    self.h.check_update();self.backend.check_available.assert_called_once()
    self.backend.cancel_restart.assert_not_called()
 def test_legacy_offer_is_informational_only(self):
    link="https://verified.invalid/releases"
    with patch.object(update_checker,"configured_endpoint",return_value=object()),patch.object(update_checker,"trusted_release_link",return_value=True):
        self.h.update_results.put(update_checker.UpdateResult("available","v9.0.0",link,"• <b>문자 그대로</b>"))
        self.h.show_update_result()
        self.assertTrue(self.s.isVisible())
        self.assertTrue(self.s.action.isHidden())
        self.h.open_update();self.app.processEvents()
        self.assertIn("<b>문자 그대로</b>",self.s.notes.text())
        self.assertEqual(self.s.notes.textFormat(),Qt.TextFormat.PlainText)
        self.assertIsNone(self.h.release_dialog)
        self.db.update_filters(auto_check_update=False);self.h.refresh();self.app.processEvents()
        self.assertTrue(self.s.isHidden())
    self.backend.check_available.assert_not_called()
 def test_optout_during_prepare_does_not_restart(self):
    self.bind();self.wait("available")
    reached=Event();gate=Event()
    def prepare(offer,*,progress):
        progress(10,100);reached.set()
        if not gate.wait(2):raise AssertionError("test gate")
        return self.pending
    self.backend.prepare_update.side_effect=prepare;self.addCleanup(gate.set)
    with patch.object(self.h,"quit_application") as quit:
        self.click(self.s.action);self.assertTrue(reached.wait(1));self.wait("downloading")
        self.db.update_filters(auto_check_update=False);self.h.refresh();self.app.processEvents()
        self.assertTrue(self.s.isVisible())
        gate.set();self.wait("blocked")
        self.backend.arm_restart.assert_not_called();quit.assert_not_called()
        self.db.update_filters(auto_check_update=True);self.h.refresh();self.app.processEvents()
        self.h.check_update();self.wait("retryable")
        self.assertEqual(self.backend.prepare_update.call_count,1)
 def test_quit_exception_cancels_armed_restart(self):
    self.bind();self.wait("available")
    with patch.object(self.h,"quit_application",side_effect=RuntimeError("fixture")) as quit:
        self.click(self.s.action);self.wait("retryable")
        self.backend.arm_restart.assert_called_once_with(self.pending)
        self.backend.cancel_restart.assert_called_once()
        quit.assert_called_once()
        self.assertEqual(self.backend.prepare_update.call_count,1)
    self.unchanged()
 def test_actual_quit_gate_returns_bool(self):
    with patch.object(self.h,"_close_route_workspaces",return_value=False),patch.object(QApplication,"quit") as quit:
        self.assertIs(self.h.quit_application(),False);quit.assert_not_called()
    with patch.object(self.h,"_close_route_workspaces",return_value=True),patch.object(QApplication,"quit") as quit:
        with patch.object(self.h,"_native_map_dialog",S(isVisible=lambda:True,close=lambda:False)):
            self.assertIs(self.h.quit_application(),False);quit.assert_not_called()
        with patch.object(self.h,"_native_route_editor",S(isVisible=lambda:True,close=lambda:False)):
            self.assertIs(self.h.quit_application(),False);quit.assert_not_called()
        self.assertIs(self.h.quit_application(),True);quit.assert_called_once()
    self.unchanged()
if __name__=="__main__":
 with patch.object(app_meta,"state_dir",lambda:scratch),patch("socket.socket",side_effect=AssertionError("network forbidden")):
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(UpdateUI)
    if "--regression" in sys.argv:suite=unittest.defaultTestLoader.loadTestsFromNames(["test_compact_home","test_public_update_safety"])
    if "--quit-exception" in sys.argv:suite=unittest.TestSuite([UpdateUI("test_quit_exception_cancels_armed_restart")])
    result=unittest.TextTestRunner(verbosity=2).run(suite)
 sys.exit(not result.wasSuccessful())
