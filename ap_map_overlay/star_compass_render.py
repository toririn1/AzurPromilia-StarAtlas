"""Small premultiplied sprites shared by the Qt painter and D3D11 atlas."""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import logging
import math
import os
from typing import Iterator

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen

from .font_ko import ko_font
from .star_compass import CompassTarget, ICON_PATH, StarCompassState, relative_bearing

MINT, GOLD, VIOLET = "#33E8C4", "#FFD86B", "#A88BFF"
COMPASS_FRAME_S = 1 / 165


class _StarCompassSmoother:
    """Render-clock interpolation. Vision owns confirmation, loss and the sound edge."""
    def __init__(self):
        self.state = self.goal = StarCompassState()
        self.moving = False
        self.last_time = None
        self.context = None
        self.last_player = None
        self.gps_target_key = None
        self.recovery_slew = os.environ.get("AP_GPS_REACQUIRE_SLEW") == "1"
        self.recovering = False
        self.proxy_recovering=False
        self.proxy_slew = os.environ.get("AP_GPS_PROXY_SLEW") == "1"
        self.proxy_grace_until = self.proxy_grace_after = 0.
        self.proxy_release_slew = False
        self.proxy_turn_limited = False

    def _reset_proxy_slew(self):
        self.proxy_grace_until = self.proxy_grace_after = 0.
        self.proxy_release_slew = False
        self.proxy_turn_limited = False

    def sample(self, snap, db, now):
        if snap.mode != "overworld" or not snap.player_known or (not snap.star_compass.active and not snap.star_compass.camera_heading_pending):
            return self.update(StarCompassState(), now)
        context = (snap.window_hwnd, snap.active_area_id, snap.viewport_screen_rect[2:],
                   db.profile_revision, db.compass_revision)
        pos = (snap.player_wx, snap.player_wz)
        # Existing tracker treats long-range >70m discontinuities as teleport
        # candidates. Never carry a frozen arrow across one.
        jumped = self.last_player is not None and math.dist(pos, self.last_player) > 70
        if self.context != context or jumped:
            self.update(StarCompassState(), now)
            self.context = context
        self.last_player = pos
        return self.update(snap.star_compass, now)

    def update(self, target: StarCompassState, now: float) -> StarCompassState:
        dt = 0.0 if self.last_time is None else max(0., now - self.last_time)
        self.last_time = now
        if not target.active and not target.camera_heading_pending:
            self.state = self.goal = StarCompassState()
            self.moving = False
            self.context = None
            self.last_player = None
            self.gps_target_key = None
            self.recovering = False
            self.proxy_recovering=False
            self._reset_proxy_slew()
            return self.state
        same_target = target.gps_target_key is not None and target.gps_target_key == self.gps_target_key
        if target.gps_target_key != self.gps_target_key:
            self.state = replace(self.state, gps=None)
            self.recovering = False
            self.proxy_recovering=False
            self._reset_proxy_slew()
        self.gps_target_key = target.gps_target_key
        gps = target.gps
        proxy_grace = False
        if self.proxy_slew and same_target and self.state.gps is not None and gps is not None and not target.camera_heading_pending:
            # The tracker already waits at least .12s for a lost cone. Add
            # at most .08s on a source switch, never an indefinite freeze.
            jump = abs(relative_bearing(gps.angle_deg, self.state.gps.angle_deg))
            if target.actor_proxy_heading:
                if not self.goal.actor_proxy_heading and jump > 25. and now >= self.proxy_grace_after:
                    self.proxy_grace_until = now + .08
                    self.proxy_grace_after = now + .5
                self.proxy_release_slew = False
                proxy_grace = now < self.proxy_grace_until
            else:
                self.proxy_grace_until = 0.
                if self.goal.actor_proxy_heading and jump > 25.:
                    self.proxy_release_slew = True
                if jump <= 8.:
                    self.proxy_release_slew = False
        elif not same_target or gps is None or target.camera_heading_pending:
            self._reset_proxy_slew()
        if self.proxy_slew and gps is not None and target.actor_proxy_heading:
            # Indicate estimated direction, without hiding usable guidance.
            gps = replace(gps, opacity=gps.opacity*.82)
        proxy_release=same_target and self.goal.proxy_hold_pending and not target.camera_heading_pending
        if ((self.recovery_slew or proxy_release) and same_target and self.goal.camera_heading_pending
                and not target.camera_heading_pending and self.state.gps is not None
                and gps is not None
                and abs(relative_bearing(gps.angle_deg, self.state.gps.angle_deg)) >= 35.):
            self.recovering = True
            self.proxy_recovering=proxy_release
        if target.camera_heading_pending or gps is None:
            self.recovering = False
            self.proxy_recovering=False
        if target.camera_heading_pending:
            # Freeze precisely the last displayed screen-relative angle and
            # distance, not the last world heading with a new player position.
            gps = self.state.gps if same_target and (not target.direct_gps or gps is not None) else None
            self.state = replace(self.state, gps=gps)
        goal = StarCompassState(True, gps, target.kibo if target.active and target.radar_locked else None,
                                radar_locked=target.active and target.radar_locked,
                                camera_heading_pending=target.camera_heading_pending,
                                gps_target_key=target.gps_target_key, experimental_heading=target.experimental_heading, actor_proxy_heading=target.actor_proxy_heading,
                                proxy_hold_pending=target.proxy_hold_pending)
        if goal == self.goal and not self.moving and not proxy_grace:
            return self.state
        if goal != self.goal and not self.moving:
            # A stationary window can have been asleep for seconds. A newly
            # arrived measurement starts its transition at this instant.
            dt = 0.
        weight = -math.expm1(-dt / .045)

        def follow(current, wanted, fade, recover=False, limit_proxy=False, hold_angle=False):
            if wanted is None:
                if current is None or not fade:
                    return None
                alpha = current.opacity - dt / .35
                return (CompassTarget(current.angle_deg, current.distance_m, current.label, alpha,
                                      current.waypoint_index)
                        if alpha > 0 else None)
            if current is None:
                current = CompassTarget(wanted.angle_deg, wanted.distance_m, wanted.label,
                                        0. if fade else wanted.opacity, wanted.waypoint_index)
            da = relative_bearing(wanted.angle_deg, current.angle_deg)
            dd = wanted.distance_m - current.distance_m
            angle = wanted.angle_deg if abs(da) <= .08 else relative_bearing(current.angle_deg + da * weight, 0.)
            if recover and abs(da) > .08:
                # Only after a same-target uncertainty interval. Limit catch-up
                # to 360?/s and clamp elapsed time after a delayed render frame.
                rate=240. if self.proxy_recovering else 360.
                step = min(abs(da * weight), rate * min(dt, .05))
                angle = relative_bearing(current.angle_deg + math.copysign(step, da), 0.)
            if hold_angle:
                angle = current.angle_deg
            elif limit_proxy and abs(da) > .08:
                step = min(abs(da * weight), 240. * min(dt, .05))
                angle = relative_bearing(current.angle_deg + math.copysign(step, da), 0.)
            distance = wanted.distance_m if abs(dd) <= .04 else current.distance_m + dd * weight
            alpha = wanted.opacity
            if fade:
                alpha = min(current.opacity + dt / .18, max(current.opacity - dt / .35, alpha))
            return CompassTarget(angle, distance, wanted.label, alpha, wanted.waypoint_index)

        uncertain_turn = self.proxy_slew and (target.actor_proxy_heading or self.proxy_release_slew)
        if uncertain_turn and self.state.gps is not None and goal.gps is not None:
            error = abs(relative_bearing(goal.gps.angle_deg, self.state.gps.angle_deg))
            # Start only on a large correction, then finish it smoothly. Do
            # not accelerate abruptly when crossing the entry threshold.
            if error > 25.:
                self.proxy_turn_limited = True
            elif error <= 8.:
                self.proxy_turn_limited = False
        else:
            self.proxy_turn_limited = False
        if target.direct_gps:
            gps = goal.gps
        else:
            gps = follow(self.state.gps, goal.gps, False, self.recovering,
                         limit_proxy=self.proxy_turn_limited, hold_angle=proxy_grace)
        if self.recovering and (gps is None or goal.gps is None
                or abs(relative_bearing(goal.gps.angle_deg, gps.angle_deg)) <= 8.):
            self.recovering = False
            self.proxy_recovering=False
        kibo = follow(self.state.kibo, goal.kibo, True) if goal.radar_locked else None
        self.state = replace(goal, gps=gps, kibo=kibo)
        self.goal, self.moving = goal, self.state != goal or proxy_grace
        return self.state


