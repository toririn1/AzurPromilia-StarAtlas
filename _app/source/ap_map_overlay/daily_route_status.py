"""Read-only daily route badge: route cursor is not a visit or pickup proof."""
from __future__ import annotations


def daily_route_summary(gps, poi_by_id, done_map):
    """Return cursor, waypoint count, manually checked unique POIs, unique count.

    Mixed or unmapped routes fail closed. Never write, reset, or advance records.
    Caller holds DB profile lock and supplies existing immutable GPS snapshot.
    """
    points = gps.waypoints
    if not points or not 0 <= gps.active_idx <= len(points):
        return None
    ids = set()
    for point in points:
        pid = point.poi_id
        poi = poi_by_id.get(pid)
        if (poi is None or poi.category != "daily_chest" or poi.area_id != gps.area_id):
            return None
        ids.add(pid)
    manual = sum(1 for pid in ids if done_map.get(pid, {}).get("source") in ("manual","manual_hotkey"))
    return gps.active_idx, len(points), manual, len(ids)


def daily_area_manual_count(area_id, poi_by_id, done_map):
    """Manual daily checks for one explicit area, independent of any route IDs."""
    return sum(1 for pid,record in done_map.items()
               if record.get("source") in ("manual","manual_hotkey")
               and (poi:=poi_by_id.get(pid)) is not None
               and poi.category=="daily_chest" and poi.area_id==area_id)
