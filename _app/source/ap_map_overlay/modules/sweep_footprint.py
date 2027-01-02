"""Session-only sweep coverage. Map coordinates are native pixels, distances are metres."""
from __future__ import annotations

from collections import deque
from functools import lru_cache
import math
from threading import RLock

import cv2
import numpy as np

from ..feature_modules import is_enabled
from ..scene_policy import MENU_SCENES, SCENE_MAX_AGE
from ..star_compass import CENTER, DISK_SIZE
from ..route_navigation import MAX_GAP, MAX_SPEED, SPEED_SLACK

GRID_M = 10
MARK_SEPARATION_M = 25
MAX_MARKS = 60
MASK_SIZE = 512
# Separate native-map raster; leave the existing big-map and web layers intact.
SWEPT_SIZE = 1024


def active(db) -> bool:
    return bool(getattr(db, "sweep_footprint_enabled", False) and is_enabled("sweep_footprint"))


class _Grid:
    """One byte per 10 m cell, plus a fixed-resolution union mask for native rendering."""
    def __init__(self, projection):
        self.projection = projection
        self.step = GRID_M * projection.scale
        self.cells = np.zeros((math.ceil(projection.scene_height / GRID_M),
                               math.ceil(projection.scene_width / GRID_M)), np.uint8)
        self.count = 0
        self.coverage = np.zeros((MASK_SIZE, MASK_SIZE), np.uint8)
        self.image = None
        self.swept_scale=SWEPT_SIZE/max(projection.width,projection.height)
        self.swept=np.zeros((math.ceil(projection.height*self.swept_scale),
                             math.ceil(projection.width*self.swept_scale)),np.uint8)
        self.swept_image=None

    def add_swept(self,x,y,radius,previous=None):
        # Bounded raster union in a local ROI. No accumulation of opacity,
        # no full-map scan on each frame, no retained per-frame point list.
        factor=self.swept_scale
        r=radius*self.projection.scale*factor
        a=(x*factor,y*factor)
        b=a if previous is None else (previous[0]*factor,previous[1]*factor)
        pad=math.ceil(r)+3
        l=max(0,math.floor(min(a[0],b[0]))-pad);t=max(0,math.floor(min(a[1],b[1]))-pad)
        right=min(self.swept.shape[1],math.ceil(max(a[0],b[0]))+pad+1)
        bottom=min(self.swept.shape[0],math.ceil(max(a[1],b[1]))+pad+1)
        roi=self.swept[t:bottom,l:right]
        if not roi.size:return False
        before=cv2.countNonZero(roi)
        if before==roi.size:return False
        def point(p):return round((p[0]-l)*16),round((p[1]-t)*16)
        aa,bb=point(a),point(b)
        # Filled segment with round endpoint disks = capsule. Coordinates
        # retain subpixel precision; raster coverage is display-only.
        if aa!=bb:
            dx,dy=a[0]-b[0],a[1]-b[1];length=math.hypot(dx,dy)
            if length:
                ox,oy=-dy*r/length,dx*r/length
                corners=np.array([point((a[0]+ox,a[1]+oy)),point((a[0]-ox,a[1]-oy)),
                                  point((b[0]-ox,b[1]-oy)),point((b[0]+ox,b[1]+oy))],np.int32)
                cv2.fillConvexPoly(roi,corners,255,shift=4)
        rr=max(1,round(r*16))
        cv2.circle(roi,aa,rr,255,-1,shift=4)
        if aa!=bb:cv2.circle(roi,bb,rr,255,-1,shift=4)
        if cv2.countNonZero(roi)==before:return False
        self.swept_image=None
        return True

    def swept_fog(self):
        if self.swept_image is None:
            from PyQt6.QtGui import QImage,qRgba
            h,w=self.swept.shape
            indexed=QImage(self.swept.data,w,h,w,QImage.Format.Format_Indexed8)
            indexed.setColorTable([qRgba(150,150,150,round(i*.40)) for i in range(256)])
            self.swept_image=indexed.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        return self.swept_image

    def add(self, x, y, radius):
        i, j = int(x / self.step), int(y / self.step)
        if not (0 <= j < self.cells.shape[0] and 0 <= i < self.cells.shape[1]):
            return False
        if self.cells[j, i] >= radius:
            return False
        if not self.cells[j, i]:
            self.count += 1
        self.cells[j, i] = radius
        sy, sx = (MASK_SIZE / n for n in self.cells.shape)
        center = round((i + .5) * sx - .5), round((j + .5) * sy - .5)
        axes = round(radius / GRID_M * sx), round(radius / GRID_M * sy)
        cv2.ellipse(self.coverage, center, axes, 0, 0, 360, 255, -1)
        self.image = None
        return True

    def points(self, cells):
        ys, xs = np.nonzero(cells)
        return [{"npx": round((x + .5) * self.step, 3), "npy": round((y + .5) * self.step, 3),
                 "radius_m": int(cells[y, x])} for y, x in zip(ys.tolist(), xs.tolist())]

    def fog(self):
        if self.image is None:
            from PyQt6.QtGui import QImage, qRgba
            alpha = cv2.GaussianBlur(self.coverage, (5, 5), 1.1)
            indexed = QImage(alpha.data, MASK_SIZE, MASK_SIZE, MASK_SIZE, QImage.Format.Format_Indexed8)
            indexed.setColorTable([qRgba(54, 223, 186, round(i * .21)) for i in range(256)])
            self.image = indexed.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        return self.image


