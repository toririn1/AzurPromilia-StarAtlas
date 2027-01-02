"""Portable catalog discovery; no copying, scanning or network access."""
import os
from pathlib import Path
from . import app_meta,route_catalog

def default_catalog_candidates():
    env=os.environ.get("AP_DEFAULT_ROUTE_CATALOG","")
    roots=(app_meta.state_dir()/"route_catalog",app_meta.state_dir().parent/"route_catalog",app_meta.resource_root()/"route_catalog")
    paths=([Path(env)] if env else [])+[r/"index.json" for r in roots]
    return tuple(str(p) for p in dict.fromkeys(paths) if p.is_absolute() and p.name=="index.json" and p.is_file())

def default_catalog_index():
    for value in default_catalog_candidates():
        try:route_catalog.read_index(Path(value).parent)
        except (OSError,ValueError,TypeError,KeyError,RecursionError):continue
        return value
    return ""
