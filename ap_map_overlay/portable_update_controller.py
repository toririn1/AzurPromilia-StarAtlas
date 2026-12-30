"""One-click portable update transaction. No user data or game process changes."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import subprocess,sys,threading,os,time,secrets,re
from . import portable_activation as activation
from . import portable_update as staging
from . import release_channel as channel
from . import portable_delta as delta
from .portable_delta import RecoveryRequired
from . import update_error_state as errors
from . import preview_channel as preview
class RejectedRelease(RecoveryRequired):pass

@dataclass(frozen=True)
class PendingUpdate:
    root:Path
    current:activation.Version
    target:activation.Version
    release:channel.Release

_lock=threading.Lock()
_pending:PendingUpdate|None=None

def installed_root(exe=None):
    """Only the explicit, already initialized portable layout is eligible."""
    if exe is None:
        if not getattr(sys,'frozen',False):return None
        exe=Path(sys.executable)
    else:exe=Path(exe)
    exe=exe.resolve();version=exe.parent
    if exe.name!='StarAtlas.exe' or version.parent.name!='staratlas-versions':return None
    root=version.parent.parent
    try:
        p=activation.read_pointer(root)
        if p.current.tag!=version.name or activation.executable(root,p.current)!=exe:return None
        return root
    except (OSError,ValueError):return None

def check_available():
    root=installed_root()
    if root is None:return None
    current=activation.read_pointer(root).current.tag
    offer=preview.check(root,current) if preview.enabled(root) else channel.check_release(current)
    if offer is not None and errors.is_failed(root,offer):raise RejectedRelease("known failed update")
    return offer

def prepare_update(release,*,progress=lambda n,total:None,root=None,downloader=channel.download_verified,stager=staging.stage_verified_zip):
    if root is None:root=installed_root()
    if root is None:raise activation.ActivationError('unsupported install layout')
    root=Path(root);pointer=activation.read_pointer(root)
    if errors.is_failed(root,release):raise RejectedRelease("known failed update")
    errors.record(root,"prepare","start",target=release)
    if channel._key(release.tag)<=channel._key(pointer.current.tag):raise activation.ActivationError('not a newer version')
    if release.format not in ("full","delta"):raise activation.ActivationError("unsupported format")
    base=None
    if release.format=="delta":_,_,base=delta.verified_base(root,release)
    target=activation.Version(release.tag,release.exe_sha256)
    existing=root/'staratlas-versions'/release.tag
    if existing.exists():
        if not existing.is_dir() or existing.is_symlink() or existing.is_junction():raise activation.ActivationError('invalid staged directory')
        if release.format=="delta":delta.verify_target(existing,release,base)
        else:staging._verify_manifest(existing,release.tag,activation.EXE,release.source_commit)
        stage=existing
    else:
        archive=Path(preview.download(root,release,progress) if downloader is channel.download_verified and preview.enabled(root) else downloader(root,release,progress=progress))
        try:
            if release.format=="delta":stage=delta.stage_delta(archive,root,release)
            else:stage=stager(archive,root,tag=release.tag,digest=release.archive_sha256,commit=release.source_commit,exe_name=activation.EXE)
        finally:
            cache=root/'.staratlas-update-cache'
            if archive.parent==cache and archive.name.startswith('download-') and archive.suffix=='.zip' and archive.is_file() and not archive.is_symlink() and not archive.is_junction():
                try:archive.unlink()
                except OSError:pass
    # Bind the staged binary to the release descriptor as well as its manifest.
    if activation.executable(root,target).parent!=stage:raise activation.ActivationError('staged binary mismatch')
    if activation.read_pointer(root)!=pointer:raise activation.ActivationError('install version changed')
    errors.record(root,"prepare","verified",target=target)
    return PendingUpdate(root,pointer.current,target,release)

def arm_restart(pending):
    """UI calls only after explicit user's update action and staging success."""
    global _pending
    with _lock:
        if _pending is not None:raise activation.ActivationError('update already queued')
        if installed_root()!=pending.root:raise activation.ActivationError('wrong install root')
        _pending=pending