def _canvas(width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


def _tint(color: str, alpha: int) -> QColor:
    result = QColor(color)
    result.setAlpha(alpha)
    return result


@lru_cache(maxsize=32)
def _arc(radius: int, font_px: int, special: bool) -> QImage:
    unit = font_px / 17
    half_width = radius * math.sin(math.radians(12))
    half_height = max(10 * unit, radius * (1 - math.cos(math.radians(12))) + 4 * unit)
    image = _canvas(2 * math.ceil(half_width + 4 * unit), 2 * math.ceil(half_height + 2 * unit))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(image.width()/2, image.height()/2)
    circle = QRectF(-radius, 0, 2 * radius, 2 * radius)
    arc = QPainterPath()
    arc.arcMoveTo(circle, 102)
    arc.arcTo(circle, 102, -24)
    first, last = (GOLD, VIOLET) if special else (MINT, MINT)
    for pen_width, alpha in ((4.4, 42), (1.65, 242)):
        tint = QLinearGradient(-half_width, 0, half_width, 0)
        for stop, color, weight in ((0, first, 0), (.24, first, .52), (.48, first, 1),
                                    (.67, last, .9), (.85, last, .37), (1, last, 0)):
            tint.setColorAt(stop, _tint(color, round(alpha * weight)))
        painter.setPen(QPen(tint, pen_width * unit, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(arc)
    tip = QPainterPath()
    tip.moveTo(0, -9.2 * unit)
    tip.lineTo(8.1 * unit, 6.3 * unit)
    tip.lineTo(0, 3.1 * unit)
    tip.lineTo(-8.1 * unit, 6.3 * unit)
    tip.closeSubpath()
    painter.setPen(QPen(QColor(15, 22, 32, 215), 1.8 * unit, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(QColor(first))
    painter.drawPath(tip)
    painter.end()
    return image


@lru_cache(maxsize=256)
def _glyph(char: str, font_px: int, special: bool) -> tuple[QImage, float]:
    font = ko_font()
    font.setPixelSize(font_px)
    font.setWeight(QFont.Weight.DemiBold)
    metrics = QFontMetricsF(font)
    pad = math.ceil(font_px * .22)
    advance = metrics.horizontalAdvance(char)
    image = _canvas(math.ceil(advance) + 2 * pad, math.ceil(metrics.height()) + 2 * pad)
    path = QPainterPath()
    path.addText(pad, pad + metrics.ascent(), font, char)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(12, 21, 30, 140), font_px * .22, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.strokePath(path, painter.pen())
    painter.fillPath(path, QColor("#FFF2C2" if special else "#D9FFF5"))
    painter.end()
    return image, advance


# One static, bounded label instead of a potentially stale numeric distance.
CAMERA_PENDING_TEXT = "이전 방향 · 미니맵 확인"


@lru_cache(maxsize=8)
def _pending_label(font_px: int) -> QImage:
    # Reuse the existing outlined glyph design but bake the fixed Korean
    # warning into one sprite (no changing text or per-frame font work).
    glyphs = [_glyph(c, font_px, False) for c in CAMERA_PENDING_TEXT]
    pad = math.ceil(font_px * .22)
    width = math.ceil(sum(advance for _, advance in glyphs) + 2*pad)
    height = max(img.height() for img, _ in glyphs)
    image = _canvas(width, height)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    cursor = float(pad)
    for img, advance in glyphs:
        painter.drawImage(QPointF(cursor + advance/2 - img.width()/2,
                                  (height-img.height())/2), img)
        cursor += advance
    painter.end()
    return image


@lru_cache(maxsize=1)
def _icon_source(path) -> QImage:
    try:
        source = QImage.fromData(path.read_bytes(), "PNG")
        if not source.isNull() and source.hasAlphaChannel() and any(
                source.pixelColor(x, y).alpha() for y in range(source.height()) for x in range(source.width())):
            return source.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    except OSError:
        pass
    logging.getLogger(__name__).error("无法读取奇波图标 %s，已绘制备用徽标", path)
    image = _canvas(32, 36)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    outline = QPainterPath()
    outline.moveTo(3, 5)
    outline.lineTo(13, 11)
    outline.quadTo(16, 9, 19, 11)
    outline.lineTo(29, 5)
    outline.quadTo(33, 32, 16, 32)
    outline.quadTo(0, 32, 3, 5)
    painter.setPen(QPen(QColor(GOLD), 2))
    painter.setBrush(QColor(VIOLET))
    painter.drawPath(outline)
    painter.end()
    return image


@lru_cache(maxsize=12)
def _icon(height: int) -> QImage:
    return _icon_source(ICON_PATH).scaledToHeight(max(1, height), Qt.TransformationMode.SmoothTransformation)


@dataclass(frozen=True, slots=True)
class CompassSprite:
    image: QImage
    cx: float
    cy: float
    rotation: float
    opacity: float


def compass_sprites(state: StarCompassState, width: float, height: float,
                    radius_scale: float = 1., offset_y: int = 0) -> Iterator[CompassSprite]:
    if state.is_empty or min(width, height) <= 0:
        return
    base_radius = round(min(width, height) * .16 * radius_scale)
    font_px = max(13, min(30, round(min(width, height) * 18 / 1080)))
    unit = font_px / 17
    near = state.gps and state.kibo and abs(relative_bearing(state.gps.angle_deg, state.kibo.angle_deg)) < 24
    for special, target in ((False, state.gps), (True, state.kibo)):
        if target is None or target.opacity <= 0:
            continue
        radius = base_radius
        if near:
            radius += round((34 if special else -20) * unit)
        angle = math.radians(target.angle_deg)
        ux, uy = math.sin(angle), -math.cos(angle)
        ax, ay = width/2 + radius * ux, height/2 + offset_y + radius * uy
        arc = _arc(radius, font_px, special)
        yield CompassSprite(arc, ax, ay, target.angle_deg, target.opacity)
        offset = (44 if special else 27) * unit
        lx, ly = ax + ux * offset, ay + uy * offset
        if special:
            icon = _icon(round(37 * unit))
            yield CompassSprite(icon, lx, ly - 9 * unit, 0, target.opacity)
            ly += 16 * unit
        if not special and state.camera_heading_pending:
            # A frozen arrow is an old screen-relative direction, not live
            # navigation. Keep its position/opacity; don't print stale meters.
            image = _pending_label(font_px)
            # The warning is wider than a distance. Project its half-size
            # along the ray so the label cannot cover the unchanged arrow.
            extent = (abs(ux)*image.width() + abs(uy)*image.height())/2
            gap = max(offset, extent + arc.height()/2 + 4*unit)
            yield CompassSprite(image, ax + ux*gap, ay + uy*gap, 0, target.opacity)
            continue
        text = f"{target.distance_m:.0f}m"
        if not special and target.waypoint_index is not None and target.waypoint_index > 0:
            text = f"#{target.waypoint_index} {text}"
        glyphs = [_glyph(c, font_px, special) for c in text]
        cursor = lx - sum(advance for _, advance in glyphs) / 2
        for img, advance in glyphs:
            yield CompassSprite(img, cursor + advance/2, ly, 0, target.opacity)
            cursor += advance


def paint_star_compass(painter: QPainter, state: StarCompassState, width: float, height: float,
                       radius_scale: float = 1., offset_y: int = 0):
    for sprite in compass_sprites(state, width, height, radius_scale, offset_y):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(sprite.opacity)
        painter.translate(sprite.cx, sprite.cy)
        painter.rotate(sprite.rotation)
        painter.drawImage(QPointF(-sprite.image.width()/2, -sprite.image.height()/2), sprite.image)
        painter.restore()
