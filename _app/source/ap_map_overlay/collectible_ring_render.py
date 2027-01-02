"""Shared, cached collection arc for D3D and Qt, with real sprite collision bounds."""
from dataclasses import dataclass
from functools import lru_cache
import math
from PyQt6.QtCore import QRectF, QPointF, Qt
from PyQt6.QtGui import QImage,QPainter,QPainterPath,QPen,QColor,QFont,QFontMetricsF
from .font_ko import ko_font
from .collectible_compass import marker_layout

def canvas(w,h):
    image=QImage(max(1,w),max(1,h),QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent);return image

@lru_cache(maxsize=64)
def arc_image(radius,font,map_only):
    unit=font/17.
    half=math.ceil(radius*math.sin(math.radians(15))+10*unit)
    depth=math.ceil(max(12*unit,radius*(1-math.cos(math.radians(15)))+8*unit))
    img=canvas(2*half,2*depth)
    p=QPainter(img);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(half,depth)
    circle=QRectF(-radius,0,2*radius,2*radius)
    path=QPainterPath();path.arcMoveTo(circle,105);path.arcTo(circle,105,-30)
    p.setPen(QPen(QColor("#101820"),7*unit,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap));p.drawPath(path)
    color=QColor("#C8E8FF" if map_only else "#FFCF75")
    pen=QPen(color,3.8*unit,Qt.PenStyle.DashLine if map_only else Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap)
    if map_only:pen.setDashPattern([1.8,1.3])
    p.setPen(pen);p.drawPath(path)
    # Hollow diamond for a map estimate, filled triangle for observation.
    tip=QPainterPath();tip.moveTo(0,-8*unit)
    tip.lineTo(6*unit,0 if map_only else 5*unit)
    tip.lineTo(0,7*unit if map_only else 2*unit)
    tip.lineTo(-6*unit,0 if map_only else 5*unit);tip.closeSubpath()
    p.setPen(QPen(color,1.8*unit));p.setBrush(QColor("#101820") if map_only else color);p.drawPath(tip)
    p.end();return img

@lru_cache(maxsize=256)
def label_image(text,font,map_only):
    f=ko_font();f.setPixelSize(font);f.setWeight(QFont.Weight.DemiBold)
    m=QFontMetricsF(f);pad=max(6,round(font*.45));h=math.ceil(m.height()+pad)
    img=canvas(math.ceil(m.horizontalAdvance(text))+2*pad,h)
    p=QPainter(img);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setFont(f)
    ink=QColor("#D6EEFF" if map_only else "#FFE1A1")
    p.setPen(QPen(ink,1.2));p.setBrush(QColor(13,21,31,238))
    p.drawRoundedRect(QRectF(1,1,img.width()-2,h-2),5,5)
    p.setPen(ink);p.drawText(QRectF(0,0,img.width(),h),Qt.AlignmentFlag.AlignCenter,text)
    p.end();return img

@dataclass(frozen=True)
class RingVisual:
    arc:QImage
    ax:float
    ay:float
    rotation:float
    icon_x:float
    icon_y:float
    icon_radius:int
    label:QImage
    lx:float
    ly:float
    arc_key:tuple
    label_key:tuple

def _bounds(x,y,w,h,rotation=0):
    a=math.radians(rotation);c,s=abs(math.cos(a)),abs(math.sin(a))
    hw=(w*c+h*s)/2;hh=(w*s+h*c)/2
    return (x-hw,y-hh,x+hw,y+hh)

def _intersect(a,b,pad=4):
    return a[0]<b[2]+pad and a[2]>b[0]-pad and a[1]<b[3]+pad and a[3]>b[1]-pad

def ring_visual(marker,state,w,h,radius_scale=1.,offset_y=0,*,priority_sprites=()):
    geom=marker_layout(marker,state,w,h,radius_scale,offset_y)
    if geom is None:return None
    cx,cy,_,_,ir,font=geom
    a=math.radians(marker.angle_deg);ux,uy=math.sin(a),-math.cos(a)
    center=(w/2,h/2+offset_y);unit=font/17
    base=math.hypot(cx-center[0],cy-center[1])
    label_font=max(14,font)
    label=label_image(marker.label,label_font,marker.map_only)
    priority=[_bounds(s.cx,s.cy,s.image.width(),s.image.height(),s.rotation) for s in priority_sprites if s.opacity>0]
    # Keep icon and upright label outward of the character-centred arc.
    # No clamping labels onto another marker. Suppress rather than cover GPS/radar.
    for extra in (0,30,60):
        r=round(base+extra*unit)
        arc=arc_image(r,font,marker.map_only)
        ax,ay=center[0]+ux*r,center[1]+uy*r
        # Arc centerline and outline; actual image includes transparent padding.
        icon_dist=r+ir+10*unit
        ix,iy=center[0]+ux*icon_dist,center[1]+uy*icon_dist
        extent=(abs(ux)*label.width()+abs(uy)*label.height())/2
        ld=icon_dist+ir+extent+5*unit
        lx,ly=center[0]+ux*ld,center[1]+uy*ld
        boxes=(_bounds(ax,ay,arc.width(),arc.height(),marker.angle_deg),
               _bounds(ix,iy,2*(ir+max(7,math.ceil(ir*.48))+math.ceil(ir*.30)+3),2*(ir+max(7,math.ceil(ir*.48))+math.ceil(ir*.30)+3)),
               _bounds(lx,ly,label.width(),label.height()))
        if any(b[0]<4 or b[1]<4 or b[2]>w-4 or b[3]>h-4 for b in boxes):continue
        if any(_intersect(b,c) for b in boxes for c in priority):continue
        return RingVisual(arc,ax,ay,marker.angle_deg,ix,iy,ir,label,lx,ly,
                          (r,font,marker.map_only),(marker.label,label_font,marker.map_only))
    return None

def paint_ring(p,visual,pixmap=None):
    p.save();p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform);p.setOpacity(.96)
    p.save();p.translate(visual.ax,visual.ay);p.rotate(visual.rotation)
    p.drawImage(QPointF(-visual.arc.width()/2,-visual.arc.height()/2),visual.arc);p.restore()
    r=visual.icon_radius
    rect=QRectF(visual.icon_x-r,visual.icon_y-r,2*r,2*r)
    if pixmap is not None and not pixmap.isNull():
        p.drawPixmap(rect,pixmap,QRectF(pixmap.rect()))
    else:
        p.setPen(QPen(QColor("#D6EEFF"),2));p.setBrush(QColor("#101820"));p.drawEllipse(rect)
    p.drawImage(QPointF(visual.lx-visual.label.width()/2,visual.ly-visual.label.height()/2),visual.label)
    p.restore()
