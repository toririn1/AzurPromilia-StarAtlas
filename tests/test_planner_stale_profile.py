"""Stale planner profile must fail closed and retain the user's draft."""
import unittest
from unittest.mock import Mock,patch
from ap_map_overlay import ui_text_scale,public_route_catalog_dialog as catalog
from ap_map_overlay.easy_route_dialog import EasyRouteDialog
from PyQt6.QtCore import Qt
import test_planner_responsive as fixture

class StaleProfile(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    fixture.PlannerResponsiveTests.setUpClass.__func__(cls)
 def setUp(self):
    fixture.PlannerResponsiveTests.setUp(self)
 click=fixture.PlannerResponsiveTests.click
 shot=fixture.PlannerResponsiveTests.shot
 def test_actual_profile_revision_change(self):
    ui_text_scale.set_text_scale(150);p=EasyRouteDialog(None,self.db,None,None,gps=self.gps,on_open_catalog=Mock());p.resize(560,420);p.show();self.app.processEvents();p.resize(560,420);self.app.processEvents();self.addCleanup(p.accept)
    p.goal.setCurrentIndex(p.goal.findData("shiny"))
    for i in range(p.matches.count()):
      g=p._groups[p.matches.item(i).data(Qt.ItemDataRole.UserRole)]
      if 2<=len(g.ids)<=20:break
    else:self.fail("no suitable target")
    p.matches.setCurrentRow(i);self.click(p.add_button);self.click(p.recommend_button)
    before=self.gps.get_snapshot();ids=tuple(p._ids());self.db.profile_revision+=1
    with patch.object(catalog,"confirm_route_dialog",return_value=True) as confirm:self.click(p.start_button)
    confirm.assert_not_called();self.assertEqual(self.gps.get_snapshot(),before);self.assertEqual(tuple(p._ids()),ids);self.assertTrue(p._feedback_scroll.isVisible());self.assertTrue(p.isVisible())
    self.assertFalse(p.start_button.isEnabled());self.assertFalse(p.save_button.isEnabled());self.assertFalse(p.recommend_button.isEnabled());self.assertTrue(p.close_button.isEnabled());self.assertEqual(p.close_button.objectName(),"aiPrimary")
    self.shot(p,"actual-stale-profile")
    # A subsequent view/change does not re-enable unusable route actions or clear error.
    p._invalidate();self.app.processEvents();self.assertFalse(p.recommend_button.isEnabled());self.assertTrue(p._feedback_scroll.isVisible());self.assertEqual(p.close_button.objectName(),"aiPrimary")
    self.assertEqual(self.gps.get_snapshot(),before)
