"""Local per-profile map category sets, without capture or completion authority."""
from __future__ import annotations

from copy import deepcopy
import unicodedata
import json
import re

KEYS = ("active_groups", "selected_kibo_species", "selected_collect_items")
MAX_SETS = 24
MAX_BYTES = 4 * 1024 * 1024


def clean_name(value):
    if not isinstance(value, str):
        raise ValueError("필터 세트 이름을 입력하세요.")
    value = unicodedata.normalize("NFC", value.strip())
    if not value or len(value) > 32 or not value.isprintable():
        raise ValueError("이름은 1~32자의 일반 문자로 입력하세요.")
    return value


def clean_selection(value):
    if not isinstance(value, dict) or set(value) != set(KEYS):
        raise ValueError("필터 조합 형식이 올바르지 않습니다.")
    result = {}
    for key in KEYS:
        items = value[key]
        if (not isinstance(items, list) or len(items) > 512 or
                any(not isinstance(x, str) or not x or len(x)>256 or not x.isprintable() for x in items)):
            raise ValueError("필터 종류가 올바르지 않습니다.")
        result[key] = sorted(set(items))
    return result


def normalize_records(value):
    """Malformed metadata never changes actual selection or progress."""
    if not isinstance(value, list):
        return []
    result, seen = [], set()
    for row in value[:MAX_SETS]:
        try:
            if not isinstance(row, dict) or set(row) != {"name", "filters"}:
                continue
            name = clean_name(row["name"])
            filters = clean_selection(row["filters"])
            if name.casefold() in seen:
                continue
        except (ValueError, UnicodeError):
            continue
        seen.add(name.casefold())
        result.append(dict(name=name, filters=filters))
    return result


