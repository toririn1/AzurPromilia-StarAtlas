"""Offscreen quick filter intent and UX tests using isolated synthetic state."""
import os,unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import Mock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import Qt,QPoint,QRect
from PyQt6.QtTest import QTest
from ap_map_overlay import ui_text_scale
import test_map_quick_tools as fixture

class Fixture(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    fixture.MapQuickTests.setUpClass.__func__(cls)
 def setUp(self):
    self.enterContext(patch.object(ui_text_scale,"_current",100))
    fixture.MapQuickTests.setUp(self)

class Cases(Fixture):
 def test_same_region_independent_selection_is_not_lost(self):
    self.snap.big_map_view=S(area_id=1)
    db=self.hub.db; db.profile_revision=1
    values={'active_groups':[], 'selected_kibo_species':[], 'selected_collect_items':[]}
    db.kibo_species_by_area={1:[{'name':'local_a','name_ko':'Target A','count':2},{'name':'local_b','name_ko':'Target B','count':3}],2:[{'name':'other','name_ko':'Other Area','count':1}]}
    db.collect_items_by_area={1:[]}
    db.get_filter_state=lambda:{k:list(v) for k,v in values.items()}
    db.update_filters=Mock(side_effect=lambda **kw:values.update(kw))
    db.set_group_enabled=Mock()
    self.hub.route_action=lambda fn,*args,**kw:(fn(*args,**kw),True)[1]
    self.quick.refresh(self.snap)
    QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton)
    QTest.mouseClick(self.quick.panel.actions['filter'],Qt.MouseButton.LeftButton)
    QTest.mouseClick(self.quick.panel.filter_tabs['kibo'],Qt.MouseButton.LeftButton)
    self.app.processEvents()
    listing=self.quick.panel.filter_list
    item=next(listing.item(i) for i in range(listing.count()) if listing.item(i).data(Qt.ItemDataRole.UserRole)=='local_a')
    rect=listing.visualItemRect(item)
    QTest.mouseClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(rect.left()+10,rect.center().y()))
    self.assertIn('local_a',self.quick.filter_draft['kibo'])
    self.assertEqual(values['selected_kibo_species'],[])
    # Existing other-window/DB change made after quick panel opens.
    values['selected_kibo_species']=['local_b','other']
    values['active_groups']=['capturable_kibo']
    self.quick.apply_filter()
    # Must merge a nonconflicting per-item change or reject visibly without losing it.
    self.assertIn('local_b',values['selected_kibo_species'],'Independent same-area selection was silently erased.')
    self.assertIn('other',values['selected_kibo_species'])


 def open_fixture(self,initial=(),groups=()):
    self.snap.big_map_view=S(area_id=1)
    db=self.hub.db;db.profile_revision=1
    state={'active_groups':list(groups),'selected_kibo_species':list(initial),'selected_collect_items':[]}
    db.kibo_species_by_area={1:[{'name':'local_a','name_ko':'A','count':2},{'name':'local_b','name_ko':'B','count':3}],2:[{'name':'other','name_ko':'Other','count':1}]}
    db.collect_items_by_area={1:[{'name':'herb','name_ko':'Herb','count':1}]}
    db.get_filter_state=lambda:{k:list(v) for k,v in state.items()}
    db.update_filters=Mock(side_effect=lambda **kw:state.update(kw))
    def set_group(raw,checked):
        groups=set(state["active_groups"])
        if checked:groups.add(raw)
        else:groups.discard(raw)
        state["active_groups"]=sorted(groups)
    db.set_group_enabled=Mock(side_effect=set_group)
    self.hub.route_action=lambda fn,*args,**kw:(fn(*args,**kw),True)[1]
    self.quick.refresh(self.snap);QTest.mouseClick(self.quick.button,Qt.MouseButton.LeftButton)
    QTest.mouseClick(self.quick.panel.actions['filter'],Qt.MouseButton.LeftButton)
    QTest.mouseClick(self.quick.panel.filter_tabs['kibo'],Qt.MouseButton.LeftButton);self.app.processEvents()
    return db,state
 def click_item(self,raw):
    listing=self.quick.panel.filter_list;item=next(listing.item(i) for i in range(listing.count()) if listing.item(i).data(Qt.ItemDataRole.UserRole)==raw)
    r=listing.visualItemRect(item);QTest.mouseClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(r.left()+10,r.center().y()));self.app.processEvents()
 def test_concurrent_removal(self):
    db,state=self.open_fixture(['local_b'],['capturable_kibo']);self.click_item('local_a')
    state['selected_kibo_species']=['other'];self.quick.apply_filter()
    self.assertEqual(set(state['selected_kibo_species']),{'local_a','other'});db.update_filters.assert_called_once()
 def test_deselection_preserves_concurrent_add(self):
    db,state=self.open_fixture(['local_a'],['capturable_kibo']);self.click_item('local_a')
    state['selected_kibo_species']=['local_a','local_b','other'];self.quick.apply_filter()
    self.assertEqual(set(state['selected_kibo_species']),{'local_b','other'});db.update_filters.assert_called_once()
 def test_bulk_clear_visible_intent(self):
    db,state=self.open_fixture(['local_a','other'],['capturable_kibo']);self.quick.filter_bulk(False)
    state['selected_kibo_species']=['local_a','local_b','other'];self.quick.apply_filter()
    self.assertEqual(set(state['selected_kibo_species']),{'other'});db.update_filters.assert_called_once()
 def test_noop_preserves_concurrent_add(self):
    db,state=self.open_fixture();state['selected_kibo_species']=['local_b'];self.quick.apply_filter()
    self.assertEqual(state['selected_kibo_species'],['local_b']);db.update_filters.assert_not_called()
 def test_cancel_preserves_external(self):
    db,state=self.open_fixture();self.click_item('local_a');state['selected_kibo_species']=['local_b'];self.quick.close_filter()
    self.assertEqual(state['selected_kibo_species'],['local_b']);db.update_filters.assert_not_called()
 def test_deactivate_last(self):
    db,state=self.open_fixture(['local_a'],['capturable_kibo']);self.click_item('local_a');self.quick.apply_filter()
    self.assertEqual(state['selected_kibo_species'],[]);self.assertNotIn('capturable_kibo',state['active_groups']);db.update_filters.assert_called_once()
 def test_collect_concurrent_same_area(self):
    db,state=self.open_fixture();db.collect_items_by_area={1:[{'name':'herb','name_ko':'Herb','count':1},{'name':'ore','name_ko':'Ore','count':1}]}
    self.quick.close_filter();self.quick.open_filter();self.quick.filter_tab('collect');self.app.processEvents()
    self.click_item('herb');state['selected_collect_items']=['ore'];state['active_groups']=['collect'];self.quick.apply_filter()
    self.assertEqual(set(state['selected_collect_items']),{'herb','ore'});db.update_filters.assert_called_once()
 def test_same_item_explicit_intent_wins(self):
    db,state=self.open_fixture(['local_a'],['capturable_kibo']);self.click_item('local_a');self.click_item('local_a')
    state['selected_kibo_species']=['local_b'];self.quick.apply_filter()
    self.assertEqual(set(state['selected_kibo_species']),{'local_a','local_b'})
