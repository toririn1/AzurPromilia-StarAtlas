"""Presentation-only aliases for bundled preset paths; raw persisted names unchanged."""
import re
_DAILY_AREAS = {100000: ("新芽山谷", "새싹 골짜기"), 101000: ("弗利斯城邦", "플리스 성방"), 200000: ("夏露露村", "샤루루 마을")}
_GENERATED_PRESET_NAMES_KO = {'预设·弗利斯 · 完整扫图（3 条）': '기본 경로 · 플리스 성방 · 전체 탐색 (3개 구간)', '预设·弗利斯·完整扫图 · 第 1 条': '기본 경로 · 플리스 성방 · 전체 탐색 · 1번 구간', '预设·弗利斯·完整扫图 · 第 2 条': '기본 경로 · 플리스 성방 · 전체 탐색 · 2번 구간', '预设·弗利斯·完整扫图 · 第 3 条': '기본 경로 · 플리스 성방 · 전체 탐색 · 3번 구간', '预设·弗利斯 · 极简扫图（15 条短线）': '기본 경로 · 플리스 성방 · 간편 탐색 (15개 구간)', '预设·弗利斯·极简扫图 · 第 1 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 1번 구간', '预设·弗利斯·极简扫图 · 第 2 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 2번 구간', '预设·弗利斯·极简扫图 · 第 3 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 3번 구간', '预设·弗利斯·极简扫图 · 第 4 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 4번 구간', '预设·弗利斯·极简扫图 · 第 5 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 5번 구간', '预设·弗利斯·极简扫图 · 第 6 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 6번 구간', '预设·弗利斯·极简扫图 · 第 7 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 7번 구간', '预设·弗利斯·极简扫图 · 第 8 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 8번 구간', '预设·弗利斯·极简扫图 · 第 9 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 9번 구간', '预设·弗利斯·极简扫图 · 第 10 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 10번 구간', '预设·弗利斯·极简扫图 · 第 11 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 11번 구간', '预设·弗利斯·极简扫图 · 第 12 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 12번 구간', '预设·弗利斯·极简扫图 · 第 13 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 13번 구간', '预设·弗利斯·极简扫图 · 第 14 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 14번 구간', '预设·弗利斯·极简扫图 · 第 15 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 15번 구간', '预设·弗利斯 · 可选 Boss 路线（2 条）': '기본 경로 · 플리스 성방 · 선택 보스 경로 (2개 구간)', '预设·弗利斯·可选 Boss · B1': '기본 경로 · 플리스 성방 · 선택 보스 경로 · B1', '预设·弗利斯·可选 Boss · B2': '기본 경로 · 플리스 성방 · 선택 보스 경로 · B2', '预设·新芽山谷 · 完整扫图（3 条）': '기본 경로 · 새싹 골짜기 · 전체 탐색 (3개 구간)', '预设·新芽山谷·完整扫图 · 第 1 条': '기본 경로 · 새싹 골짜기 · 전체 탐색 · 1번 구간', '预设·新芽山谷·完整扫图 · 第 2 条': '기본 경로 · 새싹 골짜기 · 전체 탐색 · 2번 구간', '预设·新芽山谷·完整扫图 · 第 3 条': '기본 경로 · 새싹 골짜기 · 전체 탐색 · 3번 구간', '预设·新芽山谷 · 极简扫图（14 条短线）': '기본 경로 · 새싹 골짜기 · 간편 탐색 (14개 구간)', '预设·新芽山谷·极简扫图 · 第 1 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 1번 구간', '预设·新芽山谷·极简扫图 · 第 2 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 2번 구간', '预设·新芽山谷·极简扫图 · 第 3 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 3번 구간', '预设·新芽山谷·极简扫图 · 第 4 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 4번 구간', '预设·新芽山谷·极简扫图 · 第 5 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 5번 구간', '预设·新芽山谷·极简扫图 · 第 6 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 6번 구간', '预设·新芽山谷·极简扫图 · 第 7 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 7번 구간', '预设·新芽山谷·极简扫图 · 第 8 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 8번 구간', '预设·新芽山谷·极简扫图 · 第 9 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 9번 구간', '预设·新芽山谷·极简扫图 · 第 10 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 10번 구간', '预设·新芽山谷·极简扫图 · 第 11 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 11번 구간', '预设·新芽山谷·极简扫图 · 第 12 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 12번 구간', '预设·新芽山谷·极简扫图 · 第 13 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 13번 구간', '预设·新芽山谷·极简扫图 · 第 14 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 14번 구간', '预设·新芽山谷 · 可选 Boss 路线（2 条）': '기본 경로 · 새싹 골짜기 · 선택 보스 경로 (2개 구간)', '预设·新芽山谷·可选 Boss · B1': '기본 경로 · 새싹 골짜기 · 선택 보스 경로 · B1', '预设·新芽山谷·可选 Boss · B2': '기본 경로 · 새싹 골짜기 · 선택 보스 경로 · B2', '预设·新芽山谷 · 幻蝶 × 影蝠 定向路线': '기본 경로 · 새싹 골짜기 · 레피디릭·나이트윙 집중 탐색', '预设·新芽山谷·幻蝶 × 影蝠 · 第 1 条': '기본 경로 · 새싹 골짜기 · 레피디릭·나이트윙 집중 탐색 · 1번 구간', '预设·每日宝箱·扫图 · 新芽山谷': '기본 경로 · 새싹 골짜기 · 일일 보물상자 후보', '预设·每日宝箱·扫图 · 弗利斯城邦': '기본 경로 · 플리스 성방 · 일일 보물상자 후보', '预设·每日宝箱·扫图 · 夏露露村': '기본 경로 · 샤루루 마을 · 일일 보물상자 후보', '预设·每日宝箱 · 扫图路线': '기본 경로 · 일일 보물상자 후보'}
def _generated_id(route_id):
    return isinstance(route_id, str) and re.fullmatch(r"route_[0-9]+", route_id) is not None

