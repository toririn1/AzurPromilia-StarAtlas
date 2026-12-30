"""Standalone stable-only repair. No game access, no live process termination."""
from __future__ import annotations
import json,os,shutil,sys,tempfile,threading,queue
from pathlib import Path
from collections import defaultdict
import hashlib
from ap_map_overlay import release_channel as c,portable_delta as d,portable_activation as a,portable_update as u
from scripts.bootstrap_code_delta import closed_app_guard

STABLE_API="https://api.github.com/repos/"+c.REPOSITORY+"/git/ref/heads/stable"

def _fetch(url,limit):
    if url!=STABLE_API:return c._small(url,limit)
    from urllib.request import build_opener,Request
    with build_opener(c._SafeRedirect()).open(Request(url,headers={"User-Agent":"StarAtlas-Recovery","Accept":"application/vnd.github+json"}),timeout=12) as response:
        raw=response.read(limit+1)
    if len(raw)>limit:raise c.UpdateError("oversized stable branch response")
    return raw

def catalog(fetch=_fetch):
    ref=json.loads(fetch(STABLE_API,32768))
    stable=ref.get("object",{}).get("sha")
    if ref.get("ref")!="refs/heads/stable" or not isinstance(stable,str) or not c.COMMIT.fullmatch(stable):
        raise c.UpdateError("stable branch identity unavailable")
    listing=json.loads(fetch(c.API,2*1024**2))
    if not isinstance(listing,list):raise c.UpdateError("invalid release catalog")
    releases=[]
    for r in listing[:20]:
        if not isinstance(r,dict) or r.get("draft") is not False:continue
        try:
            tag=r["tag_name"];key=c._key(tag);assets=r["assets"]
            if not isinstance(assets,list) or r.get("prerelease") is not (not bool(key[3])):continue
        except (KeyError,ValueError,TypeError):continue
        names=[x.get("name") for x in assets if isinstance(x,dict)]
        for name in names:
            if not isinstance(name,str) or not (name=="StarAtlas-update.json" or name.startswith("StarAtlas-update-from-v") and name.endswith(".json")):continue
            url,size,h=c._asset(assets,tag,name,32768);raw=fetch(url,size)
            if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=h:raise c.UpdateError("release descriptor digest mismatch")
            doc=d._json_bytes(raw)
            if doc.get("tag")!=tag:raise c.UpdateError("release descriptor identity mismatch")
            base=doc.get("base_tag") if doc.get("schema")=="staratlas-update-delta-v2" else "v0.0.0-beta.0"
            if name!="StarAtlas-update.json" and name!=c.direct_descriptor_name(base):raise c.UpdateError("direct descriptor mismatch")
            archive=doc.get("archive_name")
            au,sz,sha=c._asset(assets,tag,archive,c.MAX_ARCHIVE)
            if sz!=doc.get("archive_size") or sha!=doc.get("archive_sha256"):raise c.UpdateError("release archive mismatch")
            releases.append(c.parse_descriptor(doc,au,current_tag=base))
    finals=[r for r in releases if r.source_commit==stable]
    if not finals:raise c.UpdateError("stable release is not published yet")
    latest=max(finals,key=lambda r:c._key(r.tag))
    return stable,latest.tag,releases

def local_base(root,tag,tree):
    try:
        path=d._chain(root/"staratlas-versions"/tag);m=d._read(path/d.BUILD)
        d.provenance(m,tag=tag,tree=tree)
        d.verify_directory(path,m,has_delta=(path/d.DELTA).exists(),installed=True)
        return path,m
    except (OSError,ValueError,KeyError,TypeError):return None

def verified_target(path,rel):
    try:
        if rel.format=="delta":
            p=d._read(path/d.BUILD);m=d._read(path/d.DELTA)
            records=d.provenance(p,tag=rel.tag,commit=rel.source_commit,tree=rel.target_tree,exe=rel.exe_sha256,local_only=True)
            payload=d._manifest_matches(m,p,rel)
            if any(not d.allowed_payload(k) or records.get(k)!=v for k,v in payload.items()):return False
            d.verify_directory(path,p,has_delta=True,installed=True)
        else:
            u._verify_manifest(path,rel.tag,a.EXE,rel.source_commit)
            if a._hash(path/a.EXE)!=rel.exe_sha256:return False
        return True
    except (OSError,ValueError,KeyError,TypeError):return False

