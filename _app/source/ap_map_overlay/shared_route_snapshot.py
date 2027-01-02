"""Preview and create a separate local catalog snapshot, never mutate source or GPS."""
from pathlib import Path
import shutil
import json
import hashlib
import stat
import os
import tempfile
from . import route_catalog as rc

MAX_CATALOG_ROWS=1000
MAX_COMBINED_BYTES=64*1024*1024

def preview_changes(index, routes, *, exact_payload=False):
    entries=(index or {}).get("entries",{})
    add=[]; same=[]; conflict=[]; revised=[]
    prior_ids={(e["source"],e["route_id"]) for e in entries.values()}
    candidate={}
    for route in routes:
        entry=rc.validate(route)
        key=entry["key"]
        if key in candidate: raise ValueError("Duplicate route identity")
        candidate[key]=entry
        old=entries.get(key)
        if old is not None:
            # Same source identity, exact geometry, review flags and attribution means no
            # replacement: existing payload remains authoritative. This is not
            # a claim that independently captured provenance hashes match.
            identical=old.get("payload_sha256")==entry["payload_sha256"]
            # External-card refreshes keep their established metadata-tolerant
            # behavior. Own exported files require all roles, warps, raw
            # coordinates and provenance to match the complete canonical payload.
            equivalent=(not exact_payload and
                all(old.get(k)==entry.get(k) for k in ("geometry_sha256","source","route_id","version","name")) and
                all(old["provenance"].get(k)==entry["provenance"].get(k) for k in ("author","description")) and
                old.get("warnings")==entry.get("warnings"))
            if identical or equivalent:same.append(entry)
            else: conflict.append(entry)
        elif (entry["source"],entry["route_id"]) in prior_ids:
            revised.append((entry,route))
        else: add.append((entry,route))
    selected=add+revised
    if len(entries)+len(selected)>MAX_CATALOG_ROWS: raise ValueError("Catalog row limit")
    return {"add":add,"revised":revised,"same":same,"conflict":conflict}

def save_snapshot(parent, current_root, current_index, routes, *, expected, exact_payload=False):
    if preview_changes(current_index,routes,exact_payload=exact_payload)!=expected:
        raise ValueError("Preview changed")
    if current_root is not None and rc.read_index(current_root)!=current_index:
        raise ValueError("Current index changed since preview")
    if not (expected["add"] or expected["revised"]): raise ValueError("No new routes")
    all_routes=[]
    total=0
    for key,e in (current_index or {}).get("entries",{}).items():
        try:
            route,_=rc.load_selected(current_root,current_index,key)
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            return recover_snapshot(parent,current_root,current_index,routes,exact_payload=exact_payload)
        total+=len(rc._encode(route))
        if total>MAX_COMBINED_BYTES: raise ValueError("Catalog size limit")
        all_routes.append(route)
    for _,route in expected["add"]+expected["revised"]:
        total+=len(rc._encode(route))
        if total>MAX_COMBINED_BYTES: raise ValueError("Catalog size limit")
        all_routes.append(route)
    index,payloads=rc.build_index(all_routes)
    if len(rc._encode(index))>rc.MAX_BYTES: raise ValueError("Catalog index size limit")
    parent=Path(parent)
    if not parent.is_dir(): raise ValueError("Select an existing destination directory")
    dest=Path(tempfile.mkdtemp(prefix="StarAtlas-Imported-",dir=parent))
    try:
        (dest/"routes").mkdir()
        for key,raw in payloads.items():
            with (dest/"routes"/(key+".json")).open("xb") as f: f.write(raw)
        with (dest/"index.json").open("xb") as f: f.write(rc._encode(index))
        if rc.read_index(dest)!=index: raise ValueError("Catalog read-back mismatch")
    except Exception:
        shutil.rmtree(dest)
        raise
    return dest/"index.json"

def _catalog_folder(root):
    root=Path(root).resolve()
    folder=root/"routes"
    if folder.resolve()!=folder:
        raise ValueError("unsafe catalog path")
    return folder


