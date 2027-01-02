"""Opt-in return-marker confidence guard. No GPS/route/progress writes or capture."""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class LaneObservation:
    capture_mono: float
    confidence: float
    frame_id: int
    hwnd: int
    viewport: tuple[int,int,int,int]
    profile: int
    focused: bool


class LaneMarkerGuard:
    MAX_AGE = .25
    MAX_GAP = .25
    MIN_SPAN = .25
    MAX_SPAN = .50
    MIN_SCORE = .54
    MAX_JUMP = 70.

    def __init__(self):
        self.reset()

    def reset(self):
        self.context = None
        self.last_time = None
        self.last_frame = None
        self.last_player = None
        self.inside = None
        self.pending = None
        self.reentry = None
        self.marker = None

    def visible(self, now):
        if self.last_time is None or not 0 <= now-self.last_time <= self.MAX_AGE:
            self.reset()
            return None
        return self.marker

    def observe(self, context, player, distance, crossing, observation, now):
        # Real accepted frame metadata only. Legacy callers remain outside this guard.
        o = observation
        if (not isinstance(o,LaneObservation) or o.focused is not True
                or type(o.frame_id) is not int or o.frame_id<1 or type(o.hwnd) is not int or o.hwnd<1
                or len(o.viewport)!=4 or min(o.viewport[2:])<=0
                or not math.isfinite(o.confidence) or o.confidence<self.MIN_SCORE
                or not math.isfinite(o.capture_mono) or not 0<=now-o.capture_mono<=self.MAX_AGE
                or not math.isfinite(distance) or not all(math.isfinite(x) for x in player)):
            self.reset()
            return None
        key = (*context,o.hwnd,o.viewport,o.profile)
        if key != self.context:
            self.reset()
            self.context=key
        elif self.last_frame is not None and (o.frame_id<=self.last_frame or o.capture_mono<=self.last_time):
            # A duplicate cannot increase evidence or renew freshness.
            if o.frame_id<self.last_frame or o.capture_mono<self.last_time:
                self.reset()
            return self.visible(now)
        if self.last_time is not None and (o.capture_mono-self.last_time>self.MAX_GAP
                                         or math.dist(player,self.last_player)>self.MAX_JUMP):
            self.reset()
            self.context=key
        self.last_time=o.capture_mono
        self.last_frame=o.frame_id
        self.last_player=player
        if distance<=20.:
            self.inside=player
            self.pending=None
            if self.marker is not None:
                if self.reentry is None:
                    self.reentry=o.capture_mono
                elif o.capture_mono-self.reentry>=.10:
                    self.marker=None
                    self.reentry=None
            return self.marker
        self.reentry=None
        if distance<=24.:
            self.pending=None
            return self.marker
        if self.marker is not None or self.inside is None:
            return self.marker
        if self.pending is None:
            boundary=crossing(self.inside,player)
            self.pending=(o.capture_mono,1,boundary)
            return None
        first,count,boundary=self.pending
        span=o.capture_mono-first
        if span>self.MAX_SPAN:
            # Never extend a confirmation window using an old departure.
            self.inside=None
            self.pending=None
            return None
        count=min(count+1,3)
        if count>=3 and span>=self.MIN_SPAN:
            self.marker=(context[0],*boundary)
            self.pending=self.inside=None
        else:
            self.pending=(first,count,boundary)
        return self.marker
