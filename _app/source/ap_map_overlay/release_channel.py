"""Fixed-repository release metadata and bounded verified HTTPS download."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib,json,os,re,shutil,tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener,HTTPRedirectHandler,Request

from . import build_lineage as identity

REPOSITORY=identity.OFFICIAL_REPO
API='https://api.github.com/repos/'+REPOSITORY+'/releases?per_page=20'
TAG=re.compile(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-(beta|preview)\.(0|[1-9][0-9]*))?')
HEX=re.compile(r'[0-9a-f]{64}')
COMMIT=re.compile(r'[0-9a-f]{40}')
MAX_ARCHIVE=1024**3
class UpdateError(ValueError):pass
@dataclass(frozen=True)
class Release:
    tag:str; archive_url:str; archive_size:int; archive_sha256:str; exe_sha256:str; source_commit:str; notes:tuple[str,...]
    format:str="full"
    base_tag:str|None=None
    base_tree:str|None=None
    target_tree:str|None=None
    delta_manifest_sha256:str|None=None
    archive_name:str|None=None
    lineage:identity.Lineage|None=None
    target_manifest_sha256:str|None=None
    channel:str='stable'
    selection_epoch:str='default'

def _key(tag):
    if not isinstance(tag,str) or len(tag)>80:raise UpdateError('invalid version')
    m=TAG.fullmatch(tag)
    if not m:raise UpdateError('invalid version')
    major,minor,patch,kind,number=m.groups()
    # Shared prerelease sequence: beta.N (stable) succeeds preview.N.
    return int(major),int(minor),int(patch),int(kind is None),int(number or 0),int(kind=='beta')

def tag_channel(tag):
    _key(tag)
    return 'preview' if TAG.fullmatch(tag).group(4)=='preview' else 'stable'

def eligible(current,tag,selected):
    if selected not in ('stable','preview') or tag_channel(tag)!=selected or _key(tag)<=_key(current):return False
    # Preserve the historic final-to-beta exclusion on the stable channel.
    return not (selected=='stable' and _key(current)[3] and not _key(tag)[3])

def _asset_url(tag,name):return f'https://github.com/{REPOSITORY}/releases/download/{tag}/{name}'
def descriptor_name(selected='stable',base_tag=None):
    if selected not in ('stable','preview'):raise UpdateError('invalid channel')
    prefix='StarAtlas-preview-update' if selected=='preview' else 'StarAtlas-update'
    if base_tag is None:return prefix+'.json'
    _key(base_tag);return f'{prefix}-from-{base_tag}.json'

def direct_descriptor_name(base_tag,selected='stable'):
    return descriptor_name(selected,base_tag)

def direct_archive_name(tag,base_tag):
    if _key(tag)<=_key(base_tag):raise UpdateError("invalid direct update identity")
    return f"StarAtlas-{tag}-from-{base_tag}-delta.zip"

def _archive_names(tag,delta,base_tag=None):
    _key(tag);canonical=f"StarAtlas-{tag}-"+("delta.zip" if delta else "update.zip")
    return (canonical,direct_archive_name(tag,base_tag)) if delta and base_tag is not None else (canonical,)
def _asset(assets,tag,name,maximum):
    matches=[a for a in assets if isinstance(a,dict) and a.get('name')==name]
    if len(matches)!=1:raise UpdateError('missing or ambiguous asset')
    a=matches[0];digest=a.get('digest');size=a.get('size');url=a.get('browser_download_url')
    if a.get('state')!='uploaded' or type(size) is not int or not 0<size<=maximum or not isinstance(digest,str) or not digest.startswith('sha256:') or not HEX.fullmatch(digest[7:]) or url!=_asset_url(tag,name):raise UpdateError('unverified asset')
    return url,size,digest[7:]

class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        # API requests never redirect. Asset downloads may redirect only to the dedicated GitHub release CDN.
        src=urlsplit(req.full_url);dst=urlsplit(newurl)
        if src.hostname not in ('github.com','release-assets.githubusercontent.com') or dst.scheme!='https' or dst.hostname!='release-assets.githubusercontent.com' or dst.username is not None or dst.password is not None or dst.port not in (None,443):raise UpdateError('redirect rejected')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def _open(url):
    return build_opener(_SafeRedirect()).open(Request(url,headers={'User-Agent':'StarAtlas-Desktop','Accept':'application/vnd.github+json' if url==API else 'application/octet-stream'}),timeout=12)

def _small(url,limit):
    with _open(url) as response:
        if getattr(response,'status',200)!=200:raise UpdateError('response failed')
        raw=response.read(limit+1)
    if len(raw)>limit:raise UpdateError('oversized response')
    return raw

def check_release(current_tag,*,fetch=_small,selected_channel='stable',authorize=lambda:None):
    if selected_channel not in ('stable','preview'):raise UpdateError('invalid channel')
    current=_key(current_tag);authorize();raw=fetch(API,2*1024**2);authorize();listing=json.loads(raw)
    if not isinstance(listing,list):raise UpdateError('bad release response')
    options=[]
    for rel in listing[:20]:
        if not isinstance(rel,dict) or rel.get('draft') is not False:continue
        try:tag=rel['tag_name'];key=_key(tag)
        except (KeyError,ValueError):continue
        if not eligible(current_tag,tag,selected_channel):continue
        if rel.get('prerelease') is not (not bool(key[3])):continue
        options.append((key,tag,rel))
    if not options:return None
    for _,tag,rel in sorted(options,key=lambda a:a[0],reverse=True):
        assets=rel.get('assets')
        if not isinstance(assets,list):raise UpdateError('invalid asset list')
        # The normal descriptor remains for older clients. New clients prefer
        # a separately reviewed exact-base direct patch on the newest release.
        alternate=direct_descriptor_name(current_tag,selected_channel)
        has_alternate=any(isinstance(a,dict) and a.get("name")==alternate for a in assets)
        desc_name=alternate if has_alternate else descriptor_name(selected_channel)
        url,size,digest=_asset(assets,tag,desc_name,32768);authorize();descriptor=fetch(url,size);authorize()
        if len(descriptor)!=size or hashlib.sha256(descriptor).hexdigest()!=digest:raise UpdateError('descriptor verification failed')
        d=json.loads(descriptor)
        if not isinstance(d,dict) or d.get('tag')!=tag:raise UpdateError('invalid descriptor')
        schema=d.get('schema')
        if schema not in ('staratlas-update-v1','staratlas-update-delta-v2'):raise UpdateError('unsupported descriptor')
        delta=schema=='staratlas-update-delta-v2'
        if has_alternate and (not delta or d.get("base_tag")!=current_tag):raise UpdateError("direct descriptor base mismatch")
        name=direct_archive_name(tag,current_tag) if has_alternate else _archive_names(tag,delta)[0]
        asset_url,archive_size,archive_digest=_asset(assets,tag,name,MAX_ARCHIVE)
        if d.get('archive_name')!=name or d.get('archive_size')!=archive_size or d.get('archive_sha256')!=archive_digest:raise UpdateError('archive mismatch')
        # A valid newer delta may require an intermediate version.
        # Fully authenticate its descriptor before considering older releases.
        if delta and d.get('base_tag')!=current_tag:
            parse_descriptor(d,asset_url,current_tag=d.get('base_tag'),selected_channel=selected_channel)
            continue
        return parse_descriptor(d,asset_url,current_tag=current_tag,selected_channel=selected_channel)
    if selected_channel=="preview" or tag_channel(current_tag)=="preview":return None
    from .portable_delta import RecoveryRequired
    raise RecoveryRequired("no compatible update")

def parse_descriptor(d,asset_url,*,current_tag,selected_channel='stable'):
    """Also used by the explicitly trusted offline bootstrap descriptor."""
    if not isinstance(d,dict):raise UpdateError('invalid descriptor')
    tag=d.get('tag');schema=d.get('schema');delta=schema=='staratlas-update-delta-v2'
    if schema not in ('staratlas-update-v1','staratlas-update-delta-v2') or not eligible(current_tag,tag,selected_channel):raise UpdateError('invalid release identity or channel')
    if d.get('channel','stable')!=selected_channel:raise UpdateError('descriptor channel mismatch')
    names=_archive_names(tag,delta,current_tag if delta else None)
    name=d.get("archive_name")
    size=d.get('archive_size');h=d.get('archive_sha256');exe=d.get('exe_sha256');commit=d.get('source_commit');notes=d.get('notes_ko')
    if name not in names or asset_url!=_asset_url(tag,name) or type(size) is not int or not 0<size<=MAX_ARCHIVE or not isinstance(h,str) or not HEX.fullmatch(h):raise UpdateError('archive mismatch')
    if not isinstance(exe,str) or not HEX.fullmatch(exe) or not isinstance(commit,str) or not COMMIT.fullmatch(commit):raise UpdateError('bad source identity')
    if not isinstance(notes,list) or not 1<=len(notes)<=6 or any(not isinstance(n,str) or not 1<=len(n)<=90 or any(ord(c)<32 for c in n) for n in notes):raise UpdateError('invalid patch notes')
    line=None;manifest_hash=None
    if "lineage" in d or "target_manifest_sha256" in d:
        try:line=identity.parse_lineage(d.get("lineage"))
        except ValueError as error:raise UpdateError("invalid descriptor lineage") from error
        manifest_hash=d.get("target_manifest_sha256")
        if line!=identity.OFFICIAL or not isinstance(manifest_hash,str) or not HEX.fullmatch(manifest_hash):
            raise UpdateError("unsupported descriptor lineage")
    if selected_channel=='preview' and (line!=identity.OFFICIAL or not delta):raise UpdateError('preview requires reviewed code delta and explicit lineage')
    if not delta:return Release(tag,asset_url,size,h,exe,commit,tuple(notes),lineage=line,target_manifest_sha256=manifest_hash,channel=selected_channel)
    if d.get('base_tag')!=current_tag:
        from .portable_delta import RecoveryRequired
        raise RecoveryRequired('different installed version')
    extra=[d.get(k) for k in ('base_tree','target_tree','delta_manifest_sha256')]
    if any(not isinstance(v,str) or not HEX.fullmatch(v) for v in extra):raise UpdateError('invalid delta identity')
    return Release(tag,asset_url,size,h,exe,commit,tuple(notes),"delta",current_tag,*extra,archive_name=None if name==names[0] else name,lineage=line,target_manifest_sha256=manifest_hash,channel=selected_channel)

def download_verified(root,release,*,opener=_open,progress=lambda n,total:None):
    root=Path(root);folder=root/'.staratlas-update-cache'
    # Only the caller's initialized portable root can be used.
    if not root.is_dir() or root.is_symlink() or root.is_junction() or not (root/'state').is_dir():raise UpdateError('invalid install root')
    folder.mkdir(exist_ok=True)
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():raise UpdateError('invalid download folder')
    if release.format not in ('full','delta') or tag_channel(release.tag)!=release.channel:raise UpdateError('unsupported format or channel')
    if release.channel=='preview':identity.require_release(release)
    names=_archive_names(release.tag,release.format=="delta",release.base_tag)
    name=release.archive_name or names[0]
    if name not in names:raise UpdateError("invalid direct archive name")
    expected_url=_asset_url(release.tag,name)
    if release.archive_url!=expected_url or type(release.archive_size) is not int or not 0<release.archive_size<=MAX_ARCHIVE or not HEX.fullmatch(release.archive_sha256):raise UpdateError('invalid release')
    if shutil.disk_usage(root).free<release.archive_size+2*1024**3:raise UpdateError('not enough free space')
    temp=None;total=0;sha=hashlib.sha256()
    try:
        with tempfile.NamedTemporaryFile('wb',dir=folder,prefix='download-',suffix='.zip',delete=False) as f:
            temp=Path(f.name)
            with opener(release.archive_url) as response:
                if getattr(response,'status',200)!=200:raise UpdateError('download failed')
                while True:
                    block=response.read(1024*1024)
                    if not block:break
                    total+=len(block)
                    if total>release.archive_size:raise UpdateError('oversized archive')
                    sha.update(block);f.write(block);progress(total,release.archive_size)
            f.flush();os.fsync(f.fileno())
        if total!=release.archive_size or sha.hexdigest()!=release.archive_sha256:raise UpdateError('archive digest mismatch')
        return temp
    except BaseException:
        if temp is not None and temp.exists():temp.unlink()
        raise