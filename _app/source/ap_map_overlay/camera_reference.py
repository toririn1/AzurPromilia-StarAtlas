"""Opt-in diagnostic-only registered map prediction. Not a camera detector."""
from __future__ import annotations
import math
import cv2
import numpy as np

DISK_SIZE = 246


def predicted_reference_disk(atlas, *, native_center, ratio, match_scale,
                             match_geom, disk_geom, source_size):
    """Map each normalized disk pixel into the existing 137 matcher reference.

    match_geom uses the raw chevron geometry that produced the match. disk_geom
    uses the rounded snapshot geometry passed into _extract_minimap_full_246.
    Only a complete source crop and in-bounds reference are admitted.
    """
    if (not isinstance(atlas,np.ndarray) or atlas.dtype!=np.uint8 or
            atlas.ndim!=3 or atlas.shape[2]!=3):
        return None,"no_reference_atlas"
    try:
        nx,ny=map(float,native_center)
        ratio=float(ratio)
        sc=float(match_scale)
        mx,my,mu=map(float,match_geom)
        dx,dy,du=map(float,disk_geom)
        w,h=map(int,source_size)
    except (TypeError,ValueError,OverflowError):
        return None,"invalid_geometry"
    if (not all(map(math.isfinite,(nx,ny,ratio,sc,mx,my,mu,dx,dy,du)))
            or min(ratio,sc,mu,du)<=0 or min(w,h)<=0):
        return None,"invalid_geometry"

    # Exact cropping conventions of _extract_minimap_137 and
    # _extract_minimap_full_246 (round, then slice; OpenCV pixel centers).
    qx0,qx1=max(0,round(mx-68.5*mu)),min(w,round(mx+68.5*mu))
    qy0,qy1=max(0,round(my-68.5*mu)),min(h,round(my+68.5*mu))
    x0,x1=round(dx-92.*du),round(dx+92.*du)
    y0,y1=round(dy-92.*du),round(dy+92.*du)
    if (not (0<=x0<x1<=w and 0<=y0<y1<=h) or min(x1-x0,y1-y0)<60
            or min(qx1-qx0,qy1-qy0)<40):
        return None,"incomplete_source_crop"
    # 137 query grid spans -68 .. +68. Local matcher is north-up and
    # stores scale in atlas pixels per query pixel. No second search.
    centers=np.arange(DISK_SIZE,dtype=np.float32)+.5
    u=(x0-qx0+centers*(x1-x0)/DISK_SIZE)*137./(qx1-qx0)-.5
    v=(y0-qy0+centers*(y1-y0)/DISK_SIZE)*137./(qy1-qy0)-.5
    ax=nx*ratio-.5+(u-68.)*sc
    ay=ny*ratio-.5+(v-68.)*sc
    if (float(ax.min())<0 or float(ax.max())>atlas.shape[1]-1
            or float(ay.min())<0 or float(ay.max())>atlas.shape[0]-1):
        return None,"reference_out_of_bounds"
    map_x,map_y=np.meshgrid(ax.astype(np.float32),ay.astype(np.float32))
    return cv2.remap(atlas,map_x,map_y,cv2.INTER_LINEAR),"registered"
