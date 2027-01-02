"""Kind-level inventory for static preview candidates. Counts are habitat locations."""
from collections import Counter

UNKNOWN_KIBO="__unknown_kibo__"

def keys_for(p,group):
    if group=="kibo":
        return tuple(dict.fromkeys(p.species)) or (UNKNOWN_KIBO,)
    if group=="collect":
        return (p.name,)
    return ()

def inventory(db,points,group):
    counts=Counter(key for p in points for key in keys_for(p,group))
    rows=[]
    for key,count in counts.items():
        if group=="kibo":
            label=db.kibo_display_label(key) if key!=UNKNOWN_KIBO else "종류 미확인"
            url=db._kibo_species.get(key,{}).get("icon_url","/assets/icon/kibo.png")
        else:
            item=db._collect_items.get(key,{})
            label=next((p.name_ko or p.name for p in points if p.name==key),key)
            url=item.get("icon_url","")
        rows.append((key,label,count,url))
    return sorted(rows,key=lambda row:(-row[2],row[1],row[0]))

def filtered_points(points,group,selected):
    if not selected:return tuple(points)
    return tuple(p for p in points if selected.intersection(keys_for(p,group)))
