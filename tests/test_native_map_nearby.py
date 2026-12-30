"""Static nearby candidates, exact grouping and bounded display; no capture/state."""
from types import SimpleNamespace as S
import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import Qt,QPointF
from PyQt6.QtWidgets import QApplication,QListWidgetItem
from ap_map_overlay.native_map_dialog import NativeMapDialog
from ap_map_overlay.native_map_dialog import _near_candidates,_near_group,_near_icon,_small_icon

class NearbyCandidatesTests(unittest.TestCase):
    def test_bounded_grouped_distance_search(self):
        def point(i,group="capturable_kibo",x=0,z=0):
            return S(id=str(i),category=group,group_id=group,
                     world_x=x,world_z=z,name="raw",name_ko="한국어",
                     category_label="raw",species=("raw",) if group=="capturable_kibo" else (),icon_rel="")
        db=S(areas={1:S(projection=S(pixel_to_world=lambda x,y:(x,y)))},
             pois_by_area={1:[point(i,x=i) for i in range(25)]+[point("crop","collect",3,4),point("chest","daily_chest",5,12),point("far","chest",1000)]},
             kibo_display_label=lambda raw:"섀도우뱃")
        groups=dict((g,(n,rows)) for g,n,rows in _near_candidates(db,1,0,0,150))
        self.assertEqual((groups["키보"][0],len(groups["키보"][1])),(25,15))
        self.assertEqual(groups["채집"][1][0][0],25)
        self.assertEqual(groups["상자"][1][0][0],169)
        result=_near_candidates(db,1,0,0,150,"키보","섀도우뱃")
        self.assertEqual((result[0][1],len(result[0][2])),(25,25))
        self.assertEqual(_near_candidates(db,1,0,0,150,"키보","missing"),[])
    def test_exploration_categories_have_named_nearby_filters(self):
        for category in ("viewpoint","reading","fine_book","letter"):
            self.assertEqual(_near_group(S(category=category,group_id="explore_misc")),"전망·읽을거리")
        self.assertEqual(_near_group(S(category="kibo_puzzle",group_id="kibo_puzzle")),"키보 퍼즐")

    def test_list_activation_selects_and_recenters_without_side_effects(self):
        self.app=QApplication.instance() or QApplication([])
        dialog=NativeMapDialog(None,S(areas={1:object()}),None,None)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.near_list.accessibleName(),"주변 지점 목록")
        self.assertEqual(dialog.zoom_in.accessibleName(),"지도 확대")
        self.assertTrue(dialog.category.toolTip())
        item=QListWidgetItem("candidate")
        item.setData(Qt.ItemDataRole.UserRole,"id")
        dialog.near_list.addItem(item)
        dialog.canvas.markers={"id":(QPointF(123,456),)}
        with patch.object(dialog,"_set_detail"),patch.object(dialog.canvas,"recenter") as recenter:
            dialog.near_list.itemActivated.emit(item)
            self.assertEqual(dialog._selected,"id")
            self.assertEqual(dialog.canvas.selected_id,"id")
            recenter.assert_called_once_with(123.,456.)
            dialog._near_selected(None)
            dialog._near_selected(QListWidgetItem("missing"))
            recenter.assert_called_once_with(123.,456.)

    def test_icon_generic_and_reject_nonlocal(self):
        db=S(_kibo_species={"a":{"icon_url":"/static/assets/kibo_pixels/1.png"}})
        self.assertEqual(_near_icon(db,S(species=("a",))),"/static/assets/kibo_pixels/1.png")
        # Multi-species rows intentionally retain a verified species icon
        # alongside an unknown-species fallback (native_map_dialog.py _near_icon).
        known="/static/assets/kibo_pixels/1.png";generic="/assets/icon/kibo.png"
        both=_near_icon(db,S(species=("a","b")))
        self.assertEqual(both,(known,generic))
        self.assertEqual(_near_icon(db,S(species=("b","c"))),(generic,generic))
        from PyQt6.QtGui import QImage,QColor
        from PyQt6.QtCore import QSize
        self.app=QApplication.instance() or QApplication([])
        seen=[]
        class SyntheticReader:
            def __init__(self,path):seen.append(str(path));self.path=str(path)
            def size(self):return QSize(16,16)
            def setScaledSize(self,size):pass
            def read(self):
                img=QImage(16,16,QImage.Format.Format_ARGB32_Premultiplied)
                img.fill(QColor("#FF0020" if self.path.endswith("1.png") else "#008000"));return img
        _small_icon.cache_clear()
        try:
            with patch("ap_map_overlay.native_map_dialog.QImageReader",SyntheticReader):
                composite=_small_icon(both)
                self.assertEqual((composite.width(),composite.height()),(24,24))
                self.assertEqual(composite.pixelColor(2,3),QColor("#FF0020"))
                self.assertEqual(len(seen),1);self.assertTrue(seen[0].endswith("1.png"))
                fallback=_small_icon((generic,generic))
                self.assertEqual(fallback.pixelColor(0,0),QColor("#008000"))
                self.assertEqual(len(seen),2);self.assertTrue(seen[1].endswith("kibo.png"))
        finally:_small_icon.cache_clear()
        self.assertIsNone(_small_icon("https://example.invalid/no.png"))
        self.assertIsNone(_small_icon("/assets/icon/../../escape.png"))
if __name__=="__main__":unittest.main()