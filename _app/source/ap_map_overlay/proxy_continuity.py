"""Optional visual continuity for guarded-original actor proxy.
No new capture, input, heading measurement or route actions.
"""
import math
from collections import deque

def _delta(a,b):
    return abs((a-b+180.)%360.-180.)

class ProxyContinuity:
    # Last accepted camera anchor, not player arrow. A small actor proxy turn
    # remains usable; large unsupported turns hold the previous display.
    LIMIT_DEG=25.
    RECOVER_SECONDS=.10
    RECOVER_SPREAD=30.
    MAX_SAMPLE_GAP=.35
    PROXY_WINDOW=.25
    UNTRUSTED_JUMP=40.
    def __init__(self):
        self.reset()
    def reset(self):
        self.key=None;self.frame=None;self.anchor=None
        self.holding=False;self.raw_run=None;self.last_at=None
        self.last_heading=None;self.last_trusted=None
        self.proxy_window=deque(maxlen=24)
    def observe(self,key,frame,heading,proxy,trusted,now):
        if key is None or not math.isfinite(now):
            self.reset();return False
        if key!=self.key:
            self.reset();self.key=key
        if frame==self.frame:return self.holding
        if self.last_at is not None and not 0<=now-self.last_at<=self.MAX_SAMPLE_GAP:
            # Short capture interruption does not prove a direction. Keep a
            # same-context hold until accepted camera evidence resumes, but
            # never count samples across the gap as coherent raw evidence.
            self.raw_run=None;self.proxy_window.clear();self.last_heading=None;self.last_trusted=None
        self.frame=frame;self.last_at=now
        valid=heading is not None and math.isfinite(heading)
        prior_heading,prior_trusted=self.last_heading,self.last_trusted
        self.last_heading=heading if valid else None;self.last_trusted=bool(trusted and not proxy)
        while self.proxy_window and now-self.proxy_window[0][0]>self.PROXY_WINDOW:
            self.proxy_window.popleft()
        abrupt_proxy=(proxy and valid and bool(self.proxy_window) and
                     _delta(heading,self.proxy_window[0][1])>=self.UNTRUSTED_JUMP)
        if proxy and valid:self.proxy_window.append((now,heading))
        elif trusted:self.proxy_window.clear()
        if self.holding:
            if trusted and valid and not proxy:
                run=self.raw_run
                if run is None or not 0.<now-run[2]<=self.MAX_SAMPLE_GAP or _delta(heading,run[0])>self.RECOVER_SPREAD:
                    self.raw_run=(heading,now,now,1)
                else:
                    self.raw_run=(run[0],run[1],now,run[3]+1)
                    if run[3]+1>=2 and now-run[1]>=self.RECOVER_SECONDS:
                        self.holding=False;self.anchor=heading;self.raw_run=None
            else:
                self.raw_run=None
            return self.holding
        if trusted and valid and not proxy:
            # Raw correction immediately after a missing/untrusted observation
            # is not a regular raw-to-raw turn; require a short coherent run.
            if prior_trusted is False and prior_heading is not None and _delta(heading,prior_heading)>=self.UNTRUSTED_JUMP:
                self.holding=True;self.raw_run=(heading,now,now,1)
            else:self.anchor=heading
        elif proxy and valid and (abrupt_proxy or (self.anchor is not None and _delta(heading,self.anchor)>=self.LIMIT_DEG)):
            self.holding=True;self.raw_run=None
        return self.holding
