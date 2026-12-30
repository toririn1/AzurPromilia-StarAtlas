using System;
using System.IO;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Diagnostics;
using System.Drawing;
using System.Collections;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class StarAtlasLauncher {
  static readonly Regex Tag = new Regex(@"^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$",RegexOptions.CultureInvariant);
  static readonly Regex Hash = new Regex(@"^[0-9a-f]{64}$",RegexOptions.CultureInvariant);
  static void Require(bool ok,string reason="설치 정보 또는 실행 파일 검증 실패") { if(!ok) throw new InvalidDataException(reason); }
  static bool NoLink(string path) { return (File.GetAttributes(path) & FileAttributes.ReparsePoint)==0; }
  static Dictionary<string,object> Read(string path) {
    Require(File.Exists(path)&&NoLink(path),"설치 정보 파일을 찾을 수 없음"); using(var s=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)) {
      Require(s.Length>0&&s.Length<=4096,"설치 정보 크기 오류"); using(var r=new StreamReader(s)) { var v=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(r.ReadToEnd());Require(v!=null);return v; }
    }
  }
  static string Text(Dictionary<string,object> data,string key) { object value; Require(data.TryGetValue(key,out value)&&value is string);return (string)value; }
  static string SafeDir(string path) { Require(Directory.Exists(path)&&NoLink(path),"설치 폴더 없음 또는 경로 오류");return path; }
  static string Digest(string p) { using(var f=File.OpenRead(p)) using(var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant(); }
  static Dictionary<string,object> RootPointer(string root) {
    root=SafeDir(Path.GetFullPath(root));SafeDir(Path.Combine(root,"state"));
    var marker=Read(Path.Combine(root,".staratlas-portable.json"));Require(marker.Count==1&&Text(marker,"schema")=="staratlas-portable-v1","설치 형식이 일치하지 않음");
    var ptr=Read(Path.Combine(root,"active-version.json"));Require(Text(ptr,"schema")=="staratlas-active-v1","버전 정보 형식 오류");return ptr;
  }
  static string VersionExe(string root,string tag,string digest) {
    Require(tag.Length<=80&&Tag.IsMatch(tag)&&Hash.IsMatch(digest),"버전 정보가 잘못됨");
    string versions=SafeDir(Path.Combine(root,"staratlas-versions"));string version=SafeDir(Path.Combine(versions,tag));
    string exe=Path.Combine(version,"StarAtlas.exe");Require(File.Exists(exe),"실행 파일이 없음");Require(NoLink(exe),"실행 파일 경로 오류");Require(Digest(exe)==digest,"실행 파일 손상 또는 변경");return exe;
  }
  internal static string Resolve(string root) {var ptr=RootPointer(root);return VersionExe(root,Text(ptr,"current"),Text(ptr,"exe_sha256"));}
  static string VerifyPrevious(string root,Dictionary<string,object> prev) {
    Require(prev!=null,"복구 가능한 이전 버전이 없음");string tag=Text(prev,"tag"),hash=Text(prev,"exe_sha256");string exe=VersionExe(root,tag,hash);string version=Path.GetDirectoryName(exe);string mf=Path.Combine(version,"BUILD_PROVENANCE.json");
    Require(File.Exists(mf)&&NoLink(mf)&&new FileInfo(mf).Length<=8*1024*1024,"이전 버전 검증 자료 없음");var js=new JavaScriptSerializer{MaxJsonLength=8*1024*1024,RecursionLimit=80};var manifest=js.Deserialize<Dictionary<string,object>>(File.ReadAllText(mf));
    Require(Text(manifest,"schema")=="staratlas-release-provenance-v1"&&Text(manifest,"release_tag")==tag&&Text(manifest,"exe_sha256")==hash&&manifest.ContainsKey("package_validated")&&true.Equals(manifest["package_validated"])&&manifest.ContainsKey("source_commit_binding_verified")&&true.Equals(manifest["source_commit_binding_verified"]),"이전 버전 검증 정보 불일치");
    var rows=manifest["package_files"] as IEnumerable;Require(rows!=null,"이전판 파일 목록 오류");var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);int count=0;bool found=false;
    foreach(object obj in rows){var row=obj as Dictionary<string,object>;Require(row!=null&&++count<=20000,"이전판 파일 목록 오류");string rel=Text(row,"path"),sha=Text(row,"sha256");Require(rel.Length>0&&rel.Length<=512&&Hash.IsMatch(sha)&&rel.IndexOf('\\')<0&&rel.IndexOf(':')<0,"이전판 경로 오류");string path=version;foreach(string part in rel.Split('/')){Require(part.Length>0&&part!="."&&part!=".."&&!part.EndsWith(".")&&!part.EndsWith(" "),"이전판 경로 오류");path=Path.Combine(path,part);Require(File.Exists(path)||Directory.Exists(path),"이전판 파일 누락");Require(NoLink(path),"이전판 링크 오류");}path=Path.GetFullPath(path);Require(path.StartsWith(version+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)&&seen.Add(path)&&File.Exists(path),"이전판 경로 오류");long n=Convert.ToInt64(row["size"]);Require(n>=0&&n<=1024L*1024*1024&&new FileInfo(path).Length==n&&Digest(path)==sha,"이전판 파일 손상");if(rel=="StarAtlas.exe")found=true;}
    Require(found&&count>1,"이전판 파일 검증 실패");return exe;
  }
  static bool OtherInstance() {try{int self=Process.GetCurrentProcess().Id;foreach(var p in Process.GetProcessesByName("StarAtlas"))using(p){if(p.Id!=self&&!p.HasExited)return true;}return false;}catch{return true;}}
  static void Atomic(string path,string content){string tmp=Path.Combine(Path.GetDirectoryName(path),".launcher-"+Guid.NewGuid().ToString("N")+".tmp");try{using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){byte[] b=new UTF8Encoding(false).GetBytes(content);f.Write(b,0,b.Length);f.Flush(true);}Require(File.Exists(path)&&NoLink(path),"설치 정보 변경됨");File.Replace(tmp,path,null);}finally{if(File.Exists(tmp))File.Delete(tmp);}}
  static string RecoverPrevious(string root) {
    bool created;using(var mutex=new Mutex(false,@"Local\APStarAtlasOverlay_SingleInstance_v1",out created)){
      Require(created&&!OtherInstance(),"StarAtlas가 이미 실행 중");return RecoverPointer(root,OtherInstance);}}
  static string RecoverPointer(string root,Func<bool> busy){var ptr=RootPointer(root);string file=Path.Combine(root,"active-version.json"),old=File.ReadAllText(file);object value;Require(ptr.TryGetValue("previous",out value)&&value is Dictionary<string,object>,"복구 가능한 이전 버전 없음");var prev=(Dictionary<string,object>)value;string exe=VerifyPrevious(root,prev);Require(Text(prev,"tag")!=Text(ptr,"current")&&!busy()&&File.ReadAllText(file)==old,"설치 상태가 변경됨");
      // Keep the verified failure identity. New clients skip only that exact binary.
      string failedTag=Text(ptr,"current"),failedHash=Text(ptr,"exe_sha256");
      try{if(Tag.IsMatch(failedTag)&&Hash.IsMatch(failedHash)){string logs=Path.Combine(root,"state","logs");Directory.CreateDirectory(logs);SafeDir(logs);string bad=Path.Combine(logs,"failed_update.json");string json=new JavaScriptSerializer().Serialize(new Dictionary<string,object>{{"tag",failedTag},{"exe_sha256",failedHash}});if(File.Exists(bad))Atomic(bad,json);else using(var f=new FileStream(bad,FileMode.CreateNew,FileAccess.Write)){var bytes=Encoding.UTF8.GetBytes(json);f.Write(bytes,0,bytes.Length);f.Flush(true);}}}catch{}
      // Prior released clients do not know the blocked-binary record. Disable only
      // their automatic reinstallation so recovery cannot loop. A new client keeps it.
      string previousTag=Text(prev,"tag");var match=Regex.Match(previousTag,@"^v1\.2\.0-beta\.(\d+)$");int beta;bool guardAware=match.Success&&Int32.TryParse(match.Groups[1].Value,out beta)&&beta>=10;
      string prefs=Path.Combine(root,"state","update_ui_preferences.json");if(!guardAware&&File.Exists(prefs)){var settings=Read(prefs);settings["automatic"]=false;Atomic(prefs,new JavaScriptSerializer().Serialize(settings));}
      var next=new Dictionary<string,object>{{"schema","staratlas-active-v1"},{"current",Text(prev,"tag")},{"exe_sha256",Text(prev,"exe_sha256")},{"previous",null}};Atomic(file,new JavaScriptSerializer().Serialize(next));return exe;
  }
  static string Reason(Exception e){if(e is UnauthorizedAccessException)return "설치 파일 접근 권한 거부 (실행 권한 확인 필요)";if(e is InvalidDataException)return e.Message.Length<=180?e.Message:"설치 파일 검증 실패";if(e is System.ComponentModel.Win32Exception)return "Windows 실행 실패 ("+((System.ComponentModel.Win32Exception)e).NativeErrorCode+")";return e.GetType().Name+" (0x"+e.HResult.ToString("X8")+")";}
  static string Note(string root,string stage,Exception error,string recovery){string version="확인 불가";try{var p=RootPointer(root);string v=Text(p,"current");if(Tag.IsMatch(v)&&v.Length<=80)version=v;}catch{}return "StarAtlas 실행 상태\r\n시각: "+DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+"\r\n버전: "+version+"\r\n단계: "+stage+"\r\n원인: "+Reason(error)+"\r\n자동 복구: "+recovery+"\r\n진행 기록은 변경하지 않았습니다.";}
  static string LogFailure(string root,string report){try{string state=SafeDir(Path.Combine(root,"state"));string logs=Path.Combine(state,"logs");if(!Directory.Exists(logs))Directory.CreateDirectory(logs);SafeDir(logs);string p=Path.Combine(logs,"launcher_failure.log");if(File.Exists(p)&&!NoLink(p))return null;File.WriteAllText(p,report,new UTF8Encoding(false));return logs;}catch{return null;}}
  static void ShowFailure(string report,string logs){Application.EnableVisualStyles();using(var f=new Form{Text="StarAtlas 실행 문제",Width=520,Height=300,StartPosition=FormStartPosition.CenterScreen,Font=new Font("Malgun Gothic",10),MinimizeBox=false,MaximizeBox=false}){var panel=new TableLayoutPanel{Dock=DockStyle.Fill,Padding=new Padding(14),RowCount=3,ColumnCount=1};panel.RowStyles.Add(new RowStyle(SizeType.Absolute,36));panel.RowStyles.Add(new RowStyle(SizeType.Percent,100));panel.RowStyles.Add(new RowStyle(SizeType.Absolute,40));panel.Controls.Add(new Label{Text="실행하지 못했어요. 진행 기록은 안전합니다.",Dock=DockStyle.Fill});panel.Controls.Add(new TextBox{Text=report,Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,Dock=DockStyle.Fill});var row=new FlowLayoutPanel{Dock=DockStyle.Fill};var copy=new Button{Text="오류 정보 복사",Width=155,Height=32};copy.Click+=(s,e)=>{try{Clipboard.SetText(report);copy.Text="복사 완료 ✓";}catch{}};row.Controls.Add(copy);var open=new Button{Text="로그 폴더 열기",Width=145,Height=32,Enabled=logs!=null};open.Click+=(s,e)=>{try{Process.Start("explorer.exe","\""+logs+"\"");}catch{}};row.Controls.Add(open);var close=new Button{Text="닫기",Width=85,Height=32,DialogResult=DialogResult.OK};row.Controls.Add(close);panel.Controls.Add(row);f.Controls.Add(panel);f.AcceptButton=copy;f.CancelButton=close;f.ShowDialog();}}
  static void Start(string exe){if(String.IsNullOrEmpty(Environment.GetEnvironmentVariable("OPENBLAS_NUM_THREADS")))Environment.SetEnvironmentVariable("OPENBLAS_NUM_THREADS","1",EnvironmentVariableTarget.Process);var start=new ProcessStartInfo(exe);start.WorkingDirectory=Path.GetDirectoryName(exe);start.UseShellExecute=true;
    // A second launch should simply restore the user's existing app. Otherwise
    // observe early termination, never terminate or compete with a live process.
    bool monitor=!OtherInstance();string mark=null,token=null;
    if(monitor)try{string root=Path.GetDirectoryName(Path.GetDirectoryName(Path.GetDirectoryName(exe)));string cache=Path.Combine(root,".staratlas-update-cache");Directory.CreateDirectory(cache);SafeDir(cache);token=Guid.NewGuid().ToString("N");mark=Path.Combine(cache,"ready-"+token);Environment.SetEnvironmentVariable("AP_UPDATE_HEALTH_TOKEN",token,EnvironmentVariableTarget.Process);}catch{mark=null;token=null;}
    Process child=null;try{child=Process.Start(start);}finally{if(token!=null)Environment.SetEnvironmentVariable("AP_UPDATE_HEALTH_TOKEN",null,EnvironmentVariableTarget.Process);}
    if(child==null||!monitor)return;using(child){for(int i=0;i<125;i++){
      if(mark!=null&&File.Exists(mark)&&NoLink(mark)){try{if(File.ReadAllText(mark)==token){File.Delete(mark);return;}}catch(IOException){}catch(UnauthorizedAccessException){}}
      bool exited=false;int code=0;try{exited=child.WaitForExit(200);if(exited)code=child.ExitCode;}catch(System.ComponentModel.Win32Exception){return;}catch(InvalidOperationException){return;}
      if(exited){if(code!=0)throw new InvalidDataException("프로그램이 시작 중 종료됨 (0x"+code.ToString("X8")+")");return;}
    }}
  }
  static bool Elevated(){using(var identity=WindowsIdentity.GetCurrent())return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);}
  static void RelaunchElevated(string root){var psi=new ProcessStartInfo(Application.ExecutablePath);psi.WorkingDirectory=root;psi.UseShellExecute=true;psi.Verb="runas";Process.Start(psi);}
  [STAThread] static int Main(string[] args) {
    bool validate=args.Length==1&&args[0]=="--validate-only";string root=AppDomain.CurrentDomain.BaseDirectory;string stage="설치 정보 검사";
    try{Require(args.Length==0||validate);
      // The packed app already requires elevation. Elevate before reading its
      // private update-created folders, rather than after verification. This
      // uses Windows' normal UAC; --validate-only remains strictly read-only.
      if(!validate&&!Elevated()){stage="관리자 권한 확인";RelaunchElevated(root);return 0;}
      string exe=Resolve(root);if(validate)return 0;stage="지도 자료 검사";if(!StarAtlasAssetBootstrap.Ensure(root,exe))return 0;stage="프로그램 시작";Start(exe);return 0;}
    catch(Exception ex){if(validate)return 1;if(ex is System.ComponentModel.Win32Exception&&((System.ComponentModel.Win32Exception)ex).NativeErrorCode==1223)return 0;string recovery="복구하지 못함";try{Require(stage!="관리자 권한 확인","관리자 권한을 먼저 허용해 주세요.");string old=RecoverPrevious(root);LogFailure(root,Note(root,stage,ex,"검증된 이전판으로 복귀, 실패 버전 재설치 방지"));Start(old);return 0;}catch(Exception rollback){recovery=Reason(rollback);}string report=Note(root,stage,ex,recovery);ShowFailure(report,LogFailure(root,report));return 1;}
  }
}