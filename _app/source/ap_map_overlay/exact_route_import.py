"""Explicit, verified, one-pass catalog import. Isolated preview, no UI wiring."""
import hashlib
import json
import math
import os
from pathlib import Path
from uuid import uuid4

from .route_catalog import validate, NATIVE
from ap_map_overlay.gps_router import GpsWaypoint, native_point_in_bounds, manual_warp_waypoint
from .manual_warp_route import has_manual_warp_metadata, validate_manual_warp_payload
from ap_map_overlay.feature_modules import is_enabled

MAX_ACTIVE_VERTICES = 4096  # preview guard; no thinning/truncation
COORDINATE_ONLY_WARNING = "외부 POI 연결은 가져오지 않고 원본 좌표로만 안내 (완료 기록 연동 없음)"

def _bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")

def _sha(data):
    return hashlib.sha256(data).hexdigest()

def _affine_matches(route, stroke):
    if "points_map" not in stroke:
        return True
    trans = route["provenance"].get("native_transform")
    if not isinstance(trans,dict) or trans.get("source_frame") != stroke["map_frame"] or not isinstance(trans.get("evidence"),str) or not trans["evidence"].strip():
        return False
    scale, offset = trans.get("scale"),trans.get("offset")
    if any(not isinstance(v,list) or len(v)!=2 or any(type(n) not in (int,float) or not math.isfinite(n) for n in v) for v in (scale,offset)):
        return False
    if any(n==0 for n in scale):
        return False
    # Independently verified Guide UV->world->native sequence differs from its
    # algebraically equivalent affine form by <=9.095e-13 native pixels.
    # Fixed absolute tolerance only for this explicitly evidenced algorithm.
    # Never round, replace or move the stored native points.
    tol = 1e-9 if (route["source"] == "promilia-guide" and
                   stroke["map_frame"] == "promilia-guide-uv10000-v1" and
                   trans.get("algorithm") == "guide-uv-world-native-v1") else 0.0
    for (a,b),native in zip(stroke["points_map"],stroke["points"]):
        calc = (a*scale[0]+offset[0], b*scale[1]+offset[1])
        if any(not math.isfinite(v) or abs(v-n) > tol for v,n in zip(calc,native)):
            return False
    return True

def _checked(gps, route, allow_one_pass, allow_coordinate_only, allow_manual_warps=False):
    entry = validate(route)
    if entry["coord_frame"] != NATIVE or entry["warnings"]:
        raise ValueError("unverified frame or source/extent warning; preview only")
    if route["provenance"].get("geometry_status") != "verified_exact":
        raise ValueError("unverified or corrected geometry; preview only")
    if entry["vertices"] > MAX_ACTIVE_VERTICES:
        raise ValueError("route exceeds preview activation guard; not simplified")
    manual_metadata=has_manual_warp_metadata(route)
    if manual_metadata and allow_manual_warps is not True:
        raise ValueError("Explicit manual warp confirmation required")
    if entry["strokes"]>1 and not manual_metadata and not is_enabled("route_segments"):
        raise ValueError("enable route segments before importing multi-stroke geometry")
    area = gps._db.areas.get(entry["region"])
    if area is None or not getattr(area,"boundary_z7",None):
        raise ValueError("missing verified map polygon")
    if gps._path is None:
        raise ValueError("persistent GPS store required for provenance and backup")
    if gps.editing_mode:
        raise ValueError("finish route editing before import")
    requires_one_pass = any(st.get("closed") is not False for st in route["strokes"])
    if requires_one_pass and allow_one_pass is not True:
        raise ValueError("explicit original-order one-pass choice required; no implicit closing edge")
    requires_coordinate_only = any(p is not None for st in route["strokes"] for p in st.get("poi_ids",[]))
    if requires_coordinate_only and allow_coordinate_only is not True:
        raise ValueError(COORDINATE_ONLY_WARNING + "; explicit coordinate-only choice required")
    warp_ids=validate_manual_warp_payload(route,getattr(gps._db,"poi_by_id",{}),area,native_point_in_bounds) if manual_metadata else {}
    points = []
    for sid,st in enumerate(route["strokes"]):
        if not _affine_matches(route,st):
            raise ValueError("source/native transform mismatch; preview only")
        for j,(x,y) in enumerate(st["points"]):
            if not native_point_in_bounds(area,x,y):
                raise ValueError("outside strict map polygon; no clamping")
            wx,wz = area.projection.pixel_to_world(x,y)
            if not all(math.isfinite(v) for v in (wx,wz)):
                raise ValueError("invalid world projection")
            points.append((sid,x,y,wx,wz,st.get("label",""),warp_ids.get((sid,j))))
    return entry,points,requires_one_pass,requires_coordinate_only

