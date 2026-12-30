"""Preview and create a separate local catalog snapshot, never mutate source or GPS."""
from pathlib import Path
import shutil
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
        route,_=rc.load_selected(current_root,current_index,key)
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
