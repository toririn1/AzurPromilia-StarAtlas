"""Native Windows tray with immutable menu snapshots; UI actions are queued to Qt main thread."""
from PyQt6.QtCore import QObject,Qt,pyqtSignal
from .win32_tray import Win32TrayIcon
import logging
log=logging.getLogger(__name__)

class MenuAction:
    def __init__(self,menu,cmd,text,callback=None):
        self.menu=menu;self.cmd=cmd;self._text=str(text);self.callback=callback;self.visible=True
    def setVisible(self,value):
        self.visible=bool(value);self.menu.publish()
    def text(self):return self._text
    def setText(self,text):
        self._text=str(text);self.menu.publish()

class NativeMenu:
    def __init__(self):
        self.actions=[];self.callbacks={};self._snapshot=()
    def addAction(self,text,callback):
        cmd=2000+len(self.actions)
        a=MenuAction(self,cmd,str(text),callback);self.actions.append(a);self.callbacks[cmd]=callback;self.publish();return a
    def addSeparator(self):
        a=MenuAction(self,0,"");self.actions.append(a);self.publish();return a
    def publish(self):
        # Only GUI thread writes actions. Native thread reads immutable plain data.
        rows=[]
        for a in self.actions:
            if not a.visible:continue
            if not a.cmd and (not rows or not rows[-1][0]):continue
            rows.append((a.cmd,a.text()))
        if rows and not rows[-1][0]:rows.pop()
        self._snapshot=tuple(rows)
    def snapshot(self):return self._snapshot

class NativeDesktopTray(QObject):
    selected=pyqtSignal(int)
    def __init__(self,parent,tooltip,icon_path,activate,*,backend=Win32TrayIcon):
        super().__init__(parent)
        self.menu=NativeMenu();self.activate=activate
        self.selected.connect(self._deliver,Qt.ConnectionType.QueuedConnection)
        noop=lambda:None
        self.native=backend(tooltip=tooltip,icon_path=icon_path,
            on_open_web=lambda:self.selected.emit(1),on_open_workshop=noop,on_export_logs=noop,
            on_open_logs=noop,on_restore_desktop=noop,on_quit=noop,
            menu_provider=self.menu.snapshot,on_custom_command=self.selected.emit)
    def _deliver(self,cmd):
        cb=self.activate if cmd==1 else self.menu.callbacks.get(cmd)
        if cb:
            action=next((a.text() for a in self.menu.actions if a.cmd==cmd),"restore")
            log.info("Desktop tray action: %s (%s)",cmd,action)
            try:cb()
            except Exception:log.exception("Desktop tray action failed")
    def show(self):return self.native.start()
    def isVisible(self):return self.native.icon_registered
    def showMessage(self,title,message):self.native.notify(title,message)
    def stop(self):self.native.stop()
