"""Bounded recorder tests without capture, GPU or actual owner telemetry."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import patch
from ap_map_overlay.camera_anomaly_trace import CameraAnomalyTrace, camera_anomaly_from_environment

class CameraAnomalyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)
        self.now=0.
        self.trace=CameraAnomalyTrace(self.path,clock=lambda:self.now)
    def tick(self,t,a,key='PRIVATE_ROUTE',status='live',reason='fix',mode='overworld',context='CTX',valid=True):
        self.now=t
        frame=int(t*1000)
        key=(key,5,123.456,789.123) if key is not None else None
        state=S(gps=S(angle_deg=a,waypoint_index=5) if a is not None else None,gps_target_key=key,actor_proxy_heading=True,camera_heading_pending=False)
        snap=S(frame_id=frame,mode=mode,star_compass=state,player_heading_deg=23.,minimap_confidence=.8,capture_ms=5.,track_ms=6.,window_hwnd=123,viewport_screen_rect=(0,0,1920,1080),active_area_id=77)
        hold=S(status=status,reason=reason,context=(context,key))
        vision=S(frame=frame if valid else frame-1,heading=S(last_sector_measurement=33.,angle=34.),original_gps=S(angle=35.,guard_reason='proxy'))
        self.trace.sample(snap,state,hold,vision,t)
    def finalize(self,t):
        for i in range(1,24):self.tick(t+i*.11,80.)
        self.assertTrue(self.trace.service())
    def test_rate_time_privacy_and_exact_frame(self):
        for i in range(250):self.tick(i*.01,0.)
        self.assertLess(len(self.trace.ring),30)
        self.tick(2.55,80.,valid=False)
        self.finalize(2.55)
        b=next(self.path.glob('*.json')).read_bytes();d=json.loads(b)
        self.assertEqual(d['event'],'same_target_jump')
        self.assertTrue(all(-2.001<=r['t']<=2.001 for r in d['samples']))
        self.assertLessEqual(len(d['samples']),60)
        trigger=next(r for r in d['samples'] if r['t']==0.)
        self.assertIsNone(trigger['raw'])
        for secret in (b'PRIVATE_ROUTE',b'123.456',b'789.123',b'CTX',b'window_hwnd'):
            self.assertNotIn(secret,b)
    def test_context_veto_and_loss(self):
        self.tick(1.,0.)
        self.tick(1.2,180.,context='DIFFERENT')
        self.assertIsNone(self.trace.pending)
        self.tick(1.4,0.,key='B',context='DIFFERENT')
        self.assertIsNone(self.trace.pending)
        self.tick(1.6,0.,key='B',mode='big_map',status='off',reason='scene',context='DIFFERENT')
        self.assertIsNone(self.trace.pending)
        self.tick(2.,0.)
        self.tick(2.2,0.,status='hold',reason='holding_capture')
        self.assertEqual(self.trace.pending['event'],'guidance_hold')
        self.finalize(2.2)
    def test_rotation_and_cooldown(self):
        for k in range(10):
            t=1.+k*25
            self.tick(t,0.);self.tick(t+.2,80.)
            self.finalize(t+.2)
            self.tick(t+3.,0.);self.tick(t+3.2,100.)
            self.assertIsNone(self.trace.pending)
        files=list(self.path.glob('*.json'))
        self.assertEqual(len(files),8)
        self.assertTrue(all(p.stat().st_size<=65536 for p in files))
        self.assertFalse(list(self.path.glob('*.tmp')))
    def test_factory_opt_in_f_only(self):
        for flag,drive,expected in [('0','F:',False),('1','C:',False),('1','F:',True)]:
            with self.subTest(flag=flag,drive=drive),patch.dict(os.environ,{'AP_CAMERA_ANOMALY_TRACE':flag,'AP_DIAGNOSTIC_DRIVE':drive}):
                self.assertEqual(camera_anomaly_from_environment() is not None,expected)