def _read_payload(folder,key,info=None):
    if not isinstance(key,str) or rc.HEX.fullmatch(key) is None:
        raise ValueError("invalid catalog key")
    path=folder/(key+".json")
    if info is None:
        try:
            info=path.lstat()
        except FileNotFoundError:
            return None
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)):
        raise ValueError("invalid catalog payload path")
    with path.open("rb") as f:
        raw=f.read(rc.MAX_BYTES+1)
    if len(raw)>rc.MAX_BYTES:
        raise ValueError("catalog payload too large")
    return raw


def _payload_bytes(root,key):
    """Read a bounded payload inside the actual catalog directory."""
    return _read_payload(_catalog_folder(root),key)


def _matches(raw, entry, key):
    if raw is None:
        return False
    try:
        route=json.loads(raw,object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
        return rc.validate(route)==entry and entry.get("key")==key
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError,UnicodeError):
        return False


def _payload_intact(raw, entry, key):
    """Fast file-integrity check. Full route validation remains mandatory on use."""
    if raw is None or not isinstance(entry,dict):
        return False
    if hashlib.sha256(raw).hexdigest()!=entry.get("payload_sha256"):
        # Older noncanonical JSON can still be valid.
        return _matches(raw,entry,key)
    try:
        route=json.loads(raw,object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
        fields=("source","route_id","version","name","region","coord_frame","provenance")
        return (entry.get("key")==key and route.get("schema")==rc.SCHEMA and all(route.get(k)==entry.get(k) for k in fields)
                and rc._identity(route["source"],route["route_id"],route["version"])==key
                and len(route["strokes"])==entry["strokes"]
                and sum(len(s["points"]) for s in route["strokes"])==entry["vertices"])
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,UnicodeError):
        return False


def scan_snapshot(root,index):
    """Check local payloads even when the online list is unavailable."""
    entries=(index or {}).get("entries",{})
    if len(entries)>MAX_CATALOG_ROWS:
        raise ValueError("Catalog row limit")
    folder=_catalog_folder(root)
    # Windows directory enumeration already supplies non-following file attributes.
    # Avoid a separate filesystem stat for every indexed payload.
    files={}
    try:
        with os.scandir(folder) as listing:
            for count,item in enumerate(listing):
                if count>=10000:raise ValueError("Catalog directory limit")
                if item.name.endswith(".json") and item.name[:-5] in entries:
                    try:files[item.name[:-5]]=item.stat(follow_symlinks=False)
                    except OSError:pass
    except FileNotFoundError:
        pass
    broken={}
    total=0
    for key,entry in entries.items():
        try:
            raw=_read_payload(folder,key,files[key]) if key in files else None
        except (OSError,ValueError,TypeError,AttributeError):
            raw=None
        total+=len(raw) if raw is not None else 0
        if total>MAX_COMBINED_BYTES:
            raise ValueError("Catalog size limit")
        if _payload_intact(raw,entry,key):
            continue
        broken[key]=entry.get("route_id","") if isinstance(entry,dict) else ""
    return broken


def unmatched_versions(index, routes, broken):
    """A fetched workshop payload cannot reconstruct a different content hash."""
    entries=(index or {}).get("entries",{})
    result={}
    for route in routes:
        entry=rc.validate(route)
        if entry["source"]!="staratlas-workshop":continue
        for key in broken:
            old=entries.get(key,{})
            if (key!=entry["key"] and old.get("source")==entry["source"]
                    and old.get("route_id")==entry["route_id"]):
                result[key]=entry["key"]
    return result


def needs_recovery(index, routes, broken, changes):
    if {e["key"] for e in changes["same"]}&broken.keys():return True
    allowed={e["key"] for e in changes["same"]}|{e["key"] for e,_ in changes["add"]+changes["revised"]}
    prior=(index or {}).get("unmatched_workshop_versions",{})
    if not isinstance(prior,dict):prior={}
    return any(v in allowed and prior.get(k)!=v for k,v in unmatched_versions(index,routes,broken).items())