def cancel_restart():
    global _pending
    with _lock:_pending=None

def pending_restart():
    with _lock:return _pending is not None

def mark_startup_ready():
    """One-shot acknowledgement after the updated app enters its UI event loop."""
    token=os.environ.pop('AP_UPDATE_HEALTH_TOKEN','')
    if not re.fullmatch(r'[0-9a-f]{32}',token):return
    root=installed_root()
    if root is None:return
    folder=root/'.staratlas-update-cache'
    if not folder.is_dir() or folder.is_symlink() or folder.is_junction():return
    path=folder/('ready-'+token)
    try:
        with path.open('x',encoding='ascii') as f:f.write(token)
    except OSError:pass

def _launch_and_check(path,root,*,monitor,popen=subprocess.Popen,clock=time.monotonic,sleep=time.sleep):
    if not monitor:
        popen([str(path)],cwd=str(path.parent),shell=False,env={**os.environ,"AP_UPDATE_RESUME_QUIET":"1","AP_UPDATE_RESUME_FAILED":"1"});return True
    folder=root/'.staratlas-update-cache';folder.mkdir(exist_ok=True)
    if not folder.is_dir() or folder.is_symlink() or folder.is_junction():raise OSError('unsafe health folder')
    token=secrets.token_hex(16);marker=folder/('ready-'+token)
    env={**os.environ,'AP_UPDATE_HEALTH_TOKEN':token,'AP_UPDATE_RESUME_QUIET':'1'}
    child=popen([str(path)],cwd=str(path.parent),shell=False,env=env)
    deadline=clock()+25
    while clock()<deadline:
        if marker.is_file() and not marker.is_symlink() and not marker.is_junction():
            try:
                if marker.read_text(encoding='ascii')==token:
                    marker.unlink();return True
            except OSError:pass
        if child.poll() is not None:raise OSError('updated process exited before startup')
        sleep(.2)
    # A live process is not forcibly terminated. Native startup is unconfirmed,
    # but automatic rollback while it may still own the state would be unsafe.
    return False

def finish_after_exit(exit_code):
    """Entry script invokes after main() returns and all app cleanup finishes."""
    global _pending
    with _lock:p=_pending;_pending=None
    if p is None or exit_code!=0:return None
    def verified(path,v):
        try:
            if p.release.format=="delta":
                _,_,base=delta.verified_base(p.root,p.release)
                delta.verify_target(path,p.release,base)
            else:staging._verify_manifest(path,v.tag,activation.EXE,p.release.source_commit)
            return activation._hash(path/activation.EXE)==v.exe_sha256
        except (OSError,ValueError):return False
    health=[]
    def launch(path):
        target_launch=path.parent.name==p.target.tag
        errors.record(p.root,"startup","launch",target=p.target if target_launch else p.current)
        try:health.append(_launch_and_check(path,p.root,monitor=target_launch,popen=subprocess.Popen))
        except OSError as error:
            if target_launch:errors.mark_failed(p.root,p.target,error)
            raise
    try:
        activated=activation.activate_after_clean_exit(p.root,expected_current=p.current,target=p.target,clean_exit=True,verify_stage=verified,launch=launch)
    except (OSError,ValueError) as error:
        errors.record(p.root,"activation","failed",target=p.target,error=error)
        # A verification failure before activation should not strand users with
        # a closed overlay. Only relaunch the still-current verified old build.
        if activation.read_pointer(p.root).current!=p.current:raise
        old=activation.executable(p.root,p.current)
        if activation.read_pointer(p.root).current!=p.current:raise
        _launch_and_check(old,p.root,monitor=False,popen=subprocess.Popen)
        return False
    # Timed-out but running child: never terminate or launch a competing app.
    # Pointer is already committed, but startup must not be reported verified.
    result=None if activated and health and health[-1] is False else activated
    errors.record(p.root,"activation","unconfirmed" if result is None else "ready" if result else "rolled_back",target=p.target)
    return result