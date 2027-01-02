"""Explicit local guidance export, never exports GPS store/backup or progress."""
from pathlib import Path
import hashlib
import json
import re
import stat

from . import route_catalog as rc
from .exact_route_import import _affine_matches, MAX_ACTIVE_VERTICES
from .gps_router import native_point_in_bounds,manual_warp_waypoint
from .manual_warp_route import has_manual_warp_metadata,validate_manual_warp_payload

def _selected(snapshot,route_id):
    if snapshot.route_id==route_id and snapshot.waypoints:
        return snapshot.as_saved()
    for saved in snapshot.saved_routes:
        if saved.route_id==route_id:
            return saved
    raise ValueError("\uc120\ud0dd\ud55c \uc548\ub0b4 \uacbd\ub85c\uac00 \uc5c6\uc2b5\ub2c8\ub2e4.")

def _regular(path):
    info=path.lstat()
    if path.is_symlink() or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
        raise ValueError("\uc6d0\ubcf8 \ud30c\uc77c \uacbd\ub85c\uac00 \uc548\uc804\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4.")
    return info

def _receipt_payload(gps,rid):
    if not re.fullmatch(r"catalog_[0-9a-f]{32}",rid) or gps._path is None:
        raise ValueError("\uc6d0\ubcf8 \uacbd\ub85c \uae30\ub85d\uc774 \uc5c6\uc2b5\ub2c8\ub2e4.")
    directory=Path(gps._path).parent/"catalog_imports"
    _regular(directory)
    path=directory/(rid+".receipt.json")
    if not stat.S_ISREG(_regular(path).st_mode):raise ValueError("invalid receipt")
    cap=2*rc.MAX_BYTES+65536
    with path.open("rb") as f:raw=f.read(cap+1)
    if len(raw)>cap:raise ValueError("receipt too large")
    receipt=json.loads(raw,object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
    if not isinstance(receipt,dict) or receipt.get("schema")!="staratlas-catalog-import-receipt-v1" or receipt.get("route_id")!=rid:
        raise ValueError("invalid receipt identity")
    route=receipt.get("original_payload")
    entry=rc.validate(route)
    if (receipt.get("entry")!=entry or not isinstance(receipt.get("confirmation"),dict)
            or receipt["confirmation"].get("payload_sha256")!=entry["payload_sha256"]):
        raise ValueError("receipt payload mismatch")
    return route,entry

def _verify_original(gps,selected):
    route,entry=_receipt_payload(gps,selected.route_id)
    if (entry["region"]!=selected.area_id or entry["coord_frame"]!=rc.NATIVE or entry["warnings"]
            or route["provenance"].get("geometry_status")!="verified_exact"):
        raise ValueError("unverified original geometry")
    area=gps._db.areas.get(selected.area_id)
    if area is None:raise ValueError("unknown area")
    manual=validate_manual_warp_payload(route,gps._db.poi_by_id,area,native_point_in_bounds) if has_manual_warp_metadata(route) else {}
    expected=[]
    for sid,stroke in enumerate(route["strokes"]):
        if not _affine_matches(route,stroke):raise ValueError("source transform mismatch")
        for i,(x,y) in enumerate(stroke["points"]):
            if not native_point_in_bounds(area,x,y):raise ValueError("outside map")
            warp=manual.get((sid,i))
            if warp is not None:
                p=manual_warp_waypoint(gps._db,selected.area_id,warp,uid="export-check",segment_id=sid)
                expected.append((p.area_id,p.native_px,p.native_py,p.world_x,p.world_z,p.segment_id,p.label,p.poi_id,p.warp_anchor_id))
            else:
                wx,wz=area.projection.pixel_to_world(x,y)
                expected.append((selected.area_id,x,y,wx,wz,sid,stroke.get("label",""),None,None))
    actual=[(p.area_id,p.native_px,p.native_py,p.world_x,p.world_z,p.segment_id,p.label,p.poi_id,p.warp_anchor_id) for p in selected.waypoints]
    if actual!=expected:
        raise ValueError("\uac00\uc838\uc628 \ud6c4 \uc88c\ud45c\ub098 \uad6c\uac04\uc774 \ubcc0\uacbd\ub41c \uacbd\ub85c\uc785\ub2c8\ub2e4. \uc6d0\ubcf8\uacfc \ub2e4\ub978 \uacbd\ub85c\ub294 \ub0b4\ubcf4\ub0bc \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.")
    return route

def _local_payload(gps,selected):
    if selected.preset_origin or not re.fullmatch(r"route_[0-9]+",selected.route_id):
        raise ValueError("\uc6d0\ubcf8 \ucd9c\ucc98\uac00 \ud655\uc778\ub418\uc9c0 \uc54a\ub294 \uae30\ubcf8 \uacbd\ub85c\uc785\ub2c8\ub2e4. \uacbd\ub85c \ubaa9\ub85d\uc5d0\uc11c \uc6d0\ubcf8\uc744 \ub0b4\ubcf4\ub0b4\uc138\uc694.")
    area=gps._db.areas.get(selected.area_id)
    if area is None:raise ValueError("unknown area")
    strokes=[]
    for p in selected.waypoints:
        if (p.area_id!=selected.area_id or p.warp_anchor_id is not None or p.poi_id is not None
                or not native_point_in_bounds(area,p.native_px,p.native_py)):
            raise ValueError("\uc9c0\uc810 \uc5f0\uacb0\uc774\ub098 \uc21c\uac04\uc774\ub3d9 \uc815\ubcf4\ub97c \uc548\uc804\ud558\uac8c \ubcf4\uc874\ud560 \uc218 \uc5c6\ub294 \uacbd\ub85c\uc785\ub2c8\ub2e4.")
        if tuple(area.projection.pixel_to_world(p.native_px,p.native_py))!=(p.world_x,p.world_z):
            raise ValueError("coordinate projection mismatch")
        if p.segment_id==len(strokes):
            strokes.append({"id":str(p.segment_id+1),"label":p.label,"closed":False,"points":[]})
        elif p.segment_id!=len(strokes)-1 or strokes[-1]["label"]!=p.label:
            raise ValueError("\uc9c0\uc810\ubcc4 \uc774\ub984\uc774 \ub2e4\ub978 \uacbd\ub85c\ub294 \ud604\uc7ac \ud615\uc2dd\uc73c\ub85c \uc190\uc2e4 \uc5c6\uc774 \ub0b4\ubcf4\ub0bc \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.")
        strokes[-1]["points"].append([p.native_px,p.native_py])
    digest=hashlib.sha256(rc._encode([selected.area_id,selected.name,strokes])).hexdigest()
    return {"schema":rc.SCHEMA,"source":"local-route-draft","route_id":digest,"version":"1","name":selected.name,
            "region":selected.area_id,"coord_frame":rc.NATIVE,"strokes":strokes,
            "provenance":{"url":"local://staratlas/easy-route","revision":"local-guidance-export-v1:"+digest,
              "retrieved_at":"unknown (original creation time not recorded)","author":"","rights":"Local navigation snapshot; source rights not asserted.",
              "geometry_status":"verified_exact","source_warnings":[],"source_kind":"local guidance snapshot",
              "source_record_sha256":digest,"navigation_note":"Ordered coordinates only, no progress or completion association."}}

def export_payload(gps,route_id):
    """Stable read-only snapshot. A route being edited is deliberately ineligible."""
    with gps._lock:
        if gps.editing_mode:raise ValueError("\uacbd\ub85c \ud3b8\uc9d1\uc744 \uba3c\uc800 \ub05d\ub0b4\uc138\uc694.")
        selected=_selected(gps.get_snapshot(),route_id)
        if not 1<=len(selected.waypoints)<=MAX_ACTIVE_VERTICES:
            raise ValueError("1~4096\uac1c \uc9c0\uc810\uc774 \ud544\uc694\ud569\ub2c8\ub2e4.")
        route=_verify_original(gps,selected) if selected.route_id.startswith("catalog_") else _local_payload(gps,selected)
        entry=rc.validate(route)
        if entry["warnings"]:raise ValueError("unverified route")
        return route
