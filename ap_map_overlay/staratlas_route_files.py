"""Strict user-selected exported StarAtlas route files; no network or writes."""
import json
from . import route_catalog as rc

MAX_FILES=16
MAX_ROUTES=200

def load_route_files(blobs, *, db=None):
    """Accept one object or a list per file; retain each canonical payload intact.

    The combined byte/point caps match the existing catalog preview limits.
    Same-version duplicates across files are rejected explicitly. Manual-warp
    metadata uses the exact static geometry validator, not source claims.
    """
    if not isinstance(blobs,(list,tuple)) or not 1<=len(blobs)<=MAX_FILES:
        raise ValueError("경로 JSON 파일을 1~16개 선택하세요.")
    if any(type(raw) is not bytes for raw in blobs) or sum(map(len,blobs))>rc.MAX_BYTES:
        raise ValueError("선택한 경로 파일 전체 용량은 8MiB를 초과할 수 없습니다.")
    routes=[];seen=set();points=0
    from .manual_warp_route import has_manual_warp_metadata,validate_manual_warp_payload
    from .gps_router import native_point_in_bounds
    for raw in blobs:
        try:
            doc=json.loads(raw.decode("utf-8-sig"),object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
        except (UnicodeError,RecursionError) as err:
            raise ValueError("JSON 파일의 인코딩 또는 구조가 잘못되었습니다.") from err
        rows=doc if isinstance(doc,list) else [doc]
        if not rows or len(routes)+len(rows)>MAX_ROUTES:
            raise ValueError("경로는 최대 200개까지 가져올 수 있습니다.")
        for route in rows:
            entry=rc.validate(route)
            if entry["key"] in seen:
                raise ValueError("같은 경로 ID와 버전이 선택한 파일에 반복됩니다.")
            seen.add(entry["key"])
            points+=entry["vertices"]
            if points>rc.MAX_POINTS:
                raise ValueError("전체 경유지 개수가 제한을 초과했습니다.")
            if has_manual_warp_metadata(route):
                area=getattr(db,"areas",{}).get(entry["region"])
                if area is None:
                    raise ValueError("순간이동 경로를 확인할 수 있는 로컬 지도 데이터가 없습니다.")
                validate_manual_warp_payload(route,getattr(db,"poi_by_id",{}),area,native_point_in_bounds)
            routes.append(route)
    return routes