def _normalize_dots(source_name):
    # Historical saved names differ in ASCII spaces around the middle dot only.
    # No case folding, partial matching, or other normalization of user names.
    return re.sub(r" *· *", "·", source_name) if isinstance(source_name, str) else ""

_NORMALIZED_PRESETS_KO = {_normalize_dots(raw): label for raw, label in _GENERATED_PRESET_NAMES_KO.items()}

def _daily_area(route_id, source_name, area_id):
    if not _generated_id(route_id):
        return None
    area = _DAILY_AREAS.get(area_id)
    if area is None:
        return None
    normalized = _normalize_dots(source_name)
    if normalized == f"预设·每日宝箱·扫图·{area[0]}" or normalized == "预设·每日宝箱·扫图路线":
        return area
    return None

def route_display_label(route_id, source_name, preset_origin=False, area_id=None):
    if route_id == "route_1" and source_name == "路线 1":
        return "경로 1"
    if not _generated_id(route_id):
        return source_name
    daily = _daily_area(route_id, source_name, area_id)
    if daily is not None:
        return f"기본 경로 · {daily[1]} · 일일 보물상자 후보"
    normalized = _normalize_dots(source_name)
    label = _NORMALIZED_PRESETS_KO.get(normalized)
    if label is None:
        return source_name
    # Upstream sometimes omits preset_origin. Exact bundled name + known area + local
    # generated ID is sufficient for display, while never changing the saved route.
    expected_area = 101000 if normalized.startswith("预设·弗利斯·") else 100000 if normalized.startswith("预设·新芽山谷·") else None
    if expected_area is not None and area_id == expected_area:
        return label
    # Explicit origin is sufficient only when region context is absent, not contradictory.
    return label if preset_origin and area_id is None else source_name
def snapshot_route_label(snapshot):
    return route_display_label(snapshot.route_id, snapshot.route_name, snapshot.preset_origin, snapshot.area_id)
def snapshot_waypoint_label(snapshot, raw_label):
    daily = _daily_area(snapshot.route_id, snapshot.route_name, snapshot.area_id)
    return daily[1] if daily is not None and raw_label == daily[0] else raw_label

def guidance_history_label(name,area_id,idx,count):
    """Compact actual archive progress; no fabricated date or route identity."""
    if not count:return "안내할 경로를 선택하세요"
    name=name.removeprefix("기본 경로 · ")
    area=_DAILY_AREAS.get(area_id,("", ""))[1]
    prefix=f"{name} · {area}" if area and area not in name else name
    detail=f"완료 {count}/{count}" if idx==count else f"진행 {idx}/{count}"
    return f"{prefix} · {detail}"
