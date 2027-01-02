"""Read-only recovery report for a separately trusted external helper.

No product activation, PID-based unlock, automatic retry, or post-start restore.
Only an exact reviewed pair with a fully verified pre-admission journal can
offer the existing rollback operation. Reports contain counts, not user data.
"""
from pathlib import Path
import hashlib,json,os,re
import clean_manual as cm
import manual_update_gate as gate
import manual_update_coordinator as c
import manual_update_admission as a
import manual_update_data as local
import manual_update_prepare as prep

MARKERS=(a.INTENT,a.GRANT,a.CONSUMED,a.ABORT,a.READY)
ACCEPTED=".staratlas-update-accepted-"
ROLLED=".staratlas-update-rolled-back-"
MESSAGES={
    "unapproved":"검토된 업데이트 버전 쌍이 아닙니다. 복구 자료를 그대로 보관하세요.",
    "busy":"앱 또는 복구 도구가 실행 중입니다. 정상 종료 후 다시 확인하세요.",
    "unverified":"복구 자료의 무결성 또는 위치를 확인하지 못했습니다. 파일을 변경하지 마세요.",
    "no-pending":"대기 중인 복구가 없습니다. 보관 기록은 해당 작업 번호로 확인하세요.",
    "pre-admission":"새 앱의 시작 시도 전이며 기존 기록이 일치합니다. 원래 버전 복구를 선택할 수 있습니다.",
    "intent-only":"시작 시도가 기록되었습니다. 최신 기록과 백업을 모두 보관하세요.",
    "grant-issued":"시작 권한이 발급되었습니다. 자동 재시작이나 이전 버전 덮어쓰기를 금지합니다.",
    "child-admitted":"신규 앱이 시작 권한을 사용했습니다. 최신 기록과 백업을 보관하세요.",
    "ready-interrupted":"시작 확인 기록은 있으나 전환 보관이 완료되지 않았습니다. 자동 해제하지 마세요.",
    "aborted":"시작 실패 또는 중단 기록이 있습니다. 최신 기록과 백업을 모두 보관하세요.",
    "archived-ready":"시작 확인 후 복구 자료가 보관된 상태입니다. 현재 앱의 실행 상태를 뜻하지는 않습니다.",
    "archived-legacy":"이전 방식의 보관 기록입니다. 시작 확인 증거가 남아 있지 않아 성공을 재확인할 수 없습니다.",
    "archived-rollback":"이전 버전 복구 자료가 보관된 상태입니다. 현재 기록을 변경하지 않습니다.",
}
def _report(status,*,transaction=None,changes=None,receipt=None,rollback=False):
    return {"schema":"manual-recovery-report-v1","status":status,
        "transaction":transaction,"message":MESSAGES[status],
        "latest_vs_backup":changes,"ready_observation":receipt,
        "actions":["keep-data"]+(["rollback-before-start"] if rollback else []),
        "automatic_retry":False,"automatic_rollback":False}

def _id(v):
    c.require(type(v) is str and re.fullmatch(r"[0-9a-f]{32}",v) is not None,"Invalid transaction")
    return v

def _external(root):
    c.require(not Path(__file__).resolve().is_relative_to(root),"Use the independent recovery helper")

def _evidence(root,transaction):
    pending=root/gate.PENDING
    if transaction is not None:_id(transaction)
    if os.path.lexists(pending):
        # Pending dominates; do not inspect an unrelated historical archive
        # while a current transition is unresolved.
        return pending,"pending"
    if transaction is None:return None,None
    choices=[(root/(prefix+transaction),kind) for prefix,kind in ((ACCEPTED,"accepted"),(ROLLED,"rolled-back"))]
    found=[(p,k) for p,k in choices if os.path.lexists(p)]
    c.require(len(found)<=1,"Ambiguous archive")
    return found[0] if found else (None,None)

def _records(evidence,j,new):
    records={n:a._read(evidence/n) for n in MARKERS if os.path.lexists(evidence/n)}
    if not records:return records
    intent=records.get(a.INTENT)
    c.require(type(intent) is dict and set(intent)=={"schema","transaction","manifest","commitment"}
        and intent["schema"]=="manual-admission-v1" and intent["transaction"]==j["id"]
        and intent["manifest"]==new.manifest_sha256,"Unverified intent")
    a._hex(intent["commitment"],64)
    c.require(j["phase"]=="swapped" and not (a.GRANT in records and a.CONSUMED in records),"Ambiguous startup record")
    for name in (a.GRANT,a.CONSUMED):
        if name not in records:continue
        record=records[name]
        c.require(type(record) is dict and type(record.get("pid")) is int and 0<record["pid"]<=0xffffffff and record=={**intent,"pid":record["pid"]},"Unverified grant")
    if a.ABORT in records:
        c.require(records[a.ABORT]=={"schema":"manual-admission-abort-v1","transaction":j["id"]},"Unverified abort")
    if a.READY in records:
        c.require(a.CONSUMED in records and records[a.READY]=={**records[a.CONSUMED],"schema":"manual-ready-observed-v1"},"Unverified READY observation")
    return records

