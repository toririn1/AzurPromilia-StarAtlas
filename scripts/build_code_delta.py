"""Plan and build a reviewed code-only delta. Never publishes or builds a full package."""
import argparse,json,sys,zipfile,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ap_map_overlay import portable_delta as d,release_channel as c
from scripts.staratlas_brand_icon import icon_bytes

def audit_exe(path):
    """Structural PE and PyInstaller screen, not a legal or reproducible-build proof."""
    import pefile,struct
    from PyInstaller.archive.readers import CArchiveReader
    arc=CArchiveReader(str(path))
    if not arc.toc or any(v[-1] not in ("s","m","M","z") for v in arc.toc.values()):
        raise ValueError("embedded data/binaries not permitted")
    ico=icon_bytes();expected={}
    for n in range(struct.unpack_from("<H",ico,4)[0]):
        w,h,_,_,_,_,size,offset=struct.unpack_from("<BBBBHHII",ico,6+n*16)
        expected[w or 256,h or 256]=ico[offset:offset+size]
    with pefile.PE(str(path),fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        resources={e.id:e.directory.entries for e in pe.DIRECTORY_ENTRY_RESOURCE.entries}
        if set(resources)!={3,14,24} or len(resources[14])!=1 or len(resources[24])!=1 or any(len(e.directory.entries)!=1 for group in resources.values() for e in group):
            raise ValueError("unexpected PE resources")
        def payload(e):
            st=e.directory.entries[0].data.struct
            return pe.get_data(st.OffsetToData,st.Size)
        images={e.id:payload(e) for e in resources[3]};group=payload(resources[14][0]);actual={};used=set()
        for n in range(struct.unpack_from("<H",group,4)[0]):
            w,h,_,_,_,_,_,ident=struct.unpack_from("<BBBBHHIH",group,6+n*14)
            if ident in used:raise ValueError("duplicate icon")
            used.add(ident);actual[w or 256,h or 256]=images[ident]
        if actual!=expected or set(images)!=used:raise ValueError("non-original embedded icon")
    from scripts.build_release import check_public_name,check_public_bytes
    for name in arc.toc:
        check_public_name(name)
        if name.lower().endswith(".pyz"):
            pyz=arc.open_embedded_archive(name)
            for module in pyz.toc:check_public_name(module);check_public_bytes(pyz.extract(module,raw=True) or b"")
        else:check_public_bytes(arc.extract(name))

def build(base_dir,target_dir,output,notes,review=None,*,audit=audit_exe):
    base_dir=d._chain(base_dir);target_dir=d._chain(target_dir)
    base=d._read(base_dir/d.BUILD);target=d._read(target_dir/d.BUILD)
    d.verify_directory(base_dir,base,has_delta=(base_dir/d.DELTA).exists())
    d.verify_directory(target_dir,target)
    if c._key(target["release_tag"])<=c._key(base["release_tag"]):raise ValueError("target not newer")
    if not 1<=len(notes)<=6 or any(not isinstance(n,str) or not 1<=len(n)<=90 or any(ord(x)<32 for x in n) for n in notes):raise ValueError("invalid notes")
    audit(target_dir/"StarAtlas.exe")
    payload=d.payload_plan(base,target);subject=d.review_subject(base,target,payload)
    plan={"publish_review":{"status":"pending_review","subject":subject},"payload":payload}
    if review is None:return plan
    m=d.make_manifest(base,target,review)
    output=d._chain(output);tag=target["release_tag"];name=f"StarAtlas-{tag}-delta.zip"
    archive=output/name;descriptor=output/"StarAtlas-update.json"
    if archive.exists() or descriptor.exists():raise ValueError("output already exists")
    created=False
    try:
        with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
            created=True
            for row in payload:
                p=target_dir/row["path"];d._chain(p.parent);d._safe(p)
                if d.u._digest(p,d.u.MAX_FILE)!=(row["size"],row["sha256"]):raise ValueError("target changed")
                z.write(p,row["path"])
            z.writestr(d.BUILD,d.canonical(target));z.writestr(d.DELTA,d.canonical(m))
        with zipfile.ZipFile(archive) as z:
            if set(z.namelist())!={r["path"] for r in payload}|{d.BUILD,d.DELTA}:raise ValueError("unexpected archive contents")
            for row in payload:
                with z.open(row["path"]) as f:
                    if hashlib.file_digest(f,"sha256").hexdigest()!=row["sha256"]:raise ValueError("archive payload changed")
        size,h=d.u._digest(archive)
        desc={"schema":"staratlas-update-delta-v2","tag":tag,"archive_name":name,"archive_size":size,"archive_sha256":h,
              "exe_sha256":target["exe_sha256"],"source_commit":target["source_commit"],"notes_ko":list(notes),
              "base_tag":m["base_tag"],"base_tree":m["base_tree"],"target_tree":m["target_tree"],"delta_manifest_sha256":d.digest(m)}
        c.parse_descriptor(desc,c._asset_url(tag,name),current_tag=base["release_tag"])
        with descriptor.open("x",encoding="utf8") as f:json.dump(desc,f,ensure_ascii=False,indent=2)
        return desc
    except BaseException:
        if created:archive.unlink(missing_ok=True)
        raise

def main():
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,required=True);p.add_argument("--target",type=Path,required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--notes",action="append",required=True);p.add_argument("--review",type=Path)
    a=p.parse_args();review=d._read(a.review) if a.review else None
    print(json.dumps(build(a.base,a.target,a.output,a.notes,review),ensure_ascii=False,indent=2))
if __name__=="__main__":main()
