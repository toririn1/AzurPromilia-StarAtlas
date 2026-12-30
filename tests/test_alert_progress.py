import unittest
from types import SimpleNamespace
from ap_map_overlay.semantic_alert import alert_progress,fit_progress

class AlertProgressTests(unittest.TestCase):
    def setUp(self):
        self.calls=[];self.done=2
        def stats(area):
            self.calls.append(area)
            return {"group_counts":{"chest":{"done":self.done,"total":5},"daily_chest":{"done":self.done,"total":50}}}
        self.db=SimpleNamespace(pois_by_area={4:[]},state_version=1,profile_revision=0,stats_summary=stats)
        self.host=SimpleNamespace(db=self.db)
        self.poi=SimpleNamespace(group_id="chest",category="chest",area_id=4)
    def test_cache_and_undo(self):
        for _ in range(100):
            self.assertEqual(alert_progress(self.host,self.poi),"체크 2/5")
        self.assertEqual(self.calls,[4])
        self.done=3;self.db.state_version+=1
        self.assertEqual(alert_progress(self.host,self.poi),"체크 3/5")
        self.done=2;self.db.state_version+=1
        self.assertEqual(alert_progress(self.host,self.poi),"체크 2/5")
    def test_daily(self):
        self.poi.group_id=self.poi.category="daily_chest"
        self.assertEqual(alert_progress(self.host,self.poi),"오늘 체크 2")
    def test_unknown(self):
        self.poi.group_id=self.poi.category="egg"
        self.assertEqual(alert_progress(self.host,self.poi),"")
        self.poi.group_id=self.poi.category="chest";self.poi.area_id=99
        self.assertEqual(alert_progress(self.host,self.poi),"")
        self.assertEqual(self.calls,[])
    def test_profile(self):
        self.assertEqual(alert_progress(self.host,self.poi),"체크 2/5")
        self.done=0;self.db.profile_revision+=1
        self.assertEqual(alert_progress(self.host,self.poi),"체크 0/5")
    def test_bad_count(self):
        self.done=6
        self.assertEqual(alert_progress(self.host,self.poi),"")
    def test_fit(self):
        m=lambda s:len(s)*8
        wide=fit_progress(360,8,m,"상자","지도 후보","45m","","체크 2/5")
        self.assertEqual(wide[-2],"체크 2/5")
        narrow=fit_progress(124,8,m,"상자","지도 후보","45m","","체크 2/5")
        self.assertEqual(narrow[-2],"")
        self.assertEqual(wide[1],narrow[1])