def select_plan(root,stable,tag,releases):
    by_tag=defaultdict(list)
    for r in releases:
        if c._key(r.tag)<=c._key(tag):by_tag[r.tag].append(r)
    def search(r,seen):
        if r.tag in seen:return None
        if r.format=="full":return None,[r]
        base=local_base(root,r.base_tag,r.base_tree)
        if base:return base,[r]
        for prev in by_tag.get(r.base_tag,()):
            if prev.target_tree!=r.base_tree:continue
            found=search(prev,seen|{r.tag})
            if found:return found[0],found[1]+[r]
        return None
    finals=[r for r in by_tag[tag] if r.source_commit==stable]
    if not finals:raise c.UpdateError("stable target not verified")
    for r in finals:
        if verified_target(root/"staratlas-versions"/tag,r):return r,None,[]
    plans=[]
    for r in finals:
        found=search(r,set())
        if found:plans.append((r,*found))
    if not plans:raise d.RecoveryRequired("no verified local base; original installation needed")
    return min(plans,key=lambda x:(len(x[2]),sum(r.archive_size for r in x[2])))

def copy_base(src,m,dest):
    dest.mkdir()
    files=d.provenance(m)
    for name,(size,digest) in files.items():
        file=src/name;d._chain(file.parent);d._safe(file)
        with file.open("rb") as f:d._write_verified(f,dest/name,size,digest)
    (dest/d.BUILD).write_bytes(d.canonical(m))
    if (src/d.DELTA).exists():(dest/d.DELTA).write_bytes(d.canonical(d._read(src/d.DELTA)))
    d.verify_directory(dest,m,has_delta=(dest/d.DELTA).exists())

def recover(root,stable,tag,releases,*,download=c.download_verified,guard=closed_app_guard,status=lambda _:None):
    root=d._chain(root);a._root(root)
    with guard():
        old=a.read_pointer(root)
        if c._key(old.current.tag)>c._key(tag):raise c.UpdateError("installed version newer than stable; repair refused")
        rel,base,chain=select_plan(root,stable,tag,releases)
        cache=root/".staratlas-update-cache";cache.mkdir(exist_ok=True);d._safe(cache,directory=True)
        final=root/"staratlas-versions"/tag;quarantine=None;installed=False
        if chain:
            with tempfile.TemporaryDirectory(prefix="stable-repair-",dir=cache) as temp:
                work=Path(temp);(work/"state").mkdir();(work/"staratlas-versions").mkdir()
                (work/".staratlas-portable.json").write_text('{"schema":"staratlas-portable-v1"}',encoding="utf-8")
                if base:
                    src,m=base;copy_base(src,m,work/"staratlas-versions"/m["release_tag"])
                    a._atomic_pointer(work,a.Pointer(a.Version(m["release_tag"],m["exe_sha256"])))
                else:a._atomic_pointer(work,a.Pointer(a.Version(old.current.tag,old.current.exe_sha256)))
                for i,item in enumerate(chain,1):
                    status(f"\uB2E4\uC6B4\uB85C\uB4DC {i}/{len(chain)}")
                    archive=download(work,item,progress=lambda n,total:status(f"\uB2E4\uC6B4\uB85C\uB4DC {i}/{len(chain)}  {n*100//total}%"))
                    try:
                        status("\uD30C\uC77C \uAC80\uC0AC \uC911")
                        if item.format=="delta":stage=d.stage_delta(archive,work,item)
                        else:stage=u.stage_verified_zip(archive,work,tag=item.tag,digest=item.archive_sha256,commit=item.source_commit,exe_name=a.EXE)
                        prev=a.read_pointer(work).current
                        a._atomic_pointer(work,a.Pointer(a.Version(item.tag,item.exe_sha256),prev))
                    finally:
                        # Normal downloader returns a temporary file inside scratch.
                        if Path(archive).parent==work/".staratlas-update-cache":Path(archive).unlink(missing_ok=True)
                if not verified_target(stage,rel) or a.read_pointer(root)!=old:raise c.UpdateError("target or installed pointer changed")
                if final.exists():
                    d._safe(final,directory=True)
                    quarantine=cache/("damaged-"+tag+"-"+os.urandom(6).hex())
                    os.rename(final,quarantine)
                try:os.rename(stage,final);installed=True
                except OSError:
                    if quarantine is not None:os.rename(quarantine,final)
                    raise
        if not verified_target(final,rel):raise c.UpdateError("final package verification failed")
        if a.read_pointer(root)!=old:raise c.UpdateError("installed pointer changed")
        target=a.Version(tag,rel.exe_sha256)
        previous=old.previous if old.current==target else old.current
        if previous==target:previous=None
        try:
            a._atomic_pointer(root,a.Pointer(target,previous))
        except OSError:
            if installed and quarantine is not None:
                failed=cache/("verified-"+tag+"-"+os.urandom(6).hex());os.rename(final,failed);os.rename(quarantine,final)
            raise
        # Reset only the crash-mode latch, never user preferences/progress.
        latch=root/"state"/"ui_startup_guard.json"
        if latch.exists():
            d._safe(latch);latch.unlink()
        return tag

