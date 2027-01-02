"""Guarded manual swap and recovery core. No currently approved activation edge.

This module is intended for a separately trusted coordinator outside the
installation. It deliberately does not launch a process or clear a successful
swap's pending barrier: real runtime/startup readiness is not yet integrated.
"""
from pathlib import Path
import hashlib,json,os,shutil,tempfile,uuid
import clean_manual as cm
import manual_update_prepare as prep
import manual_update_gate as gate
import manual_update_data as local
import manual_update_lifecycle as lifecycle

# Neither exact R3 nor the sealed next preview has the required writer lease.
# Only an independently reviewed guarded release pair may populate this table.
_GUARDED_EDGES=frozenset()
# Reviewed complete runtime inventory digests, keyed by approved runtime+lock.
# Empty until an independently verified guarded package/runtime exists.
_RUNTIME_INVENTORIES={}
MAX_STATE=128*1024**2
MAX_ENTRIES=4096
MAX_JOURNAL=2*1024**2
class Hold(ValueError):pass
def require(v,msg):
    if not v:raise Hold(msg)
def _pair():
    o,n=prep._OLD,prep._NEW
    require((o.archive_sha256,n.archive_sha256) in _GUARDED_EDGES,"Source/target release pair lacks verified native writer/activation protocol")
    require((o.lock_sha256,o.resource_sha256,o.runtime_sha256)==(n.lock_sha256,n.resource_sha256,n.runtime_sha256),"Incompatible release pins")
    return o,n
def _digest(p,cap):
    cm.chain(p);require(cm.plain(p) and p.is_file(),"Nonregular file")
    h=hashlib.sha256();size=0
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):
            size+=len(b);require(size<=cap,"File size limit");h.update(b)
    return [size,h.hexdigest()]
def snapshot(root):
    root=cm.chain(root);require(root.is_dir(),"Missing state")
    rows={};dirs=[];todo=[root];count=0;size=0;seen=set()
    while todo:
        d=todo.pop()
        with os.scandir(d) as entries:
            for ent in entries:
                p=Path(ent.path);name=p.relative_to(root).as_posix();cm.relpath(name)
                count+=1;require(count<=MAX_ENTRIES and cm.plain(p),"State link/count limit")
                require(name.casefold() not in seen,"State path collision");seen.add(name.casefold())
                if ent.is_dir(follow_symlinks=False):dirs.append(name);todo.append(p)
                else:
                    require(ent.is_file(follow_symlinks=False),"Nonregular state")
                    row=_digest(p,MAX_STATE-size);size+=row[0];rows[name]=row
    return {"files":rows,"dirs":sorted(dirs),"size":size}
def _backup(src,dst,expected):
    dst.mkdir()
    for n in expected["dirs"]:(dst/n).mkdir(parents=True,exist_ok=True)
    for n,(size,h) in expected["files"].items():
        a=cm.safe(src,cm.relpath(n));b=cm.safe(dst,cm.relpath(n));b.parent.mkdir(parents=True,exist_ok=True)
        with a.open("rb") as i,b.open("xb") as o:
            total=0
            for chunk in iter(lambda:i.read(1024*1024),b""):
                total+=len(chunk);require(total<=size,"State changed during backup");o.write(chunk)
            o.flush();os.fsync(o.fileno())
    require(snapshot(dst)==expected and snapshot(src)==expected,"State backup mismatch")
def _atomic(path,obj):
    data=json.dumps(obj,sort_keys=True,separators=(",",":")).encode()
    require(len(data)<=MAX_JOURNAL,"Journal limit")
    # Exclusive unique file; retain incomplete temporary journal on failure.
    tmp=path.with_name(".journal-"+uuid.uuid4().hex)
    with tmp.open("xb") as f:f.write(data);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def _move(a,b):
    cm.chain(a);cm.chain(b)
    require(os.path.lexists(a) and not os.path.lexists(b),"Rename conflict")
    a.rename(b)
def _step(label,fn):
    # Fault injection tests replace this boundary; no production fault flags.
    fn()