def known_unmatched(index, broken):
    entries=(index or {}).get("entries",{})
    saved=(index or {}).get("unmatched_workshop_versions",{})
    if not isinstance(saved,dict):return {}
    return {k:v for k,v in saved.items() if isinstance(v,str) and k in broken and v in entries
            and v not in broken and entries[k].get("source")==entries[v].get("source")=="staratlas-workshop"
            and entries[k].get("route_id")==entries[v].get("route_id")}


def recover_snapshot(parent,current_root,current_index,routes,broken_keys=None,*,exact_payload=False):
    """Create a separate snapshot, retaining every unrepaired entry and raw file.

    Only a matching, validated identity can repair a damaged payload. Unsafe
    paths and oversized files abort the transaction rather than being dropped.
    The original catalog is never modified.
    """
    if rc.read_index(current_root)!=current_index:
        raise ValueError("Catalog changed")
    entries=dict(current_index["entries"])
    if len(entries)>MAX_CATALOG_ROWS:
        raise ValueError("Catalog row limit")
    payloads={}
    damaged={}
    total=0
    for key,entry in entries.items():
        raw=_payload_bytes(current_root,key)
        if raw is not None:
            total+=len(raw)
            payloads[key]=raw
        if total>MAX_COMBINED_BYTES:
            raise ValueError("Catalog size limit")
        if not _matches(raw,entry,key):
            damaged[key]=entry
    changes=preview_changes(current_index,routes,exact_payload=exact_payload)
    accepted=changes["add"]+changes["revised"]
    same={e["key"] for e in changes["same"]}
    for route in routes:
        entry=rc.validate(route)
        key=entry["key"]
        if key in damaged and key in same:
            accepted.append((entry,route))
    saved=current_index.get("unmatched_workshop_versions",{})
    unmatched=dict(saved) if isinstance(saved,dict) else {}
    candidates=unmatched_versions(current_index,routes,damaged)
    allowed={e["key"] for e,_ in accepted}|same
    unmatched.update({k:v for k,v in candidates.items() if v in allowed})
    if not accepted and unmatched==current_index.get("unmatched_workshop_versions",{}):
        raise ValueError("복구하거나 추가할 수 있는 지도 없음 · 기존 목록 유지")
    for entry,route in accepted:
        key=entry["key"]
        raw=rc._encode(route)
        total+=len(raw)-len(payloads.get(key,b""))
        if total>MAX_COMBINED_BYTES:
            raise ValueError("Catalog size limit")
        entries[key]=entry
        payloads[key]=raw
        damaged.pop(key,None)
    unmatched={k:v for k,v in unmatched.items() if k in damaged and v in entries
               and entries[k].get("source")==entries[v].get("source")=="staratlas-workshop"
               and entries[k].get("route_id")==entries[v].get("route_id") and v not in damaged}
    groups={}
    for key,entry in entries.items():
        digest=entry.get("geometry_sha256")
        if not isinstance(digest,str) or rc.HEX.fullmatch(digest) is None:
            raise ValueError("Invalid catalog geometry")
        groups.setdefault(digest,[]).append(key)
    index={**current_index,"entries":entries,
           "exact_geometry_groups":{k:sorted(v) for k,v in groups.items()}}
    if unmatched:index["unmatched_workshop_versions"]=unmatched
    else:index.pop("unmatched_workshop_versions",None)
    if len(rc._encode(index))>rc.MAX_BYTES:
        raise ValueError("Catalog index size limit")
    parent=Path(parent)
    if not parent.is_dir():
        raise ValueError("Select an existing destination directory")
    dest=Path(tempfile.mkdtemp(prefix="StarAtlas-Imported-",dir=parent))
    try:
        (dest/"routes").mkdir()
        for key,raw in payloads.items():
            with (dest/"routes"/(key+".json")).open("xb") as f:
                f.write(raw)
        with (dest/"index.json").open("xb") as f:
            f.write(rc._encode(index))
        if rc.read_index(dest)!=index:
            raise ValueError("Catalog read-back mismatch")
        for key in entries.keys()-damaged.keys():
            rc.load_selected(dest,index,key)
        if rc.read_index(current_root)!=current_index:
            raise ValueError("Catalog changed")
    except Exception:
        shutil.rmtree(dest)
        raise
    return dest/"index.json"
