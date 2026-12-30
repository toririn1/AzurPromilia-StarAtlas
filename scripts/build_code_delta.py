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

def build(base_dir,target_dir,output,notes,review=None,*,audit=audit_exe,direct=False):
    base_dir=d._chain(base_dir)
    base=d._read(base_dir/d.BUILD)
    d.verify_directory(base_dir,base,has_delta=(base_dir/d.DELTA).exists())
    return _build_from_base(base,target_dir,output,notes,review,audit=audit,direct=direct)

def build_direct_from_manifest(base_manifest,target_dir,output,notes,review=None,*,expected_tree,expected_commit,expected_manifest,audit=audit_exe):
    """Use a prior verified release's pinned manifest, no duplicate extraction.

    Publisher must supply the exact identities from its earlier verified
    release record; the client still hashes every actual base file before
    reconstruction. This never relaxes unchanged local asset/runtime checks.
    """
    base=d._read(Path(base_manifest));d.provenance(base,tree=expected_tree,commit=expected_commit)
    if not d._hex(expected_tree) or not d._hex(expected_commit,40) or not d._hex(expected_manifest) or d.digest(base)!=expected_manifest:raise ValueError("unpinned previous manifest")
    return _build_from_base(base,target_dir,output,notes,review,audit=audit,direct=True)

def _build_from_base(base,target_dir,output,notes,review,*,audit,direct):
    target_dir=d._chain(target_dir);target=d._read(target_dir/d.BUILD)
    has_delta=(target_dir/d.DELTA).exists()
    if has_delta:
        old=d._read(target_dir/d.DELTA)
        if old.get("schema")!=d.SCHEMA or old.get("target_tag")!=target["release_tag"] or old.get("target_commit")!=target["source_commit"] or old.get("target_tree")!=target["package_tree_sha256"] or old.get("target_manifest_sha256")!=d.digest(target):raise ValueError("invalid reconstructed target identity")
    d.verify_directory(target_dir,target,has_delta=has_delta)
    if c._key(target["release_tag"])<=c._key(base["release_tag"]):raise ValueError("target not newer")
    if not 1<=len(notes)<=6 or any(not isinstance(n,str) or not 1<=len(n)<=90 or any(ord(x)<32 for x in n) for n in notes):raise ValueError("invalid notes")
    audit(target_dir/"StarAtlas.exe")
    payload=d.payload_plan(base,target);subject=d.review_subject(base,target,payload)
    plan={"publish_review":{"status":"pending_review","subject":subject},"payload":payload}
    if review is None:return plan
    m=d.make_manifest(base,target,review)
    output=d._chain(output);tag=target["release_tag"]
    name=c.direct_archive_name(tag,base["release_tag"]) if direct else f"StarAtlas-{tag}-delta.zip"
    archive=output/name;descriptor=output/(c.direct_descriptor_name(base["release_tag"]) if direct else "StarAtlas-update.json")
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
    p=argparse.ArgumentParser();bases=p.add_mutually_exclusive_group(required=True);bases.add_argument("--base",type=Path);bases.add_argument("--base-manifest",type=Path);p.add_argument("--target",type=Path,required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--notes",action="append",required=True);p.add_argument("--review",type=Path);p.add_argument("--direct-from-base",action="store_true");p.add_argument("--expected-base-tree");p.add_argument("--expected-base-commit");p.add_argument("--expected-base-manifest")
    a=p.parse_args();review=d._read(a.review) if a.review else None
    if a.base_manifest:
        if not all((a.expected_base_tree,a.expected_base_commit,a.expected_base_manifest)):p.error("pinned base tree, commit and manifest digest required")
        result=build_direct_from_manifest(a.base_manifest,a.target,a.output,a.notes,review,expected_tree=a.expected_base_tree,expected_commit=a.expected_base_commit,expected_manifest=a.expected_base_manifest)
    else:result=build(a.base,a.target,a.output,a.notes,review,direct=a.direct_from_base)
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__":main()