def _data(app,name):return app/"StarAtlas-Manual"/name
def _state(app):return _data(app,"state")
def _app_pin(app,old,new):
    if not os.path.lexists(app):return None
    cm.chain(app);require(app.is_dir(),"Unknown app slot")
    raw=prep._read(app/cm.MANIFEST,MAX_JOURNAL)
    pin=old if prep.sha(raw)==old.manifest_sha256 else new if prep.sha(raw)==new.manifest_sha256 else None
    require(pin is not None,"Unknown app manifest")
    rows=prep._manifest(raw,pin);source=app/"source";installed=app/"StarAtlas-Manual"
    allowed={str(e.path) for e,_ in rows}
    require(prep._regular_tree(source)==allowed,"Unknown source entries")
    for e,_ in rows:cm.copy_exact(cm.safe(source,e.path),e)
    require(prep._read(installed/cm.MANIFEST,MAX_JOURNAL)==raw,"Installed manifest mismatch")
    receipt=cm.validate(installed)
    require(prep._regular_tree(installed,skip_state=True)==allowed|set(receipt["resources"])|{cm.MANIFEST,cm.RECEIPT,".manual-python-path.txt"},"Unknown program-local data")
    # App envelope also exact: no unsupported user files outside installed/state.
    require(set(p.name for p in app.iterdir())=={"source","StarAtlas-Manual",cm.MANIFEST,"PORTABLE-README-KO.txt","launcher-source"},"Unknown app envelope")
    return pin
def _exe_pin(path,old,new):
    if not os.path.lexists(path):return None
    digest=prep.sha(prep._read(path,1024**2))
    require(digest in (old.exe_sha256,new.exe_sha256),"Unknown executable slot")
    return old if digest==old.exe_sha256 else new
def _runtime(root,pin):
    r=root/"_runtime"
    require(prep._read(r/"ready.txt",1024)==(pin.runtime_sha256+"\n"+pin.lock_sha256+"\n").encode() and cm.chain(r/"python/python.exe").is_file(),"Runtime marker mismatch")
def _strict_json(raw):
    def pairs(items):
        result={}
        for k,v in items:
            require(k not in result,"Duplicate JSON field")
            result[k]=v
        return result
    return json.loads(raw,object_pairs_hook=pairs,
        parse_constant=lambda _: (_ for _ in ()).throw(Hold("Invalid JSON constant")))

def _load(root,archive):
    return _load_slots(root,archive,root/gate.PENDING,inspection=False)

def _load_slots(root,archive,evidence,*,inspection=False):
    """Shared verification; inspection may compare changed data, never mutate."""
    old,new=_pair()
    files=prep._archive(archive,new)
    pending=cm.chain(evidence);require(pending.is_dir(),"Missing recovery directory")
    j=_strict_json(prep._read(pending/"journal.json",MAX_JOURNAL))
    require(type(j) is dict and set(j)=={"schema","id","old","new","stage","data","phase"} and j["schema"]=="staratlas-manual-swap-v2" and j["old"]==old.archive_sha256 and j["new"]==new.archive_sha256 and j["phase"] in ("pending","swapped","rolled-back"),"Unknown journal")
    import re
    require(isinstance(j["id"],str) and re.fullmatch(r"[0-9a-f]{32}",j["id"]),"Invalid transaction ID")
    require(isinstance(j["stage"],str) and re.fullmatch(r"\.staratlas-prepare-ready-[A-Za-z0-9_-]+",j["stage"]),"Unknown stage")
    stage=cm.chain(root.parent/j["stage"]);require(stage.is_dir(),"Missing stage")
    require(isinstance(j["data"],dict) and "state" in j["data"] and set(j["data"])<=set(local.LOCAL_DIRS),"Unknown local data set")
    total=0;count=0
    for name,expected in j["data"].items():
        actual=snapshot(pending/(name+"-backup"))
        require(json.dumps(actual,sort_keys=True)==json.dumps(expected,sort_keys=True),"Backup mismatch: "+name)
        total+=actual["size"];count+=len(actual["files"])+len(actual["dirs"])
    require(total<=MAX_STATE and count<=MAX_ENTRIES,"Combined backup limit")
    require(all(not os.path.lexists(pending/(n+"-backup")) for n in local.LOCAL_DIRS if n not in j["data"]),"Unexpected backup")
    _runtime(root,old)
    # Verify identities independent of recorded phase. Root and all retained
    # slots must contain one old and one target version.
    apps={p:_app_pin(p,old,new) for p in (root/"_app",pending/"old-app",stage/"_app")}
    exes={p:_exe_pin(p,old,new) for p in (root/"StarAtlas.exe",pending/"old.exe",stage/"launcher.payload")}
    require(list(apps.values()).count(old)==list(apps.values()).count(new)==1 and list(exes.values()).count(old)==list(exes.values()).count(new)==1,"Ambiguous version slots")
    require(apps[pending/"old-app"] in (None,old) and apps[stage/"_app"] in (None,new) and exes[pending/"old.exe"] in (None,old) and exes[stage/"launcher.payload"] in (None,new),"Wrong slot")
    # Relaxed comparison is confined to a fully identified final root.
    # A partial swap still uses the original byte-exact data proof.
    final_pin=new if j["phase"]=="swapped" else old if j["phase"]=="rolled-back" else None
    compare_latest=inspection and final_pin is not None and apps[root/"_app"]==final_pin and exes[root/"StarAtlas.exe"]==final_pin
    locations={}
    for name in local.LOCAL_DIRS:
        loc=[p for p,v in apps.items() if v is not None and os.path.lexists(_data(p,name))]
        if compare_latest:
            require(len(loc)<=1 and all(p==root/"_app" for p in loc),"Ambiguous latest local data: "+name)
            if loc:locations[name]=loc[0]
            continue
        if name not in j["data"]:
            require(not loc,"Unexpected local directory: "+name);continue
        require(len(loc)==1 and snapshot(_data(loc[0],name))==j["data"][name],"Local data changed or ambiguous: "+name)
        locations[name]=loc[0]
    # Compare target package envelope bytes to the trusted archive as well.
    target=next(p for p,v in apps.items() if v==new)
    for n,b in files.items():
        if n.startswith("_app/"):require(prep._read(target/n[len("_app/"):],len(b))==b,"Target package envelope modified")
    local.verify_binding(root,target/"StarAtlas-Manual")
    return pending,stage,j,old,new,apps,exes,locations

