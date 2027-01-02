"""Offline-first portable update staging. Does not launch, download or modify state."""
from __future__ import annotations
import hashlib, json, os, re, stat, tempfile, zipfile, shutil
from pathlib import Path, PurePosixPath

MAX_FILES=20000
MAX_FILE=1024**3
MAX_TOTAL=8*1024**3
MAX_MANIFEST=8*1024**2
HEX=re.compile(r'[0-9a-f]{64}')
TAG=re.compile(r'v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?')
RESERVED={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
PRIVATE={'state','logs','__pycache__','.git','.env','design_reference','.venv'}

class UpdateError(ValueError):pass

def _path(raw):
    if not isinstance(raw,str) or not raw or len(raw)>512 or '\\' in raw or ':' in raw or any(ord(c)<32 for c in raw):raise UpdateError('invalid archive path')
    parts=raw.rstrip('/').split('/')
    if any(not p or p in ('.','..') or p.endswith(('.', ' ')) or p.split('.')[0].upper() in RESERVED or (p.casefold() in PRIVATE or p.casefold().startswith("ops_")) or any(c in p for c in '<>"|?*') for p in parts):raise UpdateError('unsafe archive path')
    return PurePosixPath(*parts)

def _digest(path,limit=MAX_TOTAL):
    h=hashlib.sha256();n=0
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):
            n+=len(b)
            if n>limit:raise UpdateError('size limit')
            h.update(b)
    return n,h.hexdigest()

def _plain_dir(path):
    return path.is_dir() and not path.is_symlink() and not path.is_junction()

