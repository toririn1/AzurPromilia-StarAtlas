"""Local-only immutable route catalog; no network, GPU, app or profile dependencies."""
import hashlib
import json
import math
import re
import stat
from pathlib import Path

SCHEMA = "staratlas-private-route-v1"
INDEX = "staratlas-private-route-index-v1"
NATIVE = "staratlas-native-px-v1"
EXTENTS = {100000: 8192, 101000: 8192, 200000: 2048}
MAX_BYTES = 8 * 1024 * 1024
MAX_POINTS = 100_000
HEX = re.compile(r"^[0-9a-f]{64}$")

def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k] = v
    return result

def _parse_constant(value):
    raise ValueError("nonfinite JSON")

def _encode(obj):
    try:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except RecursionError as err:
        raise ValueError("JSON nesting too deep") from err

def _read(path, *, max_bytes=MAX_BYTES):
    if type(max_bytes) is not int or not 0 < max_bytes <= MAX_BYTES:
        raise ValueError("invalid byte limit")
    with path.open("rb") as f:
        raw = f.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("payload too large")
    try:
        return json.loads(raw, object_pairs_hook=_unique, parse_constant=_parse_constant)
    except RecursionError as err:
        raise ValueError("JSON nesting too deep") from err

def _str(obj, key, required=True, maximum=2048):
    v = obj.get(key, "")
    if not isinstance(v, str) or len(v) > maximum or (required and not v.strip()):
        raise ValueError("invalid " + key)
    return v

def _number(x):
    if type(x) is int:
        if abs(x) > 10**15:
            raise ValueError("coordinate exceeds bound")
    elif type(x) is not float or not math.isfinite(x) or abs(x) > 10**15:
        raise ValueError("invalid coordinate")
    # IEEE binary64 exact rational normalization; equal 1 and 1.0 hash alike.
    a, b = x.as_integer_ratio()
    return [a, b]

def _points(points):
    if not isinstance(points, list) or not points or len(points) > MAX_POINTS:
        raise ValueError("invalid point list")
    for p in points:
        if not isinstance(p, list) or len(p) != 2:
            raise ValueError("point must be [x,y]")
        for x in p:
            _number(x)
    return points

def _identity(source, route_id, version):
    return hashlib.sha256(_encode([source, route_id, version])).hexdigest()

