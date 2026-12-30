from ap_map_overlay.toast_display import offer_event,event_age,card_lines
import unittest


class EventFreshnessTests(unittest.TestCase):
    def ev(self,kind,t):
        return dict(kind=kind,title=kind,ts=1000+t,created_mono=t,id=str(t))
    def offer(self,events,kind,t,mode="brief",**kw):
        return offer_event(events,self.ev(kind,t),mode,mono_now=t,wall_now=1000+t,ttl=4.5,**kw)
    def test_low_value_never_replays(self):
        high=self.offer([],"estimated_done",1)
        suppressed=self.offer(high,"existing_done",2)
        self.assertEqual(suppressed,high)
        self.assertEqual(event_age(suppressed[0],6,999),5)
        self.assertEqual(self.offer(suppressed,"existing_done",6),[self.ev("existing_done",6)])
        self.assertEqual(self.offer(high,"auto_done",3),[self.ev("auto_done",3)])
        self.assertEqual(self.offer(high,"verified_undone",3,hide_discoveries=True),high)
        self.assertEqual(self.offer(high,"auto_done",3,mode="off"),[])
    def test_detail_uses_latest_no_backlog(self):
        old=self.offer([],"existing_done",1,"detail")
        self.assertEqual(self.offer(old,"existing_done",2,"detail"),[self.ev("existing_done",2)])
        self.assertTrue(card_lines(self.ev("existing_done",2),"brief")[0].startswith("✓"))
    def test_monotonic_expiry_not_wall(self):
        event=self.ev("existing_done",10)
        self.assertAlmostEqual(event_age(event,14.5,0),4.5)
        self.assertLess(event_age(event,9,1000),0)


if __name__=="__main__":
    unittest.main()
