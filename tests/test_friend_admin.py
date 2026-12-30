"""Explicit privilege and hotkey diagnosis with mocked OS access."""
from pathlib import Path
import os,unittest,ctypes
from ctypes import wintypes
from types import SimpleNamespace as S
from unittest.mock import Mock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from ap_map_overlay import hotkey_diagnostics as d,hotkeys,ui_text_scale
from ap_map_overlay.font_ko import install_application_font
from PyQt6.QtWidgets import QApplication,QMessageBox
from PyQt6.QtCore import Qt,QRect,QPoint
from PyQt6.QtTest import QTest
import test_compact_home as home

class Metadata(unittest.TestCase):
 def api(self,own=False,target=True):
    return S(self_elevation=Mock(return_value=own),target_elevation=Mock(return_value=target))
 def test_privileges_and_bound_gate(self):
    c=S(last_hwnd=77,binding_current=lambda:True)
    for own,target in ((False,False),(True,True),(False,True),(True,False),(None,True),(False,None)):
        api=self.api(own,target)
        self.assertEqual(d.inspect_privileges(c,metadata_factory=lambda:api),(own,None,"unchecked"))
        api.target_elevation.assert_not_called()
        result=d.inspect_privileges(c,check_target=True,metadata_factory=lambda:api)
        self.assertEqual(result,(own,target,"checked" if target is not None else "unknown"))
        api.target_elevation.assert_called_once_with(77)
        text,note=d.describe_privileges(*result)
        self.assertEqual("우클릭" in note,own is False and target is True)
        self.assertIn("확인 불가" if own is None else "관리자 실행" if own else "일반 실행",text)
    api=self.api()
    self.assertEqual(d.inspect_privileges(S(last_hwnd=77,binding_current=lambda:False),check_target=True,metadata_factory=lambda:api),(False,None,"unbound"))
    api.target_elevation.assert_not_called()
    api.target_elevation.side_effect=PermissionError("denied")
    self.assertEqual(d.inspect_privileges(c,check_target=True,metadata_factory=lambda:api),(False,None,"unknown"))
    api.target_elevation.side_effect=lambda _:setattr(c,"last_hwnd",88) or True
    self.assertEqual(d.inspect_privileges(c,check_target=True,metadata_factory=lambda:api),(False,None,"unknown"))
 def test_mock_winapi_exact_access_and_closure(self):
    kernel=S(GetCurrentProcess=Mock(return_value=-1),OpenProcess=Mock(return_value=91),CloseHandle=Mock(return_value=1))
    def token(process,access,out):
        ctypes.cast(out,ctypes.POINTER(wintypes.HANDLE))[0]=92
        return 1
    def info(tok,kind,out,size,returned):
        ctypes.cast(out,ctypes.POINTER(d._TokenElevation)).contents.TokenIsElevated=1
        ctypes.cast(returned,ctypes.POINTER(wintypes.DWORD))[0]=size
        return 1
    def pid(hwnd,out):
        ctypes.cast(out,ctypes.POINTER(wintypes.DWORD))[0]=123
        return 1
    adv=S(OpenProcessToken=Mock(side_effect=token),GetTokenInformation=Mock(side_effect=info))
    user=S(GetWindowThreadProcessId=Mock(side_effect=pid))
    with patch.object(ctypes,"WinDLL",side_effect=lambda name,**kw:{"kernel32":kernel,"advapi32":adv,"user32":user}[name]):
        api=d._WinTokenMetadata()
        self.assertTrue(api.self_elevation())
        kernel.OpenProcess.assert_not_called()
        self.assertTrue(api.target_elevation(77))
        kernel.OpenProcess.assert_called_once_with(0x1000,False,123)
        self.assertEqual([c.args[1] for c in adv.OpenProcessToken.call_args_list],[8,8])
        self.assertEqual([c.args[1] for c in adv.GetTokenInformation.call_args_list],[20,20])
        self.assertEqual([getattr(c.args[0],"value",c.args[0]) for c in kernel.CloseHandle.call_args_list],[92,92,91])
        kernel.CloseHandle.reset_mock();kernel.OpenProcess.return_value=0
        self.assertIsNone(api.target_elevation(77));kernel.CloseHandle.assert_not_called()
        kernel.OpenProcess.return_value=91;adv.OpenProcessToken.side_effect=None;adv.OpenProcessToken.return_value=0
        self.assertIsNone(api.target_elevation(77));kernel.CloseHandle.assert_called_once_with(91)
        kernel.CloseHandle.reset_mock();adv.OpenProcessToken.side_effect=token;adv.GetTokenInformation.side_effect=None;adv.GetTokenInformation.return_value=0
        self.assertIsNone(api.target_elevation(77))
        self.assertEqual([getattr(c.args[0],"value",c.args[0]) for c in kernel.CloseHandle.call_args_list],[92,91])
 def test_actual_registration_failure_preserves_fallback(self):
    names=tuple(hotkeys.DEFAULT_HOTKEYS.values());db=S(hotkey_bindings=lambda:names)
    keys=hotkeys.ForegroundHotkeys()
    u=S(RegisterHotKey=Mock(side_effect=[True,False,True]),UnregisterHotKey=Mock())
    keys.sync(db,u,99)
    self.assertEqual(keys.registration_report,(names,(names[1],)))
    self.assertEqual(len(keys.native),2);self.assertEqual(len(keys.bindings),1)
    events=S(fixed_registration_failures=("F9",),custom_registration_report=lambda:keys.registration_report)
    self.assertIn("F9",d.describe_registration(events,names))
    self.assertIn(names[1],d.describe_registration(events,names))
    keys.release(u);self.assertEqual(keys.registration_report,(names,(names[1],)))
    self.assertIn("확인 전",d.describe_registration(events,("F1",)))
    keys.sync(db,None,0);self.assertEqual(len(keys.bindings),3)
    self.assertEqual(u.RegisterHotKey.call_count,3)
 def test_fixed_registration_results(self):
    import run_overlay
    u=S(RegisterHotKey=Mock(side_effect=[True,False,True,False,True]),UnregisterHotKey=Mock())
    app=S(installNativeEventFilter=Mock(),aboutToQuit=S(connect=Mock()))
    overlay=S(request_set_gps_draw=Mock(),request_set_interactive=Mock(),undo_last_auto=Mock(),request_floating_map=Mock(),_custom_keys=S(registration_report=None))
    with patch.object(ctypes,"WinDLL",return_value=u):
        events=run_overlay.register_hotkeys(app,overlay)
    self.assertEqual(events.fixed_registration_failures,("F8",))
    self.assertEqual(u.RegisterHotKey.call_count,5)
    self.assertIsNone(events.custom_registration_report())
    app.installNativeEventFilter.assert_called_once_with(events)
    for fn in (overlay.request_set_gps_draw,overlay.request_set_interactive,overlay.undo_last_auto,overlay.request_floating_map):fn.assert_not_called()
    self.assertIn("F8",d.describe_registration(events,()))
