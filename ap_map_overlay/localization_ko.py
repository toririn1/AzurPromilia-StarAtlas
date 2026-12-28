# -*- coding: utf-8 -*-
"""Read-only Korean presentation aliases; raw game/state keys stay untouched."""
from __future__ import annotations

import json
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

def category_label(raw_label: str) -> str:
    if raw_label in _UI_LABELS:
        return _UI_LABELS[raw_label]
    categories = _catalog().get('categories', {})
    label = categories.get(raw_label) if isinstance(categories, dict) else None
    return label if isinstance(label, str) and label and len(label) <= 80 else raw_label
