import os,unittest
from types import SimpleNamespace as S
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication,QDialog
from PyQt6.QtCore import Qt
from ap_map_overlay.kibo_preset_dialog import KiboPresetDialog
from ap_map_overlay.kibo_preset_core import preview as real_preview

def point(pid,name,cat="capturable_kibo",area=101000):
    return S(id=pid,name=name,species=(name,),category=cat,area_id=area)

class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def fixture(self):
        points=[point("a","sapphire"),point("b","yak","boss"),point("c","sapphire",area=100000)]
        identities={"sapphire":"500713","yak":"500082"}
        return patch("ap_map_overlay.kibo_preset_dialog.preview",
            side_effect=lambda p,region,pois,**kw:real_preview(p,region,pois,identity=identities.get,**kw)),points
    def test_boss_explicit_and_information_not_addable(self):
        ctx,points=self.fixture()
        with ctx:
            d=KiboPresetDialog(None,101000,"지역",points)
            d.kind.setCurrentIndex(1)
            for i in range(d.preset.count()):
                if d.preset.itemData(i).key=="mine":d.preset.setCurrentIndex(i);break
            self.assertFalse(d.add.isEnabled());self.assertEqual(len(d.rows),2)
            d.all_button.click();self.assertTrue(d.add.isEnabled())
            self.assertEqual(d._checked()[0].ids,("a",))
            self.assertFalse(d.items.item(1).flags()&Qt.ItemFlag.ItemIsUserCheckable)
            d.acquisition.setCurrentIndex(1)
            self.assertFalse(d.add.isEnabled());d.all_button.click()
            self.assertEqual(d._checked()[0].ids,("b",));d.add.click()
            self.assertEqual(d.result(),QDialog.DialogCode.Accepted)
            self.assertEqual(d.groups[0].ids,("b",))
            d.deleteLater()
    def test_no_add_without_user_choice(self):
        ctx,points=self.fixture()
        with ctx:
            d=KiboPresetDialog(None,101000,"지역",points)
            self.assertFalse(d.add.isEnabled());self.assertEqual(d.groups,())
            d.reject();self.assertEqual(d.groups,())
            d.deleteLater()

if __name__=="__main__":unittest.main()

class BulkSelectionTests(unittest.TestCase):
    def test_atomic_cap_and_dedup(self):
        from ap_map_overlay.easy_route_dialog import EasyRouteDialog,TargetGroup
        from unittest.mock import Mock
        by_id={str(i):S(id=str(i),area_id=101000,world_x=1,world_z=2,native_px=3,native_py=4) for i in range(202)}
        existing=TargetGroup("old","old",("0",))
        hub=S(_selected={"old":existing},region=S(currentData=lambda:101000),
              db=S(poi_by_id=by_id,areas={101000:S(boundary_z7=(1,))}),status=Mock(),_set_status=Mock(),_refresh=Mock())
        one=TargetGroup("one","one",tuple(str(i) for i in range(200)))
        over=TargetGroup("over","over",("200","201"))
        with patch("ap_map_overlay.easy_route_dialog.native_point_in_bounds",return_value=True):
            self.assertFalse(EasyRouteDialog._add_groups(hub,(one,over)))
            self.assertEqual(hub._selected,{"old":existing});hub._refresh.assert_not_called()
            hub._set_status.assert_called_once()
            self.assertTrue(EasyRouteDialog._add_groups(hub,(one,)))
            self.assertEqual(set(hub._selected),{"old","one"});hub._refresh.assert_called_once()