def begin_swap(root,archive,stage,*,consent=False,authorize=lambda:None):
    """Swap only a future approved guarded edge; keep launch barrier afterward."""
    require(consent is True,"Explicit update consent required")
    old,new=_pair()
    root=gate.root_identity(root);stage=cm.chain(stage)
    with gate.coordinator_lease(root):
        require(not gate.pending_exists(root),"Recovery pending")
        authorize()
        prep.verify_prepared(root,archive,stage)
        lifecycle.require_no_stale_instance(root/"_app/StarAtlas-Manual")
        data={n:snapshot(_data(root/"_app",n)) for n in local.LOCAL_DIRS if os.path.lexists(_data(root/"_app",n))}
        require("state" in data,"Missing state")
        total=sum(v["size"] for v in data.values())
        require(total<=MAX_STATE and sum(len(v["files"])+len(v["dirs"]) for v in data.values())<=MAX_ENTRIES,"Combined local data limit")
        require(shutil.disk_usage(root).free>=prep.RESERVE+total+16*1024**2,"Local data backup reserve")
        ident=uuid.uuid4().hex;draft=root/(".staratlas-update-draft-"+ident)
        draft.mkdir()
        for n,expected in data.items():_backup(_data(root/"_app",n),draft/(n+"-backup"),expected)
        j={"schema":"staratlas-manual-swap-v2","id":ident,"old":old.archive_sha256,"new":new.archive_sha256,"stage":stage.name,"data":data,"phase":"pending"}
        _atomic(draft/"journal.json",j)
        pending=root/gate.PENDING
        # Publishing the barrier precedes every mutation of installed files.
        _step("publish",lambda:_move(draft,pending))
        _load(root,archive)
        _step("park-app",lambda:_move(root/"_app",pending/"old-app"))
        _step("new-app",lambda:_move(stage/"_app",root/"_app"))
        for n in local.LOCAL_DIRS:
            if n in data:_step(n,lambda:_move(_data(pending/"old-app",n),_data(root/"_app",n)))
        _step("park-exe",lambda:_move(root/"StarAtlas.exe",pending/"old.exe"))
        _step("new-exe",lambda:_move(stage/"launcher.payload",root/"StarAtlas.exe"))
        _load(root,archive)
        _step("mark-swapped",lambda:_atomic(pending/"journal.json",{**j,"phase":"swapped"}))
        # No successful start claim, no marker removal, no restart. The
        # independently tested native startup/health protocol is still absent.
        return "swapped-launch-blocked"

