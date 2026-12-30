using System;
using System.IO;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Security.Cryptography;
using System.Diagnostics;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class StarAtlasLauncher {
  static readonly Regex Tag = new Regex(@"^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$",RegexOptions.CultureInvariant);
  static readonly Regex Hash = new Regex(@"^[0-9a-f]{64}$",RegexOptions.CultureInvariant);
  static void Require(bool ok) { if(!ok) throw new InvalidDataException("설치 정보 또는 실행 파일을 확인하지 못했어요. 진행 기록은 변경하지 않았어요."); }
  static bool NoLink(string path) { return (File.GetAttributes(path) & FileAttributes.ReparsePoint)==0; }
  static Dictionary<string,object> Read(string path) {
    Require(File.Exists(path)&&NoLink(path)); using(var s=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)) {
      Require(s.Length>0&&s.Length<=4096); using(var r=new StreamReader(s)) { var v=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(r.ReadToEnd());Require(v!=null);return v; }
    }
  }
  static string Text(Dictionary<string,object> data,string key) { object value; Require(data.TryGetValue(key,out value)&&value is string);return (string)value; }
  static string SafeDir(string path) { Require(Directory.Exists(path)&&NoLink(path));return path; }
  static string Digest(string p) { using(var f=File.OpenRead(p)) using(var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant(); }
  internal static string Resolve(string root) {
    root=SafeDir(Path.GetFullPath(root));SafeDir(Path.Combine(root,"state"));
    var marker=Read(Path.Combine(root,".staratlas-portable.json"));Require(marker.Count==1&&Text(marker,"schema")=="staratlas-portable-v1");
    var ptr=Read(Path.Combine(root,"active-version.json"));Require(Text(ptr,"schema")=="staratlas-active-v1");
    string tag=Text(ptr,"current"),digest=Text(ptr,"exe_sha256");Require(tag.Length<=80&&Tag.IsMatch(tag)&&Hash.IsMatch(digest));
    string versions=SafeDir(Path.Combine(root,"staratlas-versions"));string version=SafeDir(Path.Combine(versions,tag));
    string exe=Path.Combine(version,"StarAtlas.exe");Require(File.Exists(exe)&&NoLink(exe)&&Digest(exe)==digest);return exe;
  }
  [STAThread] static int Main(string[] args) {
    bool validate=args.Length==1&&args[0]=="--validate-only";
    try {
      Require(args.Length==0||validate);string exe=Resolve(AppDomain.CurrentDomain.BaseDirectory);
      if(validate)return 0;
      if(!StarAtlasAssetBootstrap.Ensure(AppDomain.CurrentDomain.BaseDirectory,exe))return 0;
      if(String.IsNullOrEmpty(Environment.GetEnvironmentVariable("OPENBLAS_NUM_THREADS")))Environment.SetEnvironmentVariable("OPENBLAS_NUM_THREADS","1",EnvironmentVariableTarget.Process);
      var start=new ProcessStartInfo(exe);start.WorkingDirectory=Path.GetDirectoryName(exe);start.UseShellExecute=true;Process.Start(start);return 0;
    } catch(Exception) {
      if(!validate)MessageBox.Show("설치 정보나 실행 파일을 확인하지 못했어요. 기존 진행 기록은 그대로 유지돼요. 다시 실행하거나 지원을 요청해 주세요.","StarAtlas",MessageBoxButtons.OK,MessageBoxIcon.Warning);
      return 1;
    }
  }
}