class UX(Fixture):
 open_fixture=Cases.open_fixture
 click_item=Cases.click_item
 def prepare(self,scale=150,small=True):
    self.enterContext(patch.object(ui_text_scale,"_current",scale))
    from ap_map_overlay.alert_drag_editor import Viewport
    from ap_map_overlay.font_ko import install_application_font
    install_application_font(self.app)
    if small:
        self.view=Viewport(7,(0,0,640,360),(0,0,427,240),1.5)
        self.snap.viewport_screen_rect=self.view.physical
    db,state=self.open_fixture(["other"],["capturable_kibo"])
    p=self.quick.panel
    self.app.processEvents()
    return db,state,p
 def click(self,w):
    self.assertTrue(w.isVisible() and w.isEnabled(),w.text())
    self.assertTrue(self.quick.panel.rect().contains(QRect(w.mapTo(self.quick.panel,QPoint()),w.size())),w.text())
    QTest.mouseClick(w,Qt.MouseButton.LeftButton);self.app.processEvents()
 def row(self,raw,body=True):
    listing=self.quick.panel.filter_list
    item=next(listing.item(i) for i in range(listing.count()) if listing.item(i).data(Qt.ItemDataRole.UserRole)==raw)
    listing.scrollToItem(item);self.app.processEvents()
    r=listing.visualItemRect(item).intersected(listing.viewport().rect())
    self.assertFalse(r.isEmpty(),raw)
    x=r.center().x() if body else r.left()+10
    QTest.mouseClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(x,r.center().y()))
    self.app.processEvents()
 def shot(self,p,name):
    output=os.environ.get("FILTER_QA_OUTPUT")
    if not output:return
    target=Path(output)
    target.mkdir(exist_ok=True)
    self.assertTrue(p.grab().save(str(target/(name+".png"))))
 def geometry(self,p):
    self.assertTrue(QRect(*self.view.logical).contains(p.geometry()),str(p.geometry()))
    self.assertFalse(p.scroll.isVisible())
    for w in (p.close_button,*p.filter_tabs.values(),*p.filter_bulk_buttons.values(),p.filter_back,p.filter_apply,p.filter_title):
        self.assertTrue(w.isVisible())
        self.assertTrue(p.rect().contains(QRect(w.mapTo(p,QPoint()),w.size())),str(w.geometry()))
        self.assertGreaterEqual(w.height(),w.fontMetrics().height(),getattr(w,"text",lambda:"")())
        if w is not p.close_button:self.assertGreaterEqual(w.width(),w.fontMetrics().horizontalAdvance(w.text()),w.text())
    self.assertGreaterEqual(p.filter_list.viewport().height(),20)
    self.assertFalse(p.filter_list.horizontalScrollBar().isVisible())
    self.assertTrue(p.windowFlags()&Qt.WindowType.WindowDoesNotAcceptFocus)
    self.assertIsNone(self.app.overrideCursor())
    print("geometry",p.width(),p.height(),"list",p.filter_list.viewport().height(),"font",p.filter_title.fontMetrics().height(),"apply",p.filter_apply.height(),flush=True)
 def test_compact_150_fixed_actions_and_transaction(self):
    db,state,p=self.prepare()
    self.geometry(p)
    self.assertIn("적용 후 반영",p.filter_title.text())
    self.assertFalse(p.filter_apply.isEnabled())
    self.shot(p,"compact-initial")
    self.row("local_a")
    self.assertIn("1/2",p.filter_title.text())
    self.assertTrue(p.filter_apply.isEnabled())
    self.assertEqual(p.filter_back.text(),"취소")
    self.assertIn("적용 대기",p.filter_tabs["kibo"].accessibleName())
    db.update_filters.assert_not_called()
    self.shot(p,"compact-pending")
    self.click(p.filter_tabs["groups"])
    self.assertIn("즉시 반영",p.filter_title.text())
    self.assertIn("적용 대기",p.filter_title.text())
    self.assertTrue(p.filter_apply.isEnabled())
    self.geometry(p)
    first=p.filter_list.item(0).data(Qt.ItemDataRole.UserRole)
    self.row(first)
    db.set_group_enabled.assert_called_once_with(first,True)
    self.assertIn(first,state["active_groups"])
    self.click(p.filter_bulk_buttons["all"])
    db.update_filters.assert_called_once()
    self.assertIn("capturable_kibo",state["active_groups"])
    group_before=set(state["active_groups"])
    self.shot(p,"compact-categories")
    self.click(p.filter_tabs["collect"])
    self.row("herb",False)
    self.assertTrue(p.filter_apply.isEnabled())
    self.assertEqual(state["selected_collect_items"],[])
    self.shot(p,"compact-collect")
    # One apply across both staged tabs; a concurrent same-region add survives.
    state["selected_kibo_species"]=["local_b","other"]
    self.click(p.filter_apply)
    self.assertEqual(set(state["selected_kibo_species"]),{"local_a","local_b","other"})
    self.assertEqual(state["selected_collect_items"],["herb"])
    self.assertEqual(set(state["active_groups"]),group_before|{"collect"})
    self.assertEqual(db.update_filters.call_count,2)
    self.assertFalse(p.filter_box.isVisible())
    self.assertTrue(p.scroll.isVisible())
 def test_retry_cancel_and_empty(self):
    db,state,p=self.prepare(scale=150,small=False)
    self.row("local_a")
    self.hub.route_action=lambda *a,**k:False
    self.click(p.filter_apply)
    self.assertTrue(p.filter_box.isVisible())
    self.assertIn("적용 실패",p.filter_title.text())
    self.assertTrue(p.filter_apply.isEnabled())
    self.assertEqual(state["selected_kibo_species"],["other"])
    self.shot(p,"retry-error")
    self.click(p.filter_back)
    self.assertEqual(state["selected_kibo_species"],["other"])
    self.hub.route_action=lambda fn,*a,**k:(fn(*a,**k),True)[1]
    db.collect_items_by_area={}
    self.click(p.actions["filter"]);self.click(p.filter_tabs["collect"])
    self.assertIn("0/0",p.filter_title.text())
    self.assertFalse(p.filter_apply.isEnabled())
    self.assertTrue(all(not b.isEnabled() for b in p.filter_bulk_buttons.values()))
    self.click(p.filter_back)
    self.assertFalse(p.filter_box.isVisible())
 def test_bulk_none_explicit_and_close(self):
    db,state,p=self.prepare(scale=100,small=False)
    self.click(p.filter_bulk_buttons["none"])
    self.assertIn("0/2",p.filter_title.text())
    self.assertTrue(p.filter_apply.isEnabled())
    state["selected_kibo_species"]=["local_b","other"]
    self.click(p.filter_apply)
    self.assertEqual(state["selected_kibo_species"],["other"])
    self.click(p.actions["filter"])
    self.click(p.filter_tabs["kibo"]);self.click(p.filter_bulk_buttons["all"])
    self.assertIn("2/2",p.filter_title.text())
    self.shot(p,"normal-all")
    self.click(p.close_button)
    self.assertFalse(p.isVisible())
    self.assertEqual(state["selected_kibo_species"],["other"])
    db.update_filters.assert_called_once()

 def test_revisit_merges_latest_and_preserves_draft(self):
    db,state,p=self.prepare(scale=100,small=False)
    self.row("local_a")
    self.click(p.filter_tabs["collect"])
    state["selected_kibo_species"]=["local_b","other"]
    self.click(p.filter_tabs["kibo"])
    self.assertIn("2/2",p.filter_title.text())
    self.assertIn("적용 필요",p.filter_title.text())
    self.click(p.filter_apply)
    self.assertEqual(set(state["selected_kibo_species"]),{"local_a","local_b","other"})
    db.update_filters.assert_called_once()
 def test_row_drag_does_not_toggle(self):
    db,state,p=self.prepare(scale=100,small=False)
    listing=p.filter_list
    a=listing.visualItemRect(listing.item(0)).center()
    b=listing.visualItemRect(listing.item(1)).center()
    QTest.mousePress(listing.viewport(),Qt.MouseButton.LeftButton,pos=a)
    QTest.mouseMove(listing.viewport(),b)
    QTest.mouseRelease(listing.viewport(),Qt.MouseButton.LeftButton,pos=b)
    self.app.processEvents()
    self.assertIn("0/2",p.filter_title.text())
    self.assertFalse(p.filter_apply.isEnabled())
    self.row("local_a")
    self.assertIn("1/2",p.filter_title.text())
 def test_category_failure_and_retry(self):
    db,state,p=self.prepare(scale=100,small=False)
    self.click(p.filter_tabs["groups"])
    self.hub.route_action=lambda *a,**k:False
    self.click(p.filter_bulk_buttons["all"])
    self.assertTrue(p.filter_box.isVisible())
    self.assertIn("반영 실패",p.filter_title.text())
    self.assertEqual(state["active_groups"],["capturable_kibo"])
    self.assertFalse(p.filter_apply.isEnabled())
    self.hub.route_action=lambda fn,*a,**k:(fn(*a,**k),True)[1]
    self.click(p.filter_bulk_buttons["all"])
    self.assertIn("즉시 반영",p.filter_title.text())
    self.assertIn("capturable_kibo",state["active_groups"])
    db.update_filters.assert_called_once()


 def test_retry_success_and_context_loss(self):
    db,state,p=self.prepare(scale=150,small=False)
    self.row("local_a")
    self.hub.route_action=lambda *a,**k:False
    self.click(p.filter_apply)
    self.assertIn("적용 실패",p.filter_title.text())
    self.hub.route_action=lambda fn,*a,**k:(fn(*a,**k),True)[1]
    self.click(p.filter_apply)
    self.assertEqual(set(state["selected_kibo_species"]),{"local_a","other"})
    db.update_filters.assert_called_once()
    self.click(p.actions["filter"])
    self.click(p.filter_tabs["kibo"])
    self.row("local_b")
    db.profile_revision+=1
    self.quick.refresh(self.snap)
    self.assertFalse(p.isVisible())
    self.assertIsNone(self.quick.filter_draft)
    self.assertEqual(set(state["selected_kibo_species"]),{"local_a","other"})
    db.update_filters.assert_called_once()

 def test_global_compact_filter_scope(self):
    from ap_map_overlay.map_quick_tools import MapQuickTools
    self.quick.dispose()
    self.quick=MapQuickTools(self.hub,read_view=lambda hwnd:self.view,
        read_foreground=lambda:self.foreground,clock=lambda:self.now,global_menu=True)
    self.addCleanup(self.quick.dispose)
    db,state,p=self.prepare()
    self.assertIn("전체",p.title.text())
    self.assertIn("1/3",p.filter_title.text())
    self.geometry(p)
    self.click(p.filter_bulk_buttons["all"])
    self.assertIn("3/3",p.filter_title.text())
    self.shot(p,"global-compact")
    self.click(p.filter_apply)
    self.assertEqual(set(state["selected_kibo_species"]),{"local_a","local_b","other"})
    db.update_filters.assert_called_once()
