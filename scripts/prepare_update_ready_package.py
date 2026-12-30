"""Prepare a new local update-ready portable package from a validated onedir build."""
import argparse,hashlib,json,os,shutil,subprocess,zipfile
from pathlib import Path
from release_provenance import digest_rows

def hash_file(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--zip',type=Path,required=True);p.add_argument('--tag',required=True);args=p.parse_args()
    from re import fullmatch
    if not fullmatch(r'v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-beta\.(?:0|[1-9][0-9]*))?',args.tag):raise ValueError('invalid release tag')
    source=Path(__file__).resolve().parents[1];dist=source/'dist'/'StarAtlas';root=args.root.absolute();archive=args.zip.absolute()
    if root.exists() or archive.exists() or not dist.is_dir() or dist.is_symlink() or dist.is_junction():raise ValueError('existing or invalid package folder')
    if shutil.disk_usage(root.parent).free<5*1024**3+300*1024**2:raise ValueError('insufficient free space')
    m=json.loads((dist/'BUILD_PROVENANCE.json').read_text(encoding='utf8'));assert m['package_validated'] and m['source_commit_binding_verified'] and m['release_isolation_screen_passed'] and m['release_tag']==args.tag and m['validation']['exe_name']=='StarAtlas.exe'
    rows={r['path']:r for r in m['package_files']};files={x.relative_to(dist).as_posix():x for x in dist.rglob('*') if x.is_file()};assert set(files)==set(rows)|{'BUILD_PROVENANCE.json'} and digest_rows(m['package_files'])==m['package_tree_sha256']
    assert all(not x.is_symlink() and not x.is_junction() and x.resolve().is_relative_to(dist.resolve()) for x in dist.rglob('*'))
    for name,row in rows.items():assert hash_file(files[name])==row['sha256'] and files[name].stat().st_size==row['size']
    root.mkdir();(root/'state').mkdir();(root/'staratlas-versions').mkdir();version=root/'staratlas-versions'/args.tag;assert dist.resolve().is_relative_to(source.resolve()) and version.parent.resolve().is_relative_to(root.resolve()) and not version.exists();dist.rename(version)
    for name,row in rows.items():assert hash_file(version/name)==row['sha256']
    (root/'.staratlas-portable.json').write_text('{"schema":"staratlas-portable-v1"}',encoding='utf8');(root/'active-version.json').write_text(json.dumps({'schema':'staratlas-active-v1','current':args.tag,'exe_sha256':m['exe_sha256'],'previous':None}),encoding='utf8')
    from staratlas_brand_icon import write_icon
    from tempfile import TemporaryDirectory
    csc=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Microsoft.NET'/'Framework64'/'v4.0.30319'/'csc.exe'
    with TemporaryDirectory(prefix='staratlas-brand-',dir=root.parent) as tmp:
        icon=write_icon(Path(tmp)/'staratlas-original.ico')
        subprocess.run([str(csc),'/nologo','/target:winexe','/platform:x64','/optimize+','/r:System.Web.Extensions.dll','/r:System.Windows.Forms.dll','/r:System.Drawing.dll','/r:System.IO.Compression.dll','/win32icon:'+str(icon),'/out:'+str(root/'StarAtlas.exe'),str(source/'scripts'/'StarAtlasLauncher.cs'),str(source/'scripts'/'StarAtlasAssetBootstrap.cs')],check=True)
    # Validation-only mode never starts the real overlay executable.
    subprocess.run([str(root/'StarAtlas.exe'),'--validate-only'],check=True,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    (root/'먼저 읽어주세요.txt').write_text('StarAtlas 로컬 시험판\n압축을 폴더째 풀고 StarAtlas.exe를 실행하세요.\nstate 폴더는 기록 및 설정이 들어가는 공통 폴더입니다. 삭제하지 마세요.\n새 업데이트가 있을 때 홈의 업데이트 버튼을 누르면 파일 확인 후 정상 종료 및 재시작을 요청합니다. 아직 실제 공개 릴리스 채널로의 다운로드 및 게임 실행은 검증 전입니다.\n이 시험판은 미서명이며 게임 내 표시 기능은 관리자 권한 요청이 나타날 수 있습니다.\n지도/이미지/런타임 라이선스 재배포 검토는 별도입니다. 공개 배포 승인본이 아닙니다.\n',encoding='utf-8-sig')
    assert not any((root/'state').iterdir())
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for f in sorted(root.rglob('*')):
            assert not f.is_symlink() and not f.is_junction() and f.resolve().is_relative_to(root.resolve());z.write(f,root.name+'/'+f.relative_to(root).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None;names=z.namelist();assert root.name+'/StarAtlas.exe' in names and root.name+'/state/' in names and not any(n.startswith(root.name+'/state/') and n!=root.name+'/state/' for n in names);assert not any(n.lower().endswith(('.cmd','.ps1','.bat')) for n in names)
    print(json.dumps({'zip':str(archive),'size':archive.stat().st_size,'sha256':hash_file(archive),'exe_sha256':m['exe_sha256'],'launcher_sha256':hash_file(root/'StarAtlas.exe'),'source_commit':m['source_commit'],'validated':True,'native_launch_test':False,'auto_update_live_test':False,'public_distribution_approved':m['public_distribution_approved']},ensure_ascii=False))
if __name__=='__main__':main()