def _verify_manifest(stage,expected_tag,expected_exe,expected_commit):
    manifest=stage/'BUILD_PROVENANCE.json'
    if not manifest.is_file() or manifest.stat().st_size>MAX_MANIFEST:raise UpdateError('manifest missing or oversized')
    with manifest.open('rb') as f:raw=f.read(MAX_MANIFEST+1)
    if len(raw)>MAX_MANIFEST:raise UpdateError('oversize manifest')
    p=json.loads(raw)
    if not isinstance(p,dict) or p.get('schema')!='staratlas-release-provenance-v1' or p.get('stage')!='local_package_validated' or p.get('package_validated') is not True or p.get('source_commit_binding_verified') is not True or p.get('release_isolation_screen_passed') is not True or p.get('public_distribution_approved') is not True:raise UpdateError('unapproved package')
    # Tag is explicit release identity, not upstream version reused across different builds.
    if p.get('release_tag')!=expected_tag or p.get('source_commit')!=expected_commit or not re.fullmatch(r'[0-9a-f]{40}',expected_commit):raise UpdateError('wrong release identity')
    records=p.get('package_files');rows={}
    if not isinstance(records,list) or not 1<=len(records)<=MAX_FILES:raise UpdateError('bad manifest files')
    for row in records:
        if not isinstance(row,dict):raise UpdateError('bad record')
        rel=_path(row.get('path')).as_posix(); key=rel.casefold()
        if key in rows or rel=='BUILD_PROVENANCE.json' or type(row.get('size')) is not int or not 0<=row['size']<=MAX_FILE or not isinstance(row.get('sha256'),str) or not HEX.fullmatch(row['sha256']):raise UpdateError('bad record')
        rows[key]=(rel,row['size'],row['sha256'])
    manifest_hash=hashlib.sha256(json.dumps(records,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()
    if manifest_hash!=p.get('package_tree_sha256'):raise UpdateError('bad tree hash')
    actual={x.relative_to(stage).as_posix().casefold():x for x in stage.rglob('*') if x.is_file() and x!=manifest}
    if set(actual)!=set(rows) or expected_exe.casefold() not in rows or not any(k.startswith('_internal/') for k in rows):raise UpdateError('unexpected package files')
    for key,(rel,size,digest) in rows.items():
        if actual[key].relative_to(stage).as_posix()!=rel or _digest(actual[key],MAX_FILE)!=(size,digest):raise UpdateError('package file mismatch')
    if rows[expected_exe.casefold()][2]!=p.get('exe_sha256'):raise UpdateError('wrong executable digest')

def stage_verified_zip(zip_path,portable_root,*,tag,digest,commit,exe_name,release=None,legacy_recovery=False):
    """Returns immutable staged version path; does not activate or touch existing state."""
    from . import portable_delta as path_guard
    root=path_guard._chain(Path(portable_root));archive=Path(zip_path)
    if not TAG.fullmatch(tag) or not HEX.fullmatch(digest) or not re.fullmatch(r'[0-9a-f]{40}',commit) or len(_path(exe_name).parts)!=1 or not exe_name.lower().endswith('.exe'):raise UpdateError('bad expected metadata')
    versions=root/'staratlas-versions';state=root/'state';marker=root/'.staratlas-portable.json'
    if not _plain_dir(root) or not _plain_dir(versions) or not _plain_dir(state) or marker.is_symlink() or marker.is_junction() or not marker.is_file() or marker.stat().st_size>4096:raise UpdateError('portable state unavailable')
    if json.loads(marker.read_bytes())!={'schema':'staratlas-portable-v1'}:raise UpdateError('bad portable marker')
    from . import build_lineage as identity,portable_delta as delta
    pointer=None
    if not legacy_recovery:
        pointer,_=identity.require_official(root,verify=True)
        if release is None:raise UpdateError("verified release identity required")
    if release is not None:
        identity.require_release(release,legacy_catalog=legacy_recovery)
        if (release.tag,release.archive_sha256,release.source_commit,release.format)!=(tag,digest,commit,"full"):
            raise UpdateError("full release identity mismatch")
    target=versions/tag
    if target.exists() or target.is_symlink() or target.is_junction():raise UpdateError('version already exists')
    if archive.is_symlink() or archive.is_junction() or not archive.is_file() or _digest(archive)[1]!=digest:raise UpdateError('archive digest mismatch')
    # Validate all entries before extraction; keep incomplete stage non-activatable.
    with zipfile.ZipFile(archive) as z:
        entries=z.infolist();seen=set();files=[];total=0
        if not 1<=len(entries)<=MAX_FILES:raise UpdateError('archive entry count')
        for entry in entries:
            rel=_path(entry.filename);key=rel.as_posix().casefold();mode=(entry.external_attr>>16)&0xffff
            if key in seen or entry.flag_bits&1 or stat.S_IFMT(mode) not in (0,stat.S_IFREG,stat.S_IFDIR) or entry.external_attr&0x400 or entry.file_size>MAX_FILE:raise UpdateError('unsafe entry')
            seen.add(key);total+=entry.file_size
            if total>MAX_TOTAL:raise UpdateError('archive total size')
            if not entry.is_dir():files.append((entry,rel))
        # Reject aliases and file-as-parent collisions before any extraction.
        filekeys={rel.as_posix().casefold() for _,rel in files}
        if any(parent.as_posix().casefold() in filekeys for _,rel in files for parent in rel.parents if parent.as_posix()!='.'):raise UpdateError('file parent collision')
        manifest_entry=next((entry for entry,rel in files if rel.as_posix()=="BUILD_PROVENANCE.json"),None)
        if manifest_entry is None or manifest_entry.file_size>MAX_MANIFEST:raise UpdateError("manifest missing or oversized")
        manifest=delta._json_bytes(z.read(manifest_entry))
        line=identity.manifest_lineage(manifest,legacy=True)
        if release is not None and release.lineage is not None:
            if line!=identity.OFFICIAL or release.lineage!=line or delta.digest(manifest)!=release.target_manifest_sha256:
                raise UpdateError("full target lineage mismatch")
        elif line is not None or not legacy_recovery:
            raise UpdateError("unverified full target lineage")
        stage=Path(tempfile.mkdtemp(prefix='.stage-',dir=versions))
        stage_marker=None
        from .portable_cleanup import mark_stage,clear_stage_marker
        try:
            stage_marker=mark_stage(root,stage)
            for entry,rel in files:
                dest=stage.joinpath(*rel.parts);dest.parent.mkdir(parents=True,exist_ok=True);count=0
                with z.open(entry) as inp,dest.open('xb') as out:
                    for data in iter(lambda:inp.read(1024*1024),b''):
                        count+=len(data)
                        if count>entry.file_size:raise UpdateError('unexpected expanded size')
                        out.write(data)
                if count!=entry.file_size:raise UpdateError('short extraction')
            _verify_manifest(stage,tag,exe_name,commit)
            # Recheck original archive identity after extraction to close ordinary replacement races.
            if _digest(archive)[1]!=digest or target.exists():raise UpdateError('archive or target changed')
            if pointer is not None and identity.require_official(root,verify=True)[0]!=pointer:raise UpdateError("lineage changed")
            os.rename(stage,target)
            stage=None
            return target
        finally:
            if stage is not None:shutil.rmtree(stage,ignore_errors=True)
            clear_stage_marker(stage_marker,stage)
