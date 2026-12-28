"""Offline regional aggregate proof planner. Pure function: no files, game, network, or state writes."""
from collections import Counter,defaultdict
from math import isfinite

# Region-exploration goals use category names distinct from overlay filters.
# Only one-time goals with exact self completionKeys are eligible here.
CATEGORY_MAP = {
    "puzzle": frozenset(("kibo_puzzle",)),
    "challenge": frozenset(("challenge","exploration_challenge","puzzle_thunder","playable")),
    "wumi": frozenset(("wumi",)),
    "astral": frozenset(("astraxiom",)),
    "teleport": frozenset(("teleport",)),
    "photo": frozenset(("viewpoint",)),
}
# Excluded: bosses (respawn / incomplete keys), facilities (not loaded), species-level starlinks.
def region_plan(doc, overlay_catalog, observation, *, actual_goal_table_sha256, existing_done=(), existing_undone=(), version_confirmed=False):
    """Return candidates only, never auto-apply. Explicit region goals, not polygon membership."""
    if not isinstance(observation,dict):
        raise ValueError("invalid observation")
    area=observation.get("area_id"); reg=observation.get("region_id")
    counts=observation.get("counts")
    evidence=observation.get("evidence_ref")
    table_hash=observation.get("goal_table_sha256")
    if (type(area) is not int or type(reg) is not int or not isinstance(counts,dict) or
        not isinstance(evidence,str) or not evidence or not isinstance(table_hash,str) or
        len(table_hash)!=64 or any(c not in "0123456789abcdef" for c in table_hash)):
        raise ValueError("missing source provenance")
    if actual_goal_table_sha256!=table_hash:
        raise ValueError("goal table source hash mismatch")
    maps=doc.get("maps",{})
    regions=maps.get(f"tc-{area}",[])
    matches=[r for r in regions if r.get("id")==reg]
    if len(matches)!=1:
        raise ValueError("region unknown or ambiguous")
    sr=matches[0]
    if observation.get("source_region_name")!=sr.get("name"):
        raise ValueError("source region identity mismatch")
    groups=defaultdict(list)
    for g in sr.get("goals",[]):
        groups[g.get("category")].append(g)
    # Cross-region point/goal collisions are checked globally across areas.
    all_members=Counter()
    all_goal_keys=Counter()
    for aid, rr in maps.items():
        for rr1 in rr:
            for g in rr1.get("goals",[]):
                all_goal_keys[g.get("key")]+=1
                for p in g.get("points",[]):
                    all_members[p.get("id")]+=1
    results=[]; candidates=[]
    for cat,pair in counts.items():
        def report(status,reason,**kw):
            results.append({"category":cat,"observed":pair,"status":status,"reason":reason,**kw})
        if not (isinstance(pair,(tuple,list)) and len(pair)==2 and all(type(x) is int for x in pair) and 0<=pair[0]<=pair[1] and pair[1]>0):
            report("rejected","ill-formed counts");continue
        n,total=pair
        goals=groups.get(cat,[])
        if len(goals)!=total:
            report("held","goal denominator mismatch or category not enumerated",local_total=len(goals));continue
        if n not in (0,total):
            report("aggregate_only","partial counts cannot identify individual points",local_total=len(goals));continue
        if cat not in CATEGORY_MAP:
            report("aggregate_only","unsupported, species-level or repeatable category",local_total=len(goals));continue
        staged=[]; failure=None
        for goal in goals:
            pts=goal.get("points",[])
            if len(pts)!=1 or all_goal_keys[goal.get("key")]!=1:
                failure="goal is not unique one-to-one";break
            p=pts[0]; pid=p.get("id"); q=overlay_catalog.get(pid)
            if not isinstance(pid,str) or not pid or all_members[pid]!=1 or p.get("completionKeys")!=[pid]:
                failure="non-unique point or missing exact completion key";break
            marker_cat=p.get("marker",{}).get("category")
            if not isinstance(q,dict) or q.get("id")!=pid or q.get("area_id")!=area or q.get("category")!=marker_cat or marker_cat not in CATEGORY_MAP[cat]:
                failure="overlay point identity or category mismatch";break
            c1=p.get("game"); c2=q.get("world_xyz")
            if not (isinstance(c1,(list,tuple)) and isinstance(c2,(list,tuple)) and len(c1)==len(c2)==3 and all(type(v) in (int,float) and isfinite(v) for v in (*c1,*c2)) and max(abs(a-b) for a,b in zip(c1,c2))<=.00001):
                failure="exact overlay coordinate mismatch";break
            if (n==total and pid in existing_undone) or (n==0 and pid in existing_done):
                failure="conflict with prior individual status";break
            if (n==total and pid in existing_done) or (n==0 and pid in existing_undone):
                continue
            staged.append({"poi_id":pid,"goal_key":goal["key"],"area_id":area,"region_id":reg,
                           "category":q["category"],"region_goal_category":cat,
                           "world_xyz":list(c2),"evidence_class":"regional_aggregate_proof",
                           "evidence_ref":evidence,"goal_table_sha256":table_hash,
                           "observed_count":n,"observed_total":total,
                           "completed":n==total,"source":"regional_aggregate",
                           "state":"candidate_done" if n==total else "candidate_not_completed",
                           "individually_seen":False})
        if failure:
            report("held",failure,local_total=len(goals));continue
        status="review_ready" if version_confirmed else "version_review_required"
        report(status,"full or zero count + one-to-one exact goal join",local_total=len(goals),candidate_count=len(staged))
        candidates.extend(staged)
    return {"mode":"dry_run_no_writes","version_confirmed":bool(version_confirmed),
            "region_id":reg,"area_id":area,"results":results,"candidates":candidates,
            "state_counts":dict(Counter(c["state"] for c in candidates))}
