# -*- coding: utf-8 -*-
"""Read-only Korean presentation aliases; raw game/state keys stay untouched."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_CATALOG_FILE = Path(__file__).resolve().parent / 'static' / 'localized_names_ko.json'

# Generic UI terms, not inferred Korean proper names. Keep unresolved nouns raw.
_UI_LABELS = {
    '奇波解谜': '키보 퍼즐',
    '宝箱': '보물상자',
    '每日宝箱(候选)': '일일 보물상자 후보',
    '乌咪': '우미',
    '奇波蛋': '키보 알',
    '首领': '보스',
    '机关挑战': '기믹 도전',
    '可抓奇波': '포획 가능 키보',
    '观景与阅读': '전망 및 읽을거리',
    '支线委托': '서브 의뢰',
    '采集物': '채집물',
}

_UI_LABELS.update({'星律': '별의 선율', '星脉节点': '성맥 노드', '乌咪': '우미', '可捕捉奇波': '포획 가능 키보', '挑战': '도전', '宝箱刷新候选': '보물상자 재출현 후보', '奇波蛋刷新候选': '키보 알 재출현 후보', '场景玩法': '필드 기믹', '支线任务': '서브 퀘스트', '阅读物': '읽을거리', '传送设施': '전송 시설', '地区首领': '지역 보스', '解谜(雷)': '번개 퍼즐', '观景点': '전망 지점', '奇波候选出生位置': '키보 출현 후보 위치', '探索挑战': '탐험 도전', '精装典籍': '고급 문서', '地区委托': '지역 의뢰', '传送点': '전송 지점', '信件': '편지', '作物': '농작물', '木材': '목재', '灌木': '관목', '石材': '석재', '矿石': '광석', '花卉': '꽃', '药草': '약초', '野果': '열매', '其他': '기타', '光': '빛', '冰': '얼음', '地': '땅', '暗': '어둠', '木': '나무', '水': '물', '火': '불', '雷': '번개', '风': '바람'})

@lru_cache(maxsize=1)
def _catalog() -> dict[str, Any]:
    """One bounded local read; absent/malformed data fails closed to raw labels."""
    try:
        if _CATALOG_FILE.stat().st_size > 512 * 1024:
            return {}
        data = json.loads(_CATALOG_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return {}
    if not isinstance(data, dict) or data.get('schema') != 'staratlas.ko.display-names.v1':
        return {}
    return data

def _verified_label(group: str, stable_id: int | str | None, raw_name: str) -> str:
    records = _catalog().get(group, {})
    if stable_id is None or not isinstance(records, dict):
        return raw_name
    key = str(stable_id)
    if not key.isascii() or not key.isdigit():
        return raw_name
    record = records.get(key, {})
    if not isinstance(record, dict) or record.get('source_zh') != raw_name:
        return raw_name
    if group == 'kibo' and record.get('official_capture_name') is not True:
        return raw_name
    if group == 'areas' and record.get('status') != 'name_official_main_id_join_by_area':
        return raw_name
    label = record.get('kr_name')
    return label if isinstance(label, str) and label and len(label) <= 80 else raw_name

def kibo_label(pet_id: int | str | None, raw_name: str) -> str:
    return _verified_label('kibo', pet_id, raw_name)

def area_label(area_id: int | str | None, raw_name: str) -> str:
    return _verified_label('areas', area_id, raw_name)

def is_stone_gate(category, name, name_ko=""):
    # Exact catalog names only. Endpoint/parent IDs and gameplay semantics
    # are deliberately not recategorized as ordinary teleport points.
    return category in ("puzzle_thunder","challenge","playable") and (
        name=="传送石门" or name_ko=="전송 석문")

def point_display_category(category, raw_label, name="", name_ko=""):
    if is_stone_gate(category,name,name_ko):return "전송 석문"
    if category=="chest":return "고정 상자"
    if category=="daily_chest":return "일일 상자"
    return category_label(raw_label)

def filter_display_label(group):
    return {"chest":"고정 상자","daily_chest":"일일 상자"}.get(group["id"]) or category_label(group["label"])

def category_label(raw_label: str) -> str:
    if raw_label in _UI_LABELS:
        return _UI_LABELS[raw_label]
    categories = _catalog().get('categories', {})
    label = categories.get(raw_label) if isinstance(categories, dict) else None
    return label if isinstance(label, str) and label and len(label) <= 80 else raw_label


_POI_CATALOG_FILE = _CATALOG_FILE.with_name('localized_poi_names_ko.json')

@lru_cache(maxsize=1)
def _poi_catalog() -> dict[str, Any]:
    try:
        if _POI_CATALOG_FILE.stat().st_size > 512 * 1024:
            return {}
        data = json.loads(_POI_CATALOG_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return {}
    if not isinstance(data, dict) or data.get('schema') != 'staratlas.ko.poi-display-names.v1':
        return {}
    return data


def _valid_display_label(record: Any, raw_name: str) -> str:
    if not isinstance(record, dict):
        return raw_name
    label = record.get('kr_name')
    return label if isinstance(label, str) and label and len(label) <= 100 else raw_name


def kibo_source_id(raw_name: str) -> str | None:
    """Exact independently verified canonical capture identity, not pixel filename."""
    records=_poi_catalog().get("source_aliases",{})
    record=records.get(raw_name) if isinstance(records,dict) else None
    if not isinstance(record,dict) or record.get("official_capture_name") is not True:return None
    value=record.get("pet_id")
    return value if isinstance(value,str) and value.isascii() and value.isdigit() else None

def kibo_source_label(raw_name: str) -> str:
    # Pixel manifest IDs may be icon variants, not capture IDs. The addendum
    # establishes unique raw source name -> capture ID -> official Korean name.
    records = _poi_catalog().get('source_aliases', {})
    record = records.get(raw_name) if isinstance(records, dict) else None
    if not isinstance(record, dict) or record.get('official_capture_name') is not True:
        return raw_name
    return _valid_display_label(record, raw_name)


def poi_label(area_id: int, poi_id: str, category: str, raw_name: str, raw_point: dict[str, Any]) -> str:
    # Exact ID and names; no fuzzy/substring or global replacement.
    if (not isinstance(raw_point, dict) or raw_point.get('id') != poi_id
            or raw_point.get('category') != category):
        return raw_name
    raw_display = str(raw_point.get('displayName') or '').strip()
    if category in ('boss', 'capturable_kibo', 'kibo_spawn'):
        cap = raw_point.get('capture')
        entries = cap.get('entries') if isinstance(cap, dict) else None
        if entries:
            if not isinstance(entries, list):
                return raw_name
            names = list(dict.fromkeys(s.strip() for s in re.split(r'[\u3001,\uff0c/+]+', raw_name) if s.strip()))
            unique = []
            labels = []
            seen = set()
            records = _poi_catalog().get('source_aliases', {})
            if not isinstance(records, dict):
                return raw_name
            for entry in entries:
                if not isinstance(entry, dict):
                    return raw_name
                source = entry.get('kiboName')
                if not isinstance(source, str) or not source.strip():
                    return raw_name
                source = source.strip()
                pet = str(entry.get('petId') or '')
                record = records.get(source)
                if (not isinstance(record, dict) or record.get('pet_id') != pet
                        or record.get('official_capture_name') is not True):
                    return raw_name
                key = (source, pet)
                if key not in seen:
                    seen.add(key)
                    unique.append(source)
                    labels.append(_valid_display_label(record, source))
            if names != unique or not labels or any(a == b for a, b in zip(unique, labels)):
                return raw_name
            return ' / '.join(labels)
        if category != 'boss':
            return raw_name
    # Non-capturable bosses and selected other map points use exact scoped
    # third-party map point IDs and original source point labels.
    records = _poi_catalog().get('map_points', {})
    record = records.get(poi_id) if isinstance(records, dict) else None
    if (not isinstance(record, dict) or record.get('area_id') != area_id
            or record.get('category') != category or record.get('source_zh') != raw_display
            or record.get('status') != 'third_party_exact_map_point_id'):
        return raw_name
    return _valid_display_label(record, raw_name)


def subregion_label(area_id: int, region_id: int | str | None, raw_name: str) -> str:
    records = _poi_catalog().get('subregions', {})
    record = records.get(str(region_id)) if isinstance(records, dict) else None
    if (not isinstance(record, dict) or record.get('area_id') != area_id
            or record.get('source_zh') != raw_name
            or record.get('status') != 'third_party_unique_viewpoint_coordinate_join'):
        return raw_name
    return _valid_display_label(record, raw_name)

_EXHAUSTIVE_FILE = _CATALOG_FILE.with_name("localized_exhaustive_map_ko.json")

@lru_cache(maxsize=1)
def _exhaustive_catalog() -> dict[str, Any]:
    try:
        if _EXHAUSTIVE_FILE.stat().st_size > 512 * 1024:
            return {}
        result = json.loads(_EXHAUSTIVE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    if not isinstance(result, dict) or result.get("schema") != "staratlas.ko.exhaustive-map-labels.v1":
        return {}
    return result

def map_display_label(category: str, raw_name: str) -> str:
    """Display-only, exact category and original label; not a search-key rewrite."""
    aliases = _exhaustive_catalog().get("aliases", {})
    if not isinstance(aliases, dict):
        return raw_name
    group = aliases.get(category, {})
    return _valid_display_label(group.get(raw_name) if isinstance(group, dict) else None, raw_name)

# Thousands of POIs share a handful of identical probability strings.
# Only cache this pure text transformation, never selection or POI state.
@lru_cache(maxsize=32)
def subtitle_display_label(raw: str) -> str:
    """Localize only recognized subtitle tokens while retaining probabilities."""
    parts = []
    for part in raw.split(" · "):
        m = re.fullmatch(r"候选池 (\d+) 选 (\d+)", part)
        if m:
            parts.append(f"후보 {m.group(1)}개 중 {m.group(2)}개 선택")
        elif part == "动态刷新点":
            parts.append("동적 재출현 지점")
        else:
            q = re.fullmatch(r"昼 ([\d.]+%) / 夜 ([\d.]+%)（组内出现）", part)
            r = re.fullmatch(r"昼 ([\d.]+%) / 夜 ([\d.]+%)（图鉴展示，每池选(\d+)）", part)
            if q:
                parts.append(f"낮 {q.group(1)} / 밤 {q.group(2)} (그룹 내 출현)")
            elif r:
                parts.append(f"낮 {r.group(1)} / 밤 {r.group(2)} (도감 표기, 후보군당 {r.group(3)}개 선택)")
            else:
                parts.append(part)
    return " · ".join(parts)