def prepare_exact_import(gps,route,*,allow_one_pass=False,allow_coordinate_only=False,allow_manual_warps=False):
    """Non-mutating. UI must present choice and ask before confirming returned token."""
    with gps._lock:
        entry,points,one_pass,coordinate_only=_checked(gps,route,allow_one_pass,allow_coordinate_only,allow_manual_warps)
        manual=has_manual_warp_metadata(route)
        return {**({"requires_manual_warps":True,"allow_manual_warps":True,"goal_count":route["provenance"]["goal_count"],"anchor_count":route["provenance"]["anchor_count"]} if manual else {}),"payload_sha256":entry["payload_sha256"],"gps_version":gps._state.gps_version,
                "allow_one_pass":allow_one_pass is True,"requires_one_pass":one_pass,
                "allow_coordinate_only":allow_coordinate_only is True,"requires_coordinate_only":coordinate_only,
                "coordinate_warning":COORDINATE_ONLY_WARNING if coordinate_only else "",
                "region":entry["region"],"vertices":len(points),"strokes":entry["strokes"],
                "warning": "Original order only once; no automatic repeat or added closing link."}

def _write_new(path,data):
    # Exclusive name: never overwrite an existing backup/receipt. fsync before activation.
    with path.open("xb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())

def confirm_exact_import(gps,route,*,confirmation):
    """Call only after a real user confirms selection and any one-pass/coordinate-only choices.
    Revalidates exact payload hash, active revision, bounds and features under lock.
    Does not rely on preset names, resample points, move geometry, or mutate completion.
    """
    if not isinstance(confirmation,dict):
        raise ValueError("missing confirmation")
    with gps._lock:
        expected = prepare_exact_import(gps,route,allow_one_pass=confirmation.get("allow_one_pass") is True,
                                        allow_coordinate_only=confirmation.get("allow_coordinate_only") is True,
                                        allow_manual_warps=confirmation.get("allow_manual_warps") is True)
        if confirmation != expected:
            raise ValueError("stale/mismatched selection or GPS revision")
        entry,rows,_,_=_checked(gps,route,expected["allow_one_pass"],expected["allow_coordinate_only"],expected.get("allow_manual_warps",False))
        old = gps._state
        # Reject external store changes (in-process lock is not an interprocess lock).
        if gps._load()!=old:
            raise ValueError("GPS store differs from active state")
        path = Path(gps._path)
        before = path.read_bytes() if path.exists() else None
        if before is None and old.waypoints:
            raise ValueError("active route has no persistent backup source")
        rid = "catalog_"+uuid4().hex
        while rid == old.route_id or any(r.route_id == rid for r in old.saved_routes):
            rid = "catalog_"+uuid4().hex
        points = tuple(manual_warp_waypoint(gps._db,entry["region"],warp_id,uid=uuid4().hex,segment_id=sid)
                       if warp_id is not None else GpsWaypoint(uuid4().hex,entry["region"],wx,wz,x,y,label,None,sid)
                       for sid,x,y,wx,wz,label,warp_id in rows)
        saved = old.saved_routes + ((old.as_saved(),) if old.waypoints else ())
        # Per-route immutable original payload and old-state backup retained beside store.
        # Receipt is only valid for a route whose id is present in GPS store.
        receipts=path.parent/"catalog_imports"
        receipts.mkdir(parents=True,exist_ok=True)
        backup=receipts/(rid+".before.json")
        manifest=receipts/(rid+".receipt.json")
        if before is not None:
            _write_new(backup,before)
        receipt = {"schema":"staratlas-catalog-import-receipt-v1","route_id":rid,
                   "previous_gps_version":old.gps_version,"previous_store_existed":before is not None,
                   "backup_sha256":_sha(before) if before is not None else None,
                   "entry":entry,"confirmation":confirmation,"original_payload":route}
        _write_new(manifest,_bytes(receipt))
        try:
            if (path.read_bytes() if path.exists() else None) != before:
                raise ValueError("GPS store changed before write")
            single_destination=(entry["source"]=="local-route-draft" and len(points)==1
                                and route["provenance"].get("source_kind")=="local single destination")
            local_recommendation=(entry["source"]=="local-route-draft"
                                  and route["provenance"].get("source_kind")=="local recommendation")
            display_name=("목적지 · " if single_destination else "내 경로 · " if local_recommendation else "공개 · ")+entry["name"]
            snapshot = gps._publish(points,0,route_id=rid,route_name=display_name,
                                    saved_routes=saved,route_reversed=False,preset_origin=False,
                                    segment_break_pending=False)
        except Exception:
            manifest.unlink(missing_ok=True)
            raise
        return snapshot,manifest
