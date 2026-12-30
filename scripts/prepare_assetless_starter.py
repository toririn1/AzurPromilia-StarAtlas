"""Assemble a first-install package with no original game map/image bytes.
Run only on a validated full local package built with an independent own icon.
"""
from __future__ import annotations
import argparse,hashlib,json,shutil,zipfile,struct
from pathlib import Path
import pefile
from PyInstaller.archive.readers import CArchiveReader
from local_asset_import import load_manifest,MANIFEST_SHA256


def sha(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def verify_brand(exe,ico):
    raw=ico.read_bytes();expected={}
    for n in range(struct.unpack_from("<H",raw,4)[0]):
        w,h,_,_,_,_,size,off=struct.unpack_from("<BBBBHHII",raw,6+n*16);expected[w or 256,h or 256]=raw[off:off+size]
    with pefile.PE(str(exe),fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        resources={e.id:e.directory.entries for e in pe.DIRECTORY_ENTRY_RESOURCE.entries}
        def payload(e):
            data=e.directory.entries[0].data.struct;return pe.get_data(data.OffsetToData,data.Size)
        images={e.id:payload(e) for e in resources[3]};group,=resources[14];group=payload(group);actual={};used=set()
        for n in range(struct.unpack_from("<H",group,4)[0]):
            w,h,_,_,_,_,_,ident=struct.unpack_from("<BBBBHHIH",group,6+n*14);actual[w or 256,h or 256]=images[ident];used.add(ident)
        if actual!=expected or set(images)!=used:raise ValueError("game-derived or unverified exe icon; do not publish")

def build(verified_root,output_zip,launcher,asset_manifest,brand_icon):
    root=Path(verified_root).resolve();out=Path(output_zip).absolute();launcher=Path(launcher);asset_manifest=Path(asset_manifest);brand_icon=Path(brand_icon)
    if out.exists() or not root.is_dir() or root.is_symlink() or root.is_junction():raise ValueError("invalid or existing starter output")
    if json.loads((root/".staratlas-portable.json").read_bytes())!={"schema":"staratlas-portable-v1"}:raise ValueError("unexpected portable root")
    marker=json.loads((root/"active-version.json").read_bytes());tag=marker["current"];version=root/"staratlas-versions"/tag
    if not version.is_dir() or version.is_symlink() or version.is_junction():raise ValueError("invalid version")
    m=json.loads((version/"BUILD_PROVENANCE.json").read_bytes());records={r["path"]:r for r in m["package_files"]}
    if not(m["package_validated"] and m["source_commit_binding_verified"] and m["release_isolation_screen_passed"] and m["release_tag"]==tag and m["exe_sha256"]==marker["exe_sha256"]):raise ValueError("unverified build")
    sources=load_manifest(asset_manifest,digest=MANIFEST_SHA256);excluded={"_internal/"+e.path.as_posix():e for e in sources}
    for name,e in excluded.items():
        r=records.get(name)
        if not r or r["size"]!=e.size or r["sha256"]!=e.sha256:raise ValueError("local resource differs from fixed upstream asset manifest")
    for f in version.rglob("*"):
        if f.is_symlink() or f.is_junction() or not f.resolve().is_relative_to(version.resolve()):raise ValueError("unsafe package tree")
    actual={f.relative_to(version).as_posix():f for f in version.rglob("*") if f.is_file()}
    if set(actual)!=set(records)|{"BUILD_PROVENANCE.json"}:raise ValueError("unknown package contents")
    for name,r in records.items():
        if actual[name].stat().st_size!=r["size"] or sha(actual[name])!=r["sha256"]:raise ValueError("file changed")
    if sha(actual["StarAtlas.exe"])!=m["exe_sha256"]:raise ValueError("invalid exe")
    verify_brand(actual["StarAtlas.exe"],brand_icon);verify_brand(launcher,brand_icon)
    # One-file bootloader archive includes code only; frozen resource data are external.
    arc=CArchiveReader(str(actual["StarAtlas.exe"]))
    if any(v[-1] not in ("s","m","M","z") for v in arc.toc.values()):raise ValueError("embedded binary/data payload in exe")
    prefix="StarAtlas/";vp=prefix+"staratlas-versions/"+tag+"/"
    with zipfile.ZipFile(out,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        z.write(root/".staratlas-portable.json",prefix+".staratlas-portable.json");z.write(root/"active-version.json",prefix+"active-version.json");z.writestr(prefix+"state/",b"")
        z.write(launcher,prefix+"StarAtlas.exe");z.write(asset_manifest,prefix+"local-upstream-assets.json")
        for name,f in actual.items():
            if name not in excluded:z.write(f,vp+name)
        z.writestr(prefix+"먼저 읽어주세요.txt","StarAtlas 설치판\n폴더째 압축을 풀고 StarAtlas.exe를 실행하세요.\n첫 실행에 원본 지도 자료를 다운로드하거나 기존 설치 폴더를 선택합니다.\n진행 기록은 state 폴더에 저장됩니다. 기존 사용자는 업데이트를 사용하세요.\n비공식 무료 프로그램. 지도 자료는 원본 프로젝트에서 직접 받아 PC 안에서만 사용합니다.\n")
    with zipfile.ZipFile(out) as z:
        names=set(z.namelist())
        if z.testzip() is not None or any(vp+n in names for n in excluded) or len([n for n in names if n.startswith(vp)])!=len(actual)-len(excluded):raise ValueError("starter package validation failed")
    return {"tag":tag,"source_commit":m["source_commit"],"starter_zip_sha256":sha(out),"starter_zip_bytes":out.stat().st_size,"omitted_local_resource_files":len(excluded),"omitted_local_resource_bytes":sum(e.size for e in sources),"public_asset_scope":"code and runtime only; original map data provided locally on first execution; no claim of blanket third-party legal clearance"}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--verified-root",type=Path,required=True);p.add_argument("--output-zip",type=Path,required=True);p.add_argument("--launcher",type=Path,required=True);p.add_argument("--asset-manifest",type=Path,required=True);p.add_argument("--brand-icon",type=Path,required=True);a=p.parse_args();print(json.dumps(build(a.verified_root,a.output_zip,a.launcher,a.asset_manifest,a.brand_icon),ensure_ascii=False,indent=2))