class UI(unittest.TestCase):
 @classmethod
 def setUpClass(cls):home.CompactHomeTests.setUpClass.__func__(cls)
 def setUp(self):
    self.api=S(self_elevation=Mock(return_value=False),target_elevation=Mock(return_value=True))
    self.enterContext(patch.object(d,"_WinTokenMetadata",return_value=self.api))
    home.CompactHomeTests.setUp(self)
    self.assertTrue(install_application_font(self.app))
 def click(self,w):
    page=self.h.pages.currentWidget()
    if hasattr(page,"ensureWidgetVisible"):page.ensureWidgetVisible(w)
    self.app.processEvents();self.assertTrue(w.isVisible() and w.isEnabled())
    QTest.mouseClick(w,Qt.MouseButton.LeftButton);self.app.processEvents()
 def test_recovery_navigation_explicit_only(self):
    h,c=self.h,self.c
    scale=int(os.environ.get("FRIEND_SCALE","100"));ui_text_scale.set_text_scale(scale);self.app.processEvents()
    before=self.gps.get_snapshot()
    self.api.self_elevation.assert_not_called();self.api.target_elevation.assert_not_called()
    self.click(c.recover);self.click(h.hotkey_help_btn)
    self.assertIs(h.pages.currentWidget(),h.page_by_id["hotkeys"])
    self.assertIn("일반 실행",h.hotkey_privilege_status.text());self.api.target_elevation.assert_not_called()
    # No actual engine or window; mock just the diagnosis metadata input.
    fake_capture=S(last_hwnd=123,binding_current=lambda:True)
    h.engine=S(capture=fake_capture)
    self.addCleanup(setattr,h,"engine",None)
    h._launcher_filter=S(fixed_registration_failures=("F9",),custom_registration_report=lambda:(tuple(h.db.hotkey_bindings()),("Alt+E",)))
    with patch.object(QMessageBox,"warning",side_effect=AssertionError("no modal")),patch.object(QMessageBox,"question",side_effect=AssertionError("no modal")):
        self.click(h.hotkey_check_btn)
        self.api.target_elevation.assert_called_once_with(123)
        self.assertIn("관리자 실행",h.hotkey_privilege_status.text())
        self.assertIn("우클릭",h.hotkey_diagnosis_note.text())
        self.assertIn("F9",h.hotkey_registration_status.text())
        self.assertIn("Alt+E",h.hotkey_registration_status.text())
        h.resize(920,560);self.app.processEvents()
        page=h.page_by_id["hotkeys"];page.verticalScrollBar().setValue(0);self.app.processEvents()
        for w in (h.hotkey_privilege_status,h.hotkey_diagnosis_note,h.hotkey_registration_status,h.hotkey_check_btn):
            self.assertGreaterEqual(w.height(),w.fontMetrics().height())
            if hasattr(w,"wordWrap") and w.wordWrap():
                self.assertGreaterEqual(w.height(),w.heightForWidth(w.width()),w.text())
        output=os.environ.get("FRIEND_QA_OUTPUT")
        if output:
            out=Path(output);out.mkdir(parents=True,exist_ok=True)
            self.assertTrue(h.grab().save(str(out/"mismatch.png")))
        self.api.target_elevation.return_value=None
        self.click(h.hotkey_check_btn)
        self.assertNotIn("우클릭",h.hotkey_diagnosis_note.text())
        self.assertIn("확인 불가",h.hotkey_privilege_status.text())
        if output:self.assertTrue(h.grab().save(str(out/"unknown.png")))
        self.assertEqual(self.api.target_elevation.call_count,2)
    self.assertEqual(self.gps.get_snapshot(),before)
    h.engine=None
    h.select_page("diagnostics");self.app.processEvents()
    self.assertEqual(self.api.target_elevation.call_count,2)
    self.assertTrue(any(b.text()=="단축키가 안 될 때" for b in h.page_by_id["diagnostics"].findChildren(home.control.QPushButton)))
