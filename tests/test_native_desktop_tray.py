import os,threading,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication,QWidget
from ap_map_overlay.native_desktop_tray import NativeMenu,NativeDesktopTray
from ap_map_overlay.win32_tray import Win32TrayIcon,_setup_win32_apis,MF_STRING

class FakeBackend:
    def __init__(self,**kw):self.kw=kw;self.icon_registered=False;self.notices=[]
    def start(self):self.icon_registered=True;return True
    def stop(self):self.icon_registered=False
    def notify(self,title,message):self.notices.append((title,message))

class NativeTrayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_native_snapshot_visibility_and_no_separator_clutter(self):
        m=NativeMenu()
        sep=m.addSeparator();a=m.addAction("제어판 표시",lambda:None);m.addSeparator();b=m.addAction("로그 폴더",lambda:None);m.addSeparator()
        b.setVisible(False);self.assertEqual(m.snapshot(),((a.cmd,"제어판 표시"),))
        b.setVisible(True);b.setText("지원 로그");self.assertEqual(m.snapshot(),((a.cmd,"제어판 표시"),(0,""),(b.cmd,"지원 로그")))
    def test_native_thread_actions_are_queued_to_gui_thread(self):
        owner=QWidget();calls=[];main=threading.get_ident()
        tray=NativeDesktopTray(owner,"StarAtlas",None,lambda:calls.append(("restore",threading.get_ident())),backend=FakeBackend)
        action=tray.menu.addAction("종료",lambda:calls.append(("quit",threading.get_ident())))
        tray.show();self.assertTrue(tray.isVisible())
        self.assertEqual(tray.native.kw["menu_provider"](),((action.cmd,"종료"),))
        t=threading.Thread(target=lambda:(tray.native.kw["on_open_web"](),tray.native.kw["on_custom_command"](action.cmd)))
        t.start();t.join();self.assertEqual(calls,[])
        self.app.processEvents();self.assertEqual(calls,[("restore",main),("quit",main)])
        tray.showMessage("StarAtlas","저장 완료");self.assertEqual(tray.native.notices,[("StarAtlas","저장 완료")])
        tray.stop();self.assertFalse(tray.isVisible());owner.deleteLater();self.app.processEvents()
    def test_win32_custom_command_dispatch(self):
        commands=[];noop=lambda:None
        tray=Win32TrayIcon(tooltip="test",icon_path=None,on_open_web=noop,on_open_workshop=noop,on_export_logs=noop,on_open_logs=noop,on_restore_desktop=noop,on_quit=noop,on_custom_command=commands.append)
        tray._dispatch_command(2003);self.assertEqual(commands,[2003])
    @unittest.skipUnless(os.name=="nt","Win32 system menu API")
    def test_real_native_menu_create_destroy_no_display(self):
        import ctypes
        from ctypes import wintypes
        u32,_,_=_setup_win32_apis();h=u32.CreatePopupMenu();self.assertTrue(h)
        try:
            self.assertTrue(u32.AppendMenuW(h,MF_STRING,2000,"지도 열기"))
            u32.GetMenuItemCount.argtypes=[wintypes.HMENU];u32.GetMenuItemCount.restype=ctypes.c_int
            self.assertEqual(u32.GetMenuItemCount(h),1)
        finally:self.assertTrue(u32.DestroyMenu(h))