class SweepFootprintTracker:
    """A single account's trip. Only confirmed frames mutate it, never live polling."""
    def __init__(self, areas):
        self._areas = areas
        self._lock = RLock()
        self._grids: dict[int, _Grid] = {}
        self._marks = deque(maxlen=MAX_MARKS)
        self._last_detection = None
        self._sweep_anchor = None
        self._version = 0
        self._swept_version = 0

    @property
    def version(self):
        with self._lock:
            return self._version

    @property
    def swept_version(self):
        with self._lock:return self._swept_version

    def record(self, area_id, npx, npy, radius_m=50.0):
        return self._record(area_id,npx,npy,radius_m)

    def _record(self, area_id, npx, npy, radius_m, previous=None, exact=False):
        area = self._areas.get(area_id)
        if not is_enabled("sweep_footprint") or not area or radius_m not in (50, 100):
            return False
        proj = area.projection
        if not (0 <= npx < proj.width and 0 <= npy < proj.height):
            return False
        with self._lock:
            self._discard_changed_projection(area_id)
            if area_id not in self._grids:
                self._grids[area_id] = _Grid(proj)
            grid=self._grids[area_id]
            changed=grid.add(npx,npy,radius_m)
            # Preserve the legacy public record() grid deduplication contract.
            # The actual observation path uses exact centres even within a cell.
            swept=grid.add_swept(npx,npy,radius_m,previous) if changed or exact else False
            if changed:self._version+=1
            if swept:self._swept_version+=1
            return changed or swept

    def _discard_changed_projection(self, area_id):
        grid = self._grids.get(area_id)
        area = self._areas.get(area_id)
        if grid is not None and (area is None or grid.projection != area.projection):
            self.clear(area_id)

    def record_kibo(self, area_id, npx, npy, ts):
        area = self._areas.get(area_id)
        if not is_enabled("sweep_footprint") or not area or not math.isfinite(ts):
            return False
        proj = area.projection
        if not (0 <= npx < proj.width and 0 <= npy < proj.height):
            return False
        with self._lock:
            self._discard_changed_projection(area_id)
            if any(aid == area_id and math.hypot(x - npx, y - npy) <= MARK_SEPARATION_M * proj.scale
                   for aid, x, y, _ in self._marks):
                return False
            self._marks.append((area_id, npx, npy, ts))
            self._version += 1
            return True

    def break_sweep(self):
        with self._lock:self._sweep_anchor=None

    def observe(self, snap, radius_m, radar, now):
        stamp = getattr(snap, "capture_mono", 0.)
        if not (snap.mode == "overworld" and snap.player_known and getattr(snap, "window_found", False)
                and math.isfinite(snap.minimap_confidence) and snap.minimap_confidence >= .45
                and math.isfinite(stamp) and stamp > 0 and 0 <= now-stamp <= SCENE_MAX_AGE
                and getattr(snap, "scene_evidence", None) not in MENU_SCENES):
            self.break_sweep()
            return
        aid = snap.active_area_id
        with self._lock:
            area=self._areas.get(aid)
            x,y=snap.player_npx,snap.player_npy
            if (not is_enabled("sweep_footprint") or area is None or radius_m not in (50,100)
                    or not (0<=x<area.projection.width and 0<=y<area.projection.height)):
                self._sweep_anchor=None
                return
            proj=area.projection
            self._discard_changed_projection(aid)
            context=(aid,proj,getattr(snap,"window_hwnd",0),radius_m,
                     getattr(snap,"capture_method",None),getattr(snap,"viewport_screen_rect",None))
            frame=getattr(snap,"frame_id",None)
            prior=self._sweep_anchor
            previous=None
            if prior is not None and prior[0]==context:
                _,old_stamp,px,py,old_frame=prior
                dt=stamp-old_stamp
                consecutive=(frame is None and old_frame is None) or (type(frame) is int and type(old_frame) is int and frame==old_frame+1)
                if consecutive and 0<dt<=MAX_GAP and math.hypot(x-px,y-py)<=proj.scale*(MAX_SPEED*dt+SPEED_SLACK):
                    previous=(px,py)
            # No bridge on old/duplicate timestamps, radius/area/context changes,
            # invalid observations, gaps, or implausible position jumps.
            self._record(aid,x,y,radius_m,previous,exact=True)
            self._sweep_anchor=(context,stamp,x,y,frame) if prior is None or stamp>prior[1] else None
            if (radar is None or radar.position is None or radar.last_hit != now
                    or radar.acquired_frame == self._last_detection or snap.mm_1080_px_per_native <= 0):
                return
            # Radar samples a 246 px resampling of a north-up, 184 logical-pixel disc.
            factor = 184 / DISK_SIZE / snap.mm_1080_px_per_native * radar.config.distance_multiplier
            x, y = radar.position
            self.record_kibo(aid, snap.player_npx + (x - CENTER) * factor,
                             snap.player_npy + (y - CENTER) * factor, snap.timestamp)
            self._last_detection = radar.acquired_frame

    def clear(self, area_id=None):
        with self._lock:
            if self._sweep_anchor is not None and (area_id is None or self._sweep_anchor[0][0]==area_id):self._sweep_anchor=None
            if area_id is None:
                self._grids.clear()
                self._marks.clear()
            else:
                self._grids.pop(area_id, None)
                self._marks = deque((m for m in self._marks if m[0] != area_id), maxlen=MAX_MARKS)
            self._version += 1
            self._swept_version += 1

    def summary(self, area_id):
        with self._lock:
            self._discard_changed_projection(area_id)
            grid = self._grids.get(area_id)
            return {"footprint_version": self._version, "footprint_cells": grid.count if grid else 0,
                    "footprint_kibo_count": sum(mark[0] == area_id for mark in self._marks)}

    def snapshot(self, area_id):
        # Copy one byte per grid cell, then build the much larger web response
        # outside the capture/render lock. The marks and grid share one version.
        with self._lock:
            self._discard_changed_projection(area_id)
            grid = self._grids.get(area_id)
            cells = grid.cells.copy() if grid else None
            version = self._version
            marks = [{"npx": x, "npy": y, "ts": ts} for aid, x, y, ts in self._marks if aid == area_id]
        return {"area_id": area_id, "footprint_version": version,
                "cells": grid.points(cells) if grid else [], "marks": marks}

    def swept_layer(self,area_id):
        with self._lock:
            self._discard_changed_projection(area_id)
            grid=self._grids.get(area_id)
            return grid.swept_fog() if grid is not None else None

    def layer(self, area_id):
        with self._lock:
            self._discard_changed_projection(area_id)
            grid = self._grids.get(area_id)
            return (grid.fog() if grid else None,
                    tuple((x, y) for aid, x, y, _ in self._marks if aid == area_id))


@lru_cache(maxsize=12)
def _diamond(r):
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

    image = QImage(2*r, 2*r, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(r, r)
    for fraction, fill, stroke in ((.86, "#302737", "#FFE498"), (.54, "#FFBF42", "#FFF0AB")):
        d = r * fraction
        painter.setBrush(QColor(fill))
        painter.setPen(QPen(QColor(stroke), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolygon(QPolygonF([QPointF(0, -d), QPointF(d, 0), QPointF(0, d), QPointF(-d, 0)]))
    painter.end()
    return image


def map_layer(db, aid, left, top, zoom, right, height, ui_scale):
    """One merged texture below map content. Markers draw above the ordinary POIs."""
    if not active(db) or not (db.overlay_enabled and db.overlay_bigmap_enabled):
        return None, ()
    proj = db.areas[aid].projection
    image, points = db.footprint_tracker.layer(aid)
    fog = (image, -left * zoom, -top * zoom, proj.width * zoom, proj.height * zoom) if image else None
    r = round(12 * ui_scale)
    markers = []
    for x, y in points:
        sx, sy = (x - left) * zoom, (y - top) * zoom
        if -r < sx < right + r and -r < sy < height + r:
            markers.append((_diamond(r), sx - r, sy - r))
    return fog, markers
