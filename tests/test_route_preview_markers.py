import os,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QPointF,QRectF
from PyQt6.QtGui import QImage,QPainter,QColor
from ap_map_overlay.public_route_catalog_dialog import _preview_marker_groups,_paint_route

class MarkerDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def test_all_candidates_and_no_fixed_cap(self):
        markers=[(40*x+10,40*y+10,None) for y in range(30) for x in range(30)]
        groups=_preview_marker_groups(markers,QRectF(0,0,1200,1200),lambda p:QPointF(*p),32)
        self.assertEqual(len(groups),900)
        self.assertEqual(sorted(i for g in groups for i,_,_ in g),list(range(900)))
    def test_overlap_and_zoom_split(self):
        markers=[(10,10,None),(10,10,None),(20,20,None),(90,90,None),(150,150,None)]
        rect=QRectF(0,0,100,100)
        groups=_preview_marker_groups(markers,rect,lambda p:QPointF(*p),32)
        self.assertEqual(sorted(map(len,groups)),[1,3])
        zoom=_preview_marker_groups(markers,rect,lambda p:QPointF(p[0]*3,p[1]*3),32)
        self.assertEqual(sorted(map(len,zoom)),[1,2])
        self.assertEqual(sorted(i for g in zoom for i,_,_ in g),[0,1,2])
    def test_painter_keeps_every_visible_marker(self):
        im=QImage(1200,1200,QImage.Format.Format_RGB32);im.fill(QColor("#344D40"))
        out=QImage(1200,1200,QImage.Format.Format_RGB32)
        markers=[(40*x+10,40*y+10,None) for y in range(28) for x in range(28)]
        markers.extend([(10,10,None)]*200)
        p=QPainter(out)
        try:
            hits=_paint_route(p,1200,1200,{"strokes":[{"points":[[10,10],[1150,1150]]}]},(0,0,1200,1200),im,markers=markers)
        finally:p.end()
        self.assertEqual(sorted(i for _,indices in hits for i in indices),list(range(len(markers))))
        self.assertGreater(len(hits),220)
