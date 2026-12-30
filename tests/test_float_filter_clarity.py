"""Actual tri-state indicator contrast and immediate selection scope."""
import os,unittest
from pathlib import Path
from unittest.mock import patch
from time import perf_counter
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import Qt,QPoint
from PyQt6.QtWidgets import QStyleOptionButton,QStyle,QLabel
from PyQt6.QtTest import QTest
from ap_map_overlay.native_filter_picker import filter_rows
from ap_map_overlay.font_ko import install_application_font
import test_floating_map as fixture

class Clarity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):fixture.FloatingMapTests.setUpClass.__func__(cls);assert install_application_font(cls.app)
    def setUp(self):fixture.FloatingMapTests.setUp(self)
    def indicator(self,check):
        self.app.processEvents();opt=QStyleOptionButton();check.initStyleOption(opt)
        rect=check.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator,opt,check)
        pix=check.grab();dt=pix.devicePixelRatio();img=pix.toImage()
        # actual visible indicator crop, excluding label and outline
        return [img.pixelColor(round((rect.left()+x)*dt),round((rect.top()+y)*dt)).getRgb()[:3] for y in range(3,rect.height()-3) for x in range(3,rect.width()-3)]
    def test_partial_is_visible_and_scope_clear(self):
        d=self.dialog;self.db.update_filters(selected_kibo_species=[],selected_collect_items=[]);before=self.gps.get_snapshot()
        d.show_floating();d.resize(380,300);self.app.processEvents();self.snap.capture_mono=perf_counter();d.refresh_existing(self.snap,fixture.FloatingMapTests.state(self))
        with patch('ap_map_overlay.native_map_dialog.QCursor.pos',return_value=d.mapToGlobal(d.rect().center())):
            d._set_float_hover(True);self.app.processEvents()
            QTest.mouseClick(d.float_filter_btn,Qt.MouseButton.LeftButton);self.app.processEvents()
            check,detail=d.float_bulk['kibo'];self.assertTrue(check.isVisible());self.assertEqual(check.checkState(),Qt.CheckState.Unchecked)
            empty=self.indicator(check)
            values={x.raw for x in filter_rows(self.db,'kibo')};self.assertGreater(len(values),1)
            state=self.db.get_filter_state();groups=set(state['active_groups'])|{'capturable_kibo'}
            self.db.update_filters(active_groups=sorted(groups),selected_kibo_species=[sorted(values)[0]]);d._sync_float_filters(force=True);self.app.processEvents();self.assertEqual(check.checkState(),Qt.CheckState.PartiallyChecked)
            partial=self.indicator(check)
            output=os.environ.get("FRIEND_QA_OUTPUT")
            if output:
                out=Path(output);out.mkdir(parents=True,exist_ok=True)
                self.assertTrue(d.float_menu.grab().save(str(out/"partial.png")))
            QTest.mouseClick(check,Qt.MouseButton.LeftButton,pos=QPoint(8,check.height()//2));self.app.processEvents();self.assertEqual(set(self.db.get_filter_state()['selected_kibo_species']),values);self.assertEqual(check.checkState(),Qt.CheckState.Checked)
            full=self.indicator(check);QTest.mouseClick(check,Qt.MouseButton.LeftButton,pos=QPoint(8,check.height()//2));self.app.processEvents();self.assertEqual(self.db.get_filter_state()['selected_kibo_species'],[]);self.assertEqual(check.checkState(),Qt.CheckState.Unchecked);self.assertEqual(self.gps.get_snapshot(),before)
            delta=lambda a,b:sum(sum(abs(x-y) for x,y in zip(p,q)) for p,q in zip(a,b))/len(a)
            print('indicator RGB mean L1 partial-v-empty',delta(partial,empty),'partial-v-full',delta(partial,full))
            self.assertGreater(delta(partial,empty),40,'partial indicator appears empty')
            self.assertGreater(delta(partial,full),8,'partial indicator appears fully checked')
            self.assertTrue(any('즉시 반영' in x.text() and x.isVisible() for x in d.float_filter_content.findChildren(QLabel)))