def main():
    import tkinter as tk
    from tkinter import ttk,filedialog
    import ctypes
    ui=tk.Tk();ui.title("StarAtlas \uBCF5\uAD6C");ui.geometry("470x215");ui.resizable(False,False)
    frame=ttk.Frame(ui,padding=20);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="StarAtlas \uCD5C\uC2E0 \uC548\uC815\uD310 \uBCF5\uAD6C",font=("Malgun Gothic",15,"bold")).pack(anchor="w")
    ttk.Label(frame,text="\uC9C4\uD589 \uAE30\uB85D\uACFC \uC124\uC815\uC740 \uADF8\uB300\uB85C \uC720\uC9C0\uD569\uB2C8\uB2E4.").pack(anchor="w",pady=(8,10))
    note=tk.StringVar(value="StarAtlas\uB97C \uC885\uB8CC\uD55C \uB4A4 \uBCF5\uAD6C\uD574 \uC8FC\uC138\uC694.")
    ttk.Label(frame,textvariable=note,wraplength=420).pack(anchor="w")
    events=queue.Queue();busy=False
    action=ttk.Button(frame,text="\uCD5C\uC2E0 \uC548\uC815\uD310 \uBCF5\uAD6C");action.pack(fill="x",pady=12)
    def run():
        nonlocal busy
        if busy:return
        root=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve().parent
        if not (root/".staratlas-portable.json").is_file():
            chosen=filedialog.askdirectory(title="StarAtlas.exe\uAC00 \uC788\uB294 \uC124\uCE58 \uD3F4\uB354")
            if not chosen:return
            root=Path(chosen)
        busy=True;action.state(["disabled"]);note.set("\uC548\uC815\uD310 \uD655\uC778 \uC911")
        def worker():
            try:
                stable,tag,releases=catalog()
                result=recover(root,stable,tag,releases,status=lambda t:events.put(("status",t)))
                events.put(("done",result))
                os.startfile(str(root/"StarAtlas.exe"))
            except Exception as error:
                reason=str(error)
                if isinstance(error,d.RecoveryRequired):reason="복구에 필요한 기존 설치 파일이 없습니다."
                elif "close StarAtlas" in reason:reason="StarAtlas를 종료하고 다시 눌러 주세요."
                elif "newer than stable" in reason:reason="설치 버전이 안정판보다 새롭습니다."
                elif isinstance(error,PermissionError):reason="설치 폴더 접근 권한을 확인해 주세요."
                elif "not enough free space" in reason:reason="저장 공간이 부족합니다."
                else:reason="안정판 확인 또는 복구를 완료하지 못했습니다."
                events.put(("error",reason))
        threading.Thread(target=worker,daemon=False).start()
    def poll():
        nonlocal busy
        while not events.empty():
            kind,value=events.get()
            if kind=="status":note.set(value)
            elif kind=="done":
                note.set(value+" \uBCF5\uAD6C \uC644\uB8CC. StarAtlas\uB97C \uC2E4\uD589\uD569\uB2C8\uB2E4.");busy=False;action.state(["!disabled"])
            else:
                note.set("\uBCF5\uAD6C \uC2E4\uD328: "+value[:160]+"\n\uAE30\uC874 \uAE30\uB85D\uC740 \uBCF4\uC874\uB429\uB2C8\uB2E4.");busy=False;action.state(["!disabled"])
        ui.after(100,poll)
    action.configure(command=run);ui.protocol("WM_DELETE_WINDOW",lambda:None if busy else ui.destroy());ui.after(100,poll);ui.mainloop()
if __name__=="__main__":
    if sys.argv[1:]==["--check-stable"]:
        catalog();raise SystemExit(0)
    main()