def validate(route):
    """No normalization mutates an input. Unknown frame is retained, never GPS-ready."""
    if not isinstance(route, dict) or route.get("schema") != SCHEMA:
        raise ValueError("route schema")
    if set(route) - {"schema", "source", "route_id", "version", "name", "region", "coord_frame", "strokes", "provenance"}:
        raise ValueError("unknown route field")
    source = _str(route, "source", maximum=128)
    rid = _str(route, "route_id")
    version = _str(route, "version")
    name = _str(route, "name")
    area = route.get("region")
    if type(area) is not int or area not in EXTENTS:
        raise ValueError("unknown region")
    frame = _str(route, "coord_frame")
    prov = route.get("provenance")
    if not isinstance(prov, dict):
        raise ValueError("missing provenance")
    for key in ("url", "revision", "retrieved_at", "author", "rights"):
        _str(prov, key, required=key in {"url", "revision", "retrieved_at"})
    # Private local storage does not assert redistribution permission.
    if source == "ai-user-draft":
        if prov["url"] != "local://staratlas/ai-route":
            raise ValueError("AI route must use local provenance")
    elif source == "local-route-draft":
        if prov["url"] != "local://staratlas/easy-route":
            raise ValueError("Local route must use local provenance")
    elif not prov["url"].startswith(("https://", "http://")):
        raise ValueError("provenance URL")
    if route.get("strokes") is None or not isinstance(route["strokes"], list) or not 1 <= len(route["strokes"]) <= 10000:
        raise ValueError("invalid stroke list")
    count = 0
    geometry = []
    source_warnings = prov.get("source_warnings", [])
    if not isinstance(source_warnings, list) or any(not isinstance(w, str) or not w or len(w)>2048 for w in source_warnings):
        raise ValueError("invalid source warnings")
    warnings = list(source_warnings)
    if frame != NATIVE:
        warnings.append("unverified/native conversion required")
    for st in route["strokes"]:
        if not isinstance(st, dict) or set(st)-{"id","label","color","closed","points","points_map","map_frame","poi_ids"}:
            raise ValueError("invalid stroke fields")
        pts = _points(st.get("points"))
        count += len(pts)
        if count > MAX_POINTS:
            raise ValueError("point limit")
        closed = st.get("closed", None)
        if closed is not None and type(closed) is not bool:
            raise ValueError("invalid closed flag")
        # null means not declared by source. Never infer from endpoint duplication.
        for key in ("id", "label", "color"):
            _str(st, key, required=False)
        if "points_map" in st:
            _str(st, "map_frame")
            if len(_points(st["points_map"])) != len(pts):
                raise ValueError("raw/native count mismatch")
        elif "map_frame" in st:
            raise ValueError("map points required")
        if "poi_ids" in st:
            ids = st["poi_ids"]
            if not isinstance(ids,list) or len(ids)!=len(pts) or any(i is not None and type(i) not in (str,int) for i in ids):
                raise ValueError("invalid POI list")
        if frame == NATIVE and any(not 0 <= x < EXTENTS[area] for p in pts for x in p):
            if "outside native extent" not in warnings:
                warnings.append("outside native extent")
        geometry.append([closed, [[_number(x) for x in p] for p in pts]])
    geo_hash = hashlib.sha256(_encode([area, frame, geometry])).hexdigest()
    payload = _encode(route)
    if len(payload) > MAX_BYTES:
        raise ValueError("payload too large")
    return {"key": _identity(source,rid,version), "source":source,"route_id":rid,"version":version,"name":name,
            "region":area,"coord_frame":frame,"geometry_sha256":geo_hash,"payload_sha256":hashlib.sha256(payload).hexdigest(),
            "strokes":len(geometry),"vertices":count,"warnings":warnings,"provenance":prov}

def build_index(routes):
    """Explicit offline ingestion only. Duplicate identity = same payload or conflict."""
    entries = {}
    payloads = {}
    groups = {}
    for route in routes:
        entry = validate(route)
        key = entry["key"]
        if key in entries:
            if entry["payload_sha256"] != entries[key]["payload_sha256"]:
                raise ValueError("conflicting source/route/version; increment revision")
            continue
        entries[key] = entry
        payloads[key] = _encode(route)
        groups.setdefault(entry["geometry_sha256"], []).append(key)
    return {"schema": INDEX,"entries":entries,"exact_geometry_groups":{k:sorted(v) for k,v in groups.items()}}, payloads

def read_index(root):
    """Call only when catalog explicitly opened; no payload geometry read."""
    idx = _read(Path(root) / "index.json")
    if not isinstance(idx,dict) or idx.get("schema")!=INDEX or not isinstance(idx.get("entries"),dict):
        raise ValueError("index schema")
    return idx

def load_selected(root, index, key, *, max_bytes=MAX_BYTES):
    """Open exactly one bounded payload; reject path traversal, mismatch, tampering."""
    if not isinstance(key,str) or HEX.fullmatch(key) is None:
        raise ValueError("invalid index key")
    expected = index["entries"][key]
    path = Path(root) / "routes" / (key+".json")
    folder=Path(root).resolve()/"routes"
    if folder.resolve()!=folder or path.resolve().parent!=folder:
        raise ValueError("payload path escapes catalog")
    info=path.lstat()
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)):
        raise ValueError("invalid catalog payload path")
    route = _read(path,max_bytes=max_bytes)
    actual = validate(route)
    if actual != expected or actual["key"] != key:
        raise ValueError("index/payload mismatch")
    return route, actual

def preview(route):
    """Non-mutating selection preview. Do NOT pass result to legacy preset loader."""
    item = validate(route)
    return {"entry":item,"route":route,"native_previewable":not item["warnings"],
            "requires_boundary_review":True,"gps_import_implemented":False,
            "warning":"No clamping, resampling, joining, loop closure, or route activation performed."}