def _runtime_inventory(root):
    """Complete bounded read-only identity, not just an executable or ready marker."""
    root=cm.chain(root);require(root.is_dir(),"Runtime absent")
    rows={};seen=set();todo=[root];total=0
    while todo:
        d=todo.pop()
        with os.scandir(d) as it:
            for item in it:
                p=Path(item.path);n=p.relative_to(root).as_posix();cm.relpath(n)
                require(len(seen)<50000 and n.casefold() not in seen and cm.plain(p),"Runtime path/count collision")
                seen.add(n.casefold())
                if item.is_dir(follow_symlinks=False):
                    rows[n]=None;todo.append(p)
                else:
                    require(item.is_file(follow_symlinks=False),"Runtime nonregular file")
                    row=_digest(p,2*1024**3-total);total+=row[0];rows[n]=row
    return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def start_approved(root,archive,*,consent=False,offline_map=False,authorize=lambda:None):
    """Future trusted external helper entry. No caller-chosen script/runtime/hash."""
    require(consent is True,"Explicit startup consent required")
    require(type(offline_map) is bool,"Invalid offline option")
    _pair()
    root=gate.root_identity(root)
    require(not Path(__file__).resolve().is_relative_to(root),"Recovery helper must be outside swapped root")
    with gate.coordinator_lease(root):
        from manual_update_admission import rollback_fenced,TrialSpec,_trial_locked
        require(not rollback_fenced(root),"Startup already attempted")
        authorize()
        pending,stage,j,old,new,apps,exes,loc=_load(root,archive)
        require(j["phase"]=="swapped" and apps[root/"_app"]==new and exes[root/"StarAtlas.exe"]==new and all(p==root/"_app" for p in loc.values()),"Swap not confirmed")
        approved=_RUNTIME_INVENTORIES.get((new.archive_sha256,new.runtime_sha256,new.lock_sha256))
        require(type(approved) is tuple and len(approved)==2,"No independently reviewed runtime inventory")
        rt=root/"_runtime"
        require(_runtime_inventory(rt)==approved[0],"Runtime inventory mismatch")
        installed=root/"_app/StarAtlas-Manual"
        local.verify_binding(root,installed)
        rows=prep._manifest(prep._read(installed/cm.MANIFEST,MAX_JOURNAL),new)
        code={str(e.path):e for e,_ in rows}
        name="manual_update_bootstrap.py"
        require(name in code,"Approved package lacks startup bootstrap")
        executable=rt/"python/python.exe"
        require(_digest(executable,32*1024**2)[1]==approved[1],"Runtime executable mismatch")
        spec=TrialSpec(executable,approved[1],installed/name,code[name].sha256,new.manifest_sha256,offline_map=offline_map)
        authorize()
        return _trial_locked(root,spec,j["id"],timeout=25.0)

def rollback(root,archive,*,consent=False,expected_transaction=None):
    """Recover interrupted or unlaunched swap; refuse changed/ambiguous state."""
    require(consent is True,"Explicit recovery consent required")
    _pair();root=gate.root_identity(root)
    with gate.coordinator_lease(root):
        return _rollback_locked(root,archive,expected_transaction=expected_transaction)

def _rollback_locked(root,archive,*,expected_transaction=None):
    """Internal exact rollback, caller holds both coordinator leases."""
    from manual_update_admission import rollback_fenced
    require(not rollback_fenced(root),"Startup attempted; preserve latest local data and recovery evidence")
    pending,stage,j,old,new,apps,exes,loc=_load(root,archive)
    require(expected_transaction is None or expected_transaction==j["id"],"Recovery transaction changed")
    oldapp=next(p for p,v in apps.items() if v==old)
    for n,location in loc.items():
        if location!=oldapp:_step("restore-"+n,lambda:_move(_data(location,n),_data(oldapp,n)))
    if apps[root/"_app"]==new:_step("park-target",lambda:_move(root/"_app",stage/"_app"))
    if oldapp!=root/"_app":_step("restore-app",lambda:_move(oldapp,root/"_app"))
    if exes[root/"StarAtlas.exe"]==new:_step("park-target-exe",lambda:_move(root/"StarAtlas.exe",stage/"launcher.payload"))
    if exes[pending/"old.exe"]==old:_step("restore-exe",lambda:_move(pending/"old.exe",root/"StarAtlas.exe"))
    _,_,_,_,_,aa,ee,ll=_load(root,archive)
    require(aa[root/"_app"]==old and ee[root/"StarAtlas.exe"]==old and all(p==root/"_app" for p in ll.values()),"Rollback verification failed")
    _step("mark-rollback",lambda:_atomic(pending/"journal.json",{**j,"phase":"rolled-back"}))
    # Preserve verified backup and evidence, never delete a recovery slot.
    _step("archive-recovery",lambda:_move(pending,root/(".staratlas-update-rolled-back-"+j["id"])))
    return "rolled-back"