class NamedFilterSets:
    def __init__(self, db, groups):
        self.db = db
        self.groups = frozenset(groups)
        self._records = []
        self._active = None
        self._undo = None
        self._generation = 0
        self.error = None

    def export(self):
        return deepcopy(self._records)

    def path_for(self, profile=None):
        identity = self.db.install_id
        profile = self.db.active_profile_id if profile is None else profile
        if (not isinstance(identity,str) or not re.fullmatch(r"[0-9a-f]{32}",identity)
                or not isinstance(profile,str) or not re.fullmatch(r"default|[0-9a-f]{32}",profile)):
            raise ValueError("필터 세트를 저장할 프로필 정보가 올바르지 않습니다.")
        return self.db.state_file.with_name(f"named_filter_sets-{identity}-{profile}.json")

    @staticmethod
    def _unique_keys(pairs):
        out = {}
        for key,value in pairs:
            if key in out:
                raise ValueError("duplicate key")
            out[key] = value
        return out

    def _write(self, path, rows):
        payload = dict(version=1, records=rows)
        if len(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False).encode("utf8")) > MAX_BYTES:
            raise ValueError("필터 세트 파일이 너무 큽니다.")
        self.db._atomic_json(path,payload)

    def load(self, rows):
        self._records = normalize_records(rows)
        self.selection_changed()
        self.error = None
        # Initial profile hydration precedes reading the persistent install ID.
        if not self.db.install_id:
            return
        try:
            path = self.path_for()
            try:
                with path.open("rb") as file:
                    raw = file.read(MAX_BYTES+1)
            except FileNotFoundError:
                if self._records:
                    self._write(path,self._records)
                return
            if len(raw)>MAX_BYTES:
                raise ValueError("oversize")
            payload=json.loads(raw,object_pairs_hook=self._unique_keys)
            if (not isinstance(payload,dict) or set(payload)!={"version","records"}
                    or type(payload["version"]) is not int or payload["version"]!=1
                    or not isinstance(payload["records"],list)
                    or normalize_records(payload["records"])!=payload["records"]):
                raise ValueError("schema")
            self._records=payload["records"]
        except (OSError,ValueError,UnicodeError,RecursionError):
            # Never replace unreadable/newer/corrupt optional storage. Ordinary
            # profile/progress access remains available.
            self.error="필터 세트 파일을 읽거나 저장할 수 없습니다. 원본을 보존했습니다."

    def seed_new_profile(self, profile, rows):
        # An imported new UUID has no prior local sidecar. Stage it before
        # committing the profile; a failed profile write cannot expose it.
        rows=normalize_records(rows)
        if not rows:
            return None
        path=self.path_for(profile)
        if path.exists():
            raise ValueError("이미 존재하는 필터 세트 파일입니다.")
        self._write(path,rows)
        return path

    def _require_available(self):
        if self.error:
            raise ValueError(self.error)
        self.path_for()

    def selection_changed(self):
        self._active = self._undo = None
        self._generation += 1

    def selection(self):
        state = self.db.get_filter_state()
        return {k: sorted(set(state[k])) for k in KEYS}

    def missing(self, value):
        allowed = (self.groups, self.db._kibo_species, self.db._collect_items)
        return {k: sorted(set(value[k])-set(valid)) for k, valid in zip(KEYS, allowed)}

    def _validate(self, value):
        value = clean_selection(value)
        if any(self.missing(value).values()):
            raise ValueError("현재 지도에 없는 종류가 포함되어 있습니다. 선택을 수정하거나 새 세트를 저장하세요.")
        return value

    def _find(self, name):
        for row in self._records:
            if row["name"] == name:
                return row
        raise ValueError("저장한 필터 세트를 찾을 수 없습니다.")

    def _unique(self, name, except_name=None):
        name = clean_name(name)
        if any(r["name"] != except_name and r["name"].casefold() == name.casefold()
               for r in self._records):
            raise ValueError("이미 같은 이름의 필터 세트가 있습니다.")
        return name

    def _persist(self, rows):
        # A prior version may rewrite the progress JSON, but never this
        # independent profile-bound sidecar. Publish only after replace.
        self._require_available()
        self._write(self.path_for(),rows)
        self._records = rows
        self._generation += 1

    def view(self):
        with self.db.profile_access():
            selection = self.selection()
            active = self._active
            if active is not None and self._find(active)["filters"] != selection:
                active = None
            undo = self._undo is not None and self._undo[1] == selection
            return dict(records=self.export(), selection=selection, active=active, undo=undo,
                        token=(self.db.profile_revision,self._generation,selection), error=self.error)

    def check(self, token):
        if token != self.view()["token"]:
            raise ValueError("다른 곳에서 프로필 또는 필터를 변경했습니다. 최신 선택을 확인한 뒤 다시 시도하세요.")

    def save(self, name):
        with self.db.profile_access():
            if len(self._records) >= MAX_SETS:
                raise ValueError("필터 세트는 최대 24개까지 저장할 수 있습니다.")
            name = self._unique(name)
            self._persist(self.export()+[dict(name=name, filters=self._validate(self.selection()))])
            return name

    def rename(self, old, new):
        with self.db.profile_access():
            self._find(old)
            new = self._unique(new, old)
            if new == old:
                return new
            rows = self.export()
            for r in rows:
                if r["name"] == old:
                    r["name"] = new
            self._persist(rows)
            if self._active == old:
                self._active = new
            if self._undo is not None and self._undo[2] == old:
                self._undo = (*self._undo[:2],new)
            return new

    def delete(self, name):
        with self.db.profile_access():
            self._find(name)
            self._persist([r for r in self.export() if r["name"] != name])
            if self._active == name:
                self._active = None
            if self._undo is not None and self._undo[2] == name:
                self._undo = (*self._undo[:2],None)

    def apply(self, name):
        with self.db.profile_access():
            self._require_available()
            new = self._validate(self._find(name)["filters"])
            before = self._validate(self.selection())
            previous_active = self.view()["active"]
            if new != before:
                self.db.update_filters(**new)
                self._undo = (before,new,previous_active)
            self._active = name
            self._generation += 1

    def undo(self):
        with self.db.profile_access():
            self._require_available()
            if self._undo is None or self._undo[1] != self.selection():
                raise ValueError("되돌릴 수 있는 적용이 없습니다.")
            before, _, active = self._undo
            self.db.update_filters(**self._validate(before))
            self._undo = None
            self._active = active if any(r["name"]==active and r["filters"]==before for r in self._records) else None
            self._generation += 1

    def clear_active(self):
        with self.db.profile_access():
            self._active = None
            self._generation += 1
