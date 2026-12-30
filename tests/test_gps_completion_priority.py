"""CPU-only final-route notification priority. No capture or progress writes."""
import unittest
from ap_map_overlay.toast_display import offer_event,select_events

class GpsCompletionPriorityTest(unittest.TestCase):
    def event(self,kind,t):
        return {"kind":kind,"title":kind,"created_mono":t}
    def test_final_survives_unrelated_old_marks_and_discoveries(self):
        final=self.event("gps_done",10.)
        for kind in ("existing_done","verified_undone"):
            later=self.event(kind,10.05)
            for mode in ("brief","detail"):
                self.assertEqual(offer_event([final],later,mode,mono_now=10.05,wall_now=10.05,ttl=4.5),[final])
            self.assertEqual(select_events([final,later],"brief"),(final,))
    def test_expiry_off_no_replay(self):
        final=self.event("gps_done",10.)
        later=self.event("existing_done",15.)
        self.assertEqual(offer_event([final],later,"brief",mono_now=15.,wall_now=15.,ttl=4.5),[later])
        self.assertEqual(offer_event([final],later,"off",mono_now=11.,wall_now=11.,ttl=4.5),[])
        self.assertEqual(select_events([final],"off"),())
    def test_manual_undo_new_route_events_replace(self):
        final=self.event("gps_done",10.)
        for kind in ("auto_done","estimated_done","undo","gps_step","gps_warp_next","gps_done"):
            later=self.event(kind,11.)
            self.assertEqual(offer_event([final],later,"brief",mono_now=11.,wall_now=11.,ttl=4.5),[later])
            self.assertEqual(select_events([final,later],"brief"),(later,))
