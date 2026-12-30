"""Offscreen editor-only lifecycle, no real desktop windows/game/capture."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PyQt6.QtWidgets import QApplication,QWidget
from ap_map_overlay.alert_drag_editor import convert_viewport, PlacementSession, AlertDragEditor
from ap_map_overlay.alert_layout import DEFAULT

class AlertDragTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["alert-editor-mock"])
    def setUp(self):
        self.view=convert_viewport(7,(-1920,0,1920,1080),(-1920,0,0,1080),(-1920,0,1280,720),1.5)
        self.assertIsNotNone(self.view)
    def test_mixed_monitor_and_bounds(self):
        self.assertEqual(self.view.logical,(-1920,0,1280,720))
        self.assertEqual(self.view.from_logical(-1820,100),(150.,150.))
        self.assertEqual(self.view.to_logical(150,150,300,60).getRect(),(-1820,100,200,40))
        self.assertIsNone(convert_viewport(7,(-1920,0,2000,1080),(-1920,0,0,1080),(-1920,0,1280,720),1.5))
        self.assertIsNone(convert_viewport(7,(-1920,0,1920,1080),(-1920,0,0,1080),(-1920,0,1280,720),1.25))
    def test_linked_and_separate_drag_normalized(self):
        q=PlacementSession(self.view,DEFAULT)
        q.move("candidate",300,400)
        self.assertNotEqual(q.layout,DEFAULT)
        c,t=q.samples();self.assertGreater(t[1],c[1])
        q.link(False)
        saved=q.layout
        q.move("toast",1700,40)
        self.assertEqual((q.layout.x,q.layout.y),(saved.x,saved.y))
        self.assertGreater(q.layout.toast_x,80)
        q.move("candidate",-1000,2000)
        self.assertEqual((q.layout.x,q.layout.y),(0,100))
        for x,y,w,h in q.samples():
            self.assertTrue(0<=x<=1920-w and 0<=y<=1080-h)
    def test_cancel_commit_focus_and_binding(self):
        owner=QWidget();self.addCleanup(owner.deleteLater)
        saved=[];closed=[]
        def make(read):
            q=AlertDragEditor(owner,self.view,DEFAULT,saved.append,lambda:closed.append(1),read_view=read)
            q.refresh_positions()
            # Force native handles only on offscreen platform so focus comparison executes.
            for w in q.windows:w.winId()
            self.addCleanup(q.cancel)
            return q
        q=make(lambda hwnd:self.view)
        for tool in q.windows:
            with patch.object(QApplication,"focusWindow",return_value=tool.windowHandle()):
                q._check_focus()
            self.assertFalse(q.closed)
        with patch.object(QApplication,"focusWindow",return_value=None):q._check_focus()
        self.assertTrue(q.closed);self.assertEqual(saved,[])
        q=make(lambda hwnd:self.view)
        q.move("candidate",-1700,100);q.commit()
        self.assertTrue(q.closed);self.assertEqual(len(saved),1);self.assertNotEqual(saved[0],DEFAULT)
        q=make(lambda hwnd:None);q.commit()
        self.assertTrue(q.closed);self.assertEqual(len(saved),1)
        q=make(lambda hwnd:self.view);self.assertFalse(q.validate_binding(SimpleNamespace(window_found=True,window_hwnd=9)))
        self.assertTrue(q.closed)
        self.assertEqual(len(closed),4)
if __name__=="__main__":unittest.main()