def _comparison(root,j,locations):
    diffs={};total=0;count=0
    empty={"files":{},"dirs":[],"size":0}
    for n in local.LOCAL_DIRS:
        old=j["data"].get(n,empty)
        new=c.snapshot(c._data(locations[n],n)) if n in locations else empty
        total+=new["size"];count+=len(new["files"])+len(new["dirs"])
        c.require(total<=c.MAX_STATE and count<=c.MAX_ENTRIES,"Combined latest data limit")
        of,nf=old["files"],new["files"];ok,nk=set(of),set(nf)
        od,nd=set(old["dirs"]),set(new["dirs"])
        diffs[n]={"backup_present":n in j["data"],"latest_present":n in locations,
            "backup_bytes":old["size"],"latest_bytes":new["size"],
            "added_files":len(nk-ok),"missing_files":len(ok-nk),
            "changed_files":sum(of[k]!=nf[k] for k in ok&nk),
            "unchanged_files":sum(of[k]==nf[k] for k in ok&nk),
            "added_dirs":len(nd-od),"missing_dirs":len(od-nd),
            "identical":old==new and (n in j["data"])==(n in locations)}
    return diffs

def _inspect_locked(root,archive,transaction):
    evidence,kind=_evidence(root,transaction)
    if evidence is None:return _report("no-pending",transaction=transaction)
    cm.chain(evidence)
    c.require(evidence.is_dir(),"Unknown recovery entry")
    # A malformed marker is evidence, never permission to roll back.
    any_marker=any(os.path.lexists(evidence/n) for n in MARKERS)
    relaxed=any_marker or kind!="pending"
    p,stage,j,old,new,apps,exes,locations=c._load_slots(root,archive,evidence,inspection=relaxed)
    ident=_id(j["id"])
    c.require(transaction is None or transaction==ident,"Transaction mismatch")
    expected={"journal.json","old-app","old.exe"}|{n+"-backup" for n in j["data"]}|set(MARKERS)
    with os.scandir(evidence) as entries:
        for item in entries:c.require(item.name in expected,"Unexpected recovery entry")
    for prefix in (ACCEPTED,ROLLED):
        other=root/(prefix+ident)
        c.require(other==evidence or not os.path.lexists(other),"Ambiguous recovery archive")
    records=_records(evidence,j,new)
    if records or kind=="accepted":
        c.require(j["phase"]=="swapped" and apps[root/"_app"]==new and exes[root/"StarAtlas.exe"]==new and all(v==root/"_app" for v in locations.values()),"Latest root ambiguous")
    if kind=="rolled-back":
        c.require(not records and j["phase"]=="rolled-back" and apps[root/"_app"]==old and exes[root/"StarAtlas.exe"]==old,"Rollback archive mismatch")
    diffs=_comparison(root,j,locations)
    if kind=="accepted":
        c.require(a.CONSUMED in records and a.ABORT not in records,"Invalid accepted archive")
        status="archived-ready" if a.READY in records else "archived-legacy"
    elif kind=="rolled-back":status="archived-rollback"
    elif not records:status="pre-admission"
    elif a.ABORT in records:status="aborted"
    elif a.READY in records:status="ready-interrupted"
    elif a.CONSUMED in records:status="child-admitted"
    elif a.GRANT in records:status="grant-issued"
    else:status="intent-only"
    return _report(status,transaction=ident,changes=diffs,
        receipt="recorded-not-live-proof" if a.READY in records else None,
        rollback=status=="pre-admission" and all(v["identical"] for v in diffs.values()))

def inspect(root,archive,*,transaction=None):
    """No disk writes, no raw user records/paths or grants in returned report."""
    try:c._pair()
    except (ValueError,OSError):return _report("unapproved")
    try:
        root=gate.root_identity(root);_external(root)
    except (OSError,ValueError,TypeError):return _report("unverified")
    try:
        with gate.coordinator_lease(root):
            return _inspect_locked(root,archive,transaction)
    except gate.Busy:return _report("busy")
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
        return _report("unverified")

def rollback_before_start(root,archive,transaction,*,consent=False):
    """Explicit sole mutation. Inspect and revalidate under ONE lease."""
    c.require(consent is True,"Explicit recovery consent required")
    _id(transaction)
    c._pair()
    root=gate.root_identity(root);_external(root)
    try:
        with gate.coordinator_lease(root):
            result=_inspect_locked(root,archive,transaction)
            c.require("rollback-before-start" in result["actions"],"Rollback not available")
            return c._rollback_locked(root,archive,expected_transaction=transaction)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError) as error:
        raise c.Hold("Recovery refused or interrupted; keep all evidence") from error
