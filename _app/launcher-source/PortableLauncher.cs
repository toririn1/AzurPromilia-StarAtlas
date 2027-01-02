using System;
using System.IO;
using System.Net;
using System.Text;
using System.Diagnostics;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Threading;
using System.ComponentModel;
using System.Windows.Forms;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;

internal static class Launcher {
 const string ManifestSha="ddafa2e0540befbf9066e8b47a8c935db34f5218ba139338607151fba7cc750c";
 const string RuntimeUrl="https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.12.16%2B20261211-x86_64-pc-windows-msvc-install_only.tar.gz";
 const string RuntimeSha="f9dad5bbd14035202bf9598e2032ac15d3036b6ab3e1acaaa13d3f9986168b82";
 const long ArchiveCap=100L*1024*1024;
 static string Root,App,Source,Runtime,Work;
 static string ReadyText { get { return RuntimeSha+"\n"+Hash(Path.Combine(Source,"requirements-windows-py312.lock.txt"))+"\n"; } }
 static string Python(string runtime) { return Path.Combine(runtime,"python","python.exe"); }
 static string Manifest { get { return Path.Combine(App,"clean-source-manifest.json"); } }
 static string Installed { get { return Path.Combine(App,"StarAtlas-Manual"); } }
 static string Title="StarAtlas \ud3ec\ud130\ube14";
 [DllImport("advapi32.dll", SetLastError=true)] static extern bool OpenProcessToken(IntPtr proc,uint access,out IntPtr token);
 [DllImport("advapi32.dll", SetLastError=true)] static extern bool GetTokenInformation(IntPtr token,int kind,out int value,int len,out int actual);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
 internal static bool Elevated() {
  IntPtr token;
  if(!OpenProcessToken(Process.GetCurrentProcess().Handle,8,out token))throw new IOException("Token query failed");
  try { int value,bytes; if(!GetTokenInformation(token,20,out value,4,out bytes)||bytes!=4)throw new IOException("Token query failed");return value!=0; }
  finally{CloseHandle(token);}
 }
 static string Hash(string p){using(var f=File.OpenRead(p))using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();}
 static string HashText(string s){using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(Encoding.UTF8.GetBytes(s))).Replace("-","").ToLowerInvariant();}
 static void Plain(string path) {
  path=Path.GetFullPath(path);
  for(string p=path;!String.IsNullOrEmpty(p);p=Path.GetDirectoryName(p)) {
   try { if((File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)throw new IOException("Linked path refused: "+p); }
   catch(FileNotFoundException){}catch(DirectoryNotFoundException){}
  }
 }
 static string Inside(string root,string rel) {
  if(String.IsNullOrWhiteSpace(rel)||Path.IsPathRooted(rel)||rel.IndexOf('\\')>=0||rel.IndexOf(':')>=0)throw new IOException("Invalid source path");
  foreach(var part in rel.Split('/'))if(part=="."||part==".."||part.Length==0||part.EndsWith(".")||part.EndsWith(" ")||part.IndexOfAny(Path.GetInvalidFileNameChars())>=0)throw new IOException("Invalid source path");
  string p=Path.GetFullPath(Path.Combine(root,rel.Replace('/',Path.DirectorySeparatorChar)));
  if(!p.StartsWith(root.TrimEnd('\\')+"\\",StringComparison.OrdinalIgnoreCase))throw new IOException("Invalid source path");Plain(p);return p;
 }
 static void VerifySourceAt(string root,string manifest) {
  Plain(manifest);if(Hash(manifest)!=ManifestSha)throw new IOException("Source manifest mismatch");
  var j=new JavaScriptSerializer();j.MaxJsonLength=2*1024*1024;
  var obj=j.DeserializeObject(File.ReadAllText(manifest)) as Dictionary<string,object>;
  var rows=obj["files"] as object[];if(rows==null||rows.Length!=218)throw new IOException("Source list mismatch");
  var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
  foreach(var row in rows) {var x=(Dictionary<string,object>)row;string n=(string)x["path"];string p=Inside(root,n);if(!seen.Add(n)||new FileInfo(p).Length!=Convert.ToInt64(x["size"])||Hash(p)!=(string)x["sha256"])throw new IOException("Source mismatch: "+n);}
 }
 static string Q(string s) {
  if(s.IndexOf('\0')>=0)throw new ArgumentException();
  var b=new StringBuilder("\"");int slash=0;
  foreach(char c in s){if(c=='\\'){slash++;continue;}if(c=='"'){b.Append('\\',slash*2+1);b.Append(c);}else{b.Append('\\',slash);b.Append(c);}slash=0;}
  b.Append('\\',slash*2);b.Append('"');return b.ToString();
 }
 static ProcessStartInfo Child(string exe,string cwd,params string[] args) {
  Plain(exe);Plain(cwd);var psi=new ProcessStartInfo(exe);
  var quoted=new List<string>();foreach(string a in args)quoted.Add(Q(a));psi.Arguments=String.Join(" ",quoted.ToArray());
  psi.WorkingDirectory=cwd;psi.UseShellExecute=false;psi.CreateNoWindow=true;psi.WindowStyle=ProcessWindowStyle.Hidden;
  psi.RedirectStandardOutput=true;psi.RedirectStandardError=true;psi.EnvironmentVariables.Clear();
  string win=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
  foreach(string k in new[]{"SystemRoot","WINDIR","SystemDrive","COMSPEC","OS","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER","NUMBER_OF_PROCESSORS"}){string v=Environment.GetEnvironmentVariable(k);if(!String.IsNullOrEmpty(v))psi.EnvironmentVariables[k]=v;}
  psi.EnvironmentVariables["PATH"]=Path.Combine(win,"System32")+";"+win;
  string home=Path.Combine(Work,"home"),temp=Path.Combine(Work,"tmp"),roam=Path.Combine(home,"roam"),local=Path.Combine(home,"local");
  foreach(string d in new[]{home,temp,roam,local,Path.Combine(home,"Desktop"),Path.Combine(home,"Documents"),Path.Combine(home,"Downloads")}){Plain(d);Directory.CreateDirectory(d);}
  foreach(string k in new[]{"HOME","USERPROFILE"})psi.EnvironmentVariables[k]=home;
  foreach(string k in new[]{"TEMP","TMP"})psi.EnvironmentVariables[k]=temp;
  psi.EnvironmentVariables["APPDATA"]=roam;psi.EnvironmentVariables["LOCALAPPDATA"]=local;
  psi.EnvironmentVariables["PYTHONNOUSERSITE"]="1";psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";
  psi.EnvironmentVariables["PIP_CONFIG_FILE"]="nul";psi.EnvironmentVariables["PIP_DISABLE_PIP_VERSION_CHECK"]="1";
  psi.EnvironmentVariables["OPENBLAS_NUM_THREADS"]="1";psi.EnvironmentVariables["AP_DISABLE_UPDATE_CHECK"]="1";
  psi.EnvironmentVariables["AP_DISABLE_WORKSHOP"]="1";psi.EnvironmentVariables["AP_DISABLE_RELEASE_NOTES"]="1";
  return psi;
 }
 static int Run(string exe,string cwd,int timeout,params string[] args) {
  var info=Child(exe,cwd,args);var output=new StringBuilder();object gate=new object();
  using(var p=new Process()){p.StartInfo=info;
   DataReceivedEventHandler add=(sender,e)=>{if(e.Data!=null)lock(gate){if(output.Length<262144)output.AppendLine(e.Data);}};
   p.OutputDataReceived+=add;p.ErrorDataReceived+=add;
   if(!p.Start())throw new IOException("Child did not start");p.BeginOutputReadLine();p.BeginErrorReadLine();
   if(timeout>0&&!p.WaitForExit(timeout)){p.Kill();p.WaitForExit(5000);throw new IOException("Preparation step timed out");}
   p.WaitForExit();
   lock(gate){string log=Path.Combine(Work,"last-step.log");Plain(log);File.WriteAllText(log,output.ToString(),Encoding.UTF8);}
   return p.ExitCode;
  }
 }
 static bool CheckRuntime(string path,bool marker) {
  Plain(path);if(!File.Exists(Python(path)))return false;
  if(marker){string ready=Path.Combine(path,"ready.txt");Plain(ready);if(!File.Exists(ready)||File.ReadAllText(ready)!=ReadyText)return false;}
  if(Run(Python(path),Source,10000,"-I","-B","-c","import sys, pathlib; r=pathlib.Path(sys.executable).resolve().parent; assert sys.version_info[:3]==(3,12,16) and pathlib.Path(sys.prefix).resolve()==r and pathlib.Path(sys.base_prefix).resolve()==r and all(pathlib.Path(p).resolve().is_relative_to(r) for p in sys.path if p)")!=0)return false;
  return Run(Python(path),Source,30000,"-I","-B",Path.Combine(Source,"manual_runtime.py"),"probe")==0;
 }
 internal static bool AllowedDownload(Uri u) {
  return u.Scheme=="https"&&u.IsDefaultPort&&String.IsNullOrEmpty(u.UserInfo)&&(u.Host=="github.com"||u.Host=="release-assets.githubusercontent.com"||u.Host=="objects.githubusercontent.com");
 }
 static void Download(string path,BackgroundWorker worker) {
  var url=new Uri(RuntimeUrl);ServicePointManager.SecurityProtocol=(SecurityProtocolType)3072;
  for(int count=0;count<6;count++) {
   if(!AllowedDownload(url))throw new IOException("Unexpected download host");
   var req=(HttpWebRequest)WebRequest.Create(url);req.AllowAutoRedirect=false;req.Timeout=60000;req.ReadWriteTimeout=60000;req.UserAgent="StarAtlas-Portable-Preview";
   using(var resp=(HttpWebResponse)req.GetResponse()){
    int status=(int)resp.StatusCode;
    if(status>=300&&status<400){url=new Uri(url,resp.Headers["Location"]);continue;}
    if(status!=200||resp.ContentLength>ArchiveCap)throw new IOException("Invalid runtime response");
    using(var input=resp.GetResponseStream())using(var output=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
     byte[] buf=new byte[128*1024];long total=0;int n;
     while((n=input.Read(buf,0,buf.Length))>0){if(worker.CancellationPending)throw new OperationCanceledException();total+=n;if(total>ArchiveCap)throw new IOException("Runtime download exceeds size limit");output.Write(buf,0,n);}
    }
    if(Hash(path)!=RuntimeSha)throw new IOException("Runtime SHA256 mismatch");return;
   }
  }throw new IOException("Too many download redirects");
 }
 static void Report(BackgroundWorker w,string msg){w.ReportProgress(0,msg);if(w.CancellationPending)throw new OperationCanceledException();}
 static void Prepare(BackgroundWorker w) {
  PrepareCore(w,Download,ExtractRuntime,InstallDeps,p=>CheckRuntime(p,false));
 }
 static void ExtractRuntime(string archive,string tree){
  string tar=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"tar.exe");if(!File.Exists(tar))throw new IOException("Windows tar.exe missing");
  if(Run(tar,tree,120000,"-xf",archive,"-C",tree)!=0)throw new IOException("Python archive extraction failed");
  Plain(Python(tree));if(!File.Exists(Python(tree)))throw new IOException("Python not found in verified archive");
 }
 static void InstallDeps(string tree){
  if(Run(Python(tree),Source,900000,"-I","-B","-m","pip","--isolated","--disable-pip-version-check","--no-cache-dir","install","--no-user","--ignore-installed","--no-compile","--require-hashes","--only-binary",":all:","--index-url","https://pypi.org/simple","-r",Path.Combine(Source,"requirements-windows-py312.lock.txt"))!=0)throw new IOException("Pinned dependency installation failed");
  if(Run(Python(tree),Source,30000,"-I","-B",Path.Combine(Source,"portable_runtime_finalize.py"),tree)!=0)throw new IOException("Portable runtime finalization failed");
 }
 internal static void PrepareCore(BackgroundWorker w,Action<string,BackgroundWorker> download,Action<string,string> extract,Action<string> install,Func<string,bool> probe) {
  if(Directory.Exists(Runtime)||File.Exists(Runtime))throw new IOException("Existing runtime preserved");
  if(new DriveInfo(Path.GetPathRoot(Root)).AvailableFreeSpace<1536L*1024*1024)throw new IOException("At least 1.5 GiB free required");
  string stage=Path.Combine(Work,"prepare-"+Guid.NewGuid().ToString("N"));Plain(stage);Directory.CreateDirectory(stage);
  string archive=Path.Combine(stage,"python.tar.gz"),tree=Path.Combine(stage,"runtime");Directory.CreateDirectory(tree);
  try{
   Report(w,"Python \ub2e4\uc6b4\ub85c\ub4dc \ubc0f \ud574\uc2dc \ud655\uc778 \uc911...");download(archive,w);
   Report(w,"\ud3ec\ud130\ube14 Python \uc555\ucd95 \ud574\uc81c \uc911...");
   extract(archive,tree);
   Report(w,"\uc9c0\uc815 \uc758\uc874\uc131 \uc124\uce58 \uc911...");
   install(tree);
   Report(w,"\uc2e4\ud589 \ud658\uacbd \ud655\uc778 \uc911...");
   if(!probe(tree))throw new IOException("Runtime diagnostic failed");
   File.WriteAllText(Path.Combine(tree,"ready.txt"),ReadyText,new UTF8Encoding(false));
   if(w.CancellationPending)throw new OperationCanceledException();
   if(Directory.Exists(Runtime)||File.Exists(Runtime))throw new IOException("Runtime already exists");
   Directory.Move(tree,Runtime);
  }finally{
   // Only our own uniquely created staging directory. Reject reparse points
   // and retain it on any cleanup doubt. Never remove installed data.
   try{DeleteOwnedStage(stage);}catch{}
  }
 }
 static void DeleteOwnedStage(string stage){
  if(Path.GetDirectoryName(stage)!=Work||!Path.GetFileName(stage).StartsWith("prepare-",StringComparison.Ordinal)||!Directory.Exists(stage))return;
  Plain(stage);var pending=new Stack<string>();pending.Push(stage);
  while(pending.Count>0){string d=pending.Pop();foreach(string f in Directory.GetFileSystemEntries(d)){var a=File.GetAttributes(f);if((a&FileAttributes.ReparsePoint)!=0)throw new IOException("Linked stage");if((a&FileAttributes.Directory)!=0)pending.Push(f);}}
  Directory.Delete(stage,true);
 }
 static bool PrepareGui(){
  Exception failure=null;bool cancelled=false;
  using(var form=new Form())using(var worker=new BackgroundWorker()){
   form.Text=Title;form.StartPosition=FormStartPosition.CenterScreen;form.Size=new Size(540,180);form.FormBorderStyle=FormBorderStyle.FixedDialog;form.MaximizeBox=false;form.MinimizeBox=false;
   var label=new Label(){Text="\uc2e4\ud589 \ud658\uacbd\uc744 \uc900\ube44\ud558\ub294 \uc911\uc785\ub2c8\ub2e4. \ud604\uc7ac \uc791\uc5c5\uc774 \ub05d\ub098\uba74 \ucde8\uc18c\ud560 \uc218 \uc788\uc2b5\ub2c8\ub2e4.",Left=15,Top=16,Width=495,Height=44};var bar=new ProgressBar(){Left=15,Top=65,Width=495,Style=ProgressBarStyle.Marquee};
   var cancel=new Button(){Text="\ucde8\uc18c",Left=420,Top=100,Width=90};form.Controls.Add(label);form.Controls.Add(bar);form.Controls.Add(cancel);
   worker.WorkerReportsProgress=true;worker.WorkerSupportsCancellation=true;
   cancel.Click+=(a,b)=>{worker.CancelAsync();cancel.Enabled=false;};form.FormClosing+=(a,b)=>{if(worker.IsBusy){b.Cancel=true;worker.CancelAsync();cancel.Enabled=false;}};
   worker.DoWork+=(a,b)=>{try{Prepare(worker);}catch(OperationCanceledException){b.Cancel=true;}};
   worker.ProgressChanged+=(a,b)=>{label.Text=(string)b.UserState;};
   worker.RunWorkerCompleted+=(a,b)=>{failure=b.Error;cancelled=b.Cancelled;form.Close();};
   form.Shown+=(a,b)=>worker.RunWorkerAsync();Application.Run(form);
  }
  if(failure!=null)throw failure;
  if(cancelled){MessageBox.Show("\uc900\ube44\ub97c \ucde8\uc18c\ud588\uc2b5\ub2c8\ub2e4. \ub2e4\uc2dc \uc2e4\ud589\ud558\uba74 \uc900\ube44\ub97c \uc7ac\uc2dc\ub3c4\ud569\ub2c8\ub2e4.",Title);return false;}return true;
 }
 [STAThread] static int Main(string[] args) {
  bool check=args.Length==1&&args[0]=="--validate-only";
  bool offline=args.Length==1&&args[0]=="--offline-map";
  if(args.Length>0&&!check&&!offline)return 2;
  try{
   if(Elevated()){if(!check)MessageBox.Show("\uc77c\ubc18 \uad8c\ud55c\uc73c\ub85c \uc2e4\ud589\ud574 \uc8fc\uc138\uc694. \uad00\ub9ac\uc790 \uad8c\ud55c \uc2e4\ud589\uc740 \uc9c0\uc6d0\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4.",Title);return 30;}
   if(!Environment.Is64BitOperatingSystem)return 31;
   Root=Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory).TrimEnd('\\');App=Path.Combine(Root,"_app");Source=Path.Combine(App,"source");Runtime=Path.Combine(Root,"_runtime");Work=Path.Combine(Root,"_work");
   Plain(Root);Plain(App);Plain(Runtime);Plain(Work);
   using(var mutex=new Mutex(false,"Local\\StarAtlasSourcePortable-"+HashText(Root.ToUpperInvariant()))) {
    bool owned=false;try{try{owned=mutex.WaitOne(0);}catch(AbandonedMutexException){owned=true;}if(!owned){if(!check)MessageBox.Show("\uc774\ubbf8 \uc774 \ud3f4\ub354\uc758 StarAtlas\uac00 \uc2e4\ud589 \uc911\uc785\ub2c8\ub2e4.",Title);return 32;}
     // Recheck under the same mutex used by the external coordinator.
     // Any pending recovery entry, including a malformed entry, blocks launch.
     string pending=Path.Combine(Root,".staratlas-update-pending");
     bool recoveryPending=true;
     try{File.GetAttributes(pending);}
     catch(FileNotFoundException){recoveryPending=false;}
     catch(DirectoryNotFoundException){recoveryPending=false;}
     if(recoveryPending){if(!check)MessageBox.Show("\ubcf5\uad6c \ub300\uae30 \uc911\uc785\ub2c8\ub2e4. \uac80\uc99d\ub41c \ubcf5\uad6c \ub3c4\uad6c\ub85c \uc0c1\ud0dc\ub97c \ud655\uc778\ud558\uc138\uc694. \uae30\ub85d\uacfc \ubcf5\uad6c \ud3f4\ub354\ub97c \uc0ad\uc81c\ud558\uc9c0 \ub9c8\uc138\uc694.",Title);return 33;}
     // An admitted direct child retains the writer object after the
     // independent helper releases its native parent mutex.
     Mutex activeWriter;
     if(Mutex.TryOpenExisting("Local\\StarAtlasManualWriter-v1-"+HashText(Root.ToUpperInvariant()),out activeWriter)){
      activeWriter.Dispose();if(!check)MessageBox.Show("StarAtlas\uac00 \uc774\ubbf8 \uc2e4\ud589 \uc911\uc785\ub2c8\ub2e4.",Title);return 32;
     }
     VerifySourceAt(Source,Manifest);
     if(check&&!Directory.Exists(Runtime))return 20;
     Directory.CreateDirectory(Work);
     if(!Directory.Exists(Runtime)){
      if(check)return 20;
      Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
      if(MessageBox.Show("\ucc98\uc74c \ud55c \ubc88 \uc2e4\ud589 \ud658\uacbd\uc744 \uc900\ube44\ud569\ub2c8\ub2e4.\n\n\uacf5\uc2dd Astral Python 3.12.16 \ube4c\ub4dc\uc640 PyPI\uc758 \uc9c0\uc815 \ud328\ud0a4\uc9c0\ub97c \uc778\ud130\ub137\uc5d0\uc11c \ubc1b\uc544 \uc774 \ud3f4\ub354 \uc548\uc5d0\ub9cc \uc124\uce58\ud569\ub2c8\ub2e4. \ub2e4\uc6b4\ub85c\ub4dc \ud30c\uc77c\uacfc \ud328\ud0a4\uc9c0 \ud574\uc2dc\ub97c \uac80\uc99d\ud569\ub2c8\ub2e4. \uc2dc\uc2a4\ud15c \uc124\uce58, \uad00\ub9ac\uc790 \uad8c\ud55c, PATH \ubcc0\uacbd \ubc0f \uac8c\uc784 \uc790\ub8cc \ub2e4\uc6b4\ub85c\ub4dc\ub294 \ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4.\n\n\uc900\ube44\ud558\uc2dc\uaca0\uc5b4\uc694?",Title,MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)return 0;
      if(!PrepareGui())return 0;
     }
     if(!CheckRuntime(Runtime,true)){if(!check)MessageBox.Show("\uc774\ubbf8 \uc900\ube44\ub41c \uc2e4\ud589 \ud658\uacbd\uc774 \uc190\uc0c1\ub418\uc5c8\uac70\ub098 \ud638\ud658\ub418\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4. \uae30\uc874 \uc790\ub8cc\uc640 \uae30\ub85d\uc740 \ub36e\uc5b4\uc4f0\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4. \uc774 \ud3f4\ub354\uc758 _runtime \uc774\ub984\uc744 \ubcc0\uacbd\ud55c \ud6c4 \ub2e4\uc2dc \uc2dc\uc791\ud558\uba74 \uc0c8 \uc2e4\ud589 \ud658\uacbd\uc744 \uc900\ube44\ud560 \uc218 \uc788\uc2b5\ub2c8\ub2e4.",Title);return 21;}
     if(check)return 0;
     Plain(Installed);
     if(!Directory.Exists(Installed)){
      int setup=Run(Python(Runtime),Source,0,"-I","-B",Path.Combine(Source,"manual_runtime.py"),"setup");
      if(setup!=0)return setup;
      if(!Directory.Exists(Installed))return 0;
     }
     VerifySourceAt(Installed,Path.Combine(Installed,"clean-source-manifest.json"));
     int rc=Run(Python(Runtime),Installed,0,"-I","-B",Path.Combine(Installed,"manual_runtime.py"),offline?"run-offline":"run");
     if(rc!=0)MessageBox.Show("\uc790\ub8cc \ud655\uc778 \ub610\ub294 \uc2e4\ud589\uc774 \uc911\ub2e8\ub418\uc5c8\uc2b5\ub2c8\ub2e4. \uae30\uc874 \uc6d0\ubcf8\uacfc \uc218\uc9d1 \uae30\ub85d\uc740 \uadf8\ub300\ub85c \uc720\uc9c0\ub429\ub2c8\ub2e4."+"\n"+Path.Combine(Work,"last-step.log"),Title);
     return rc;
    }finally{if(owned)mutex.ReleaseMutex();}
   }
  }catch(Exception e){if(!check)MessageBox.Show("\uc2e4\ud589 \ud658\uacbd \uc900\ube44\uc5d0 \uc2e4\ud328\ud588\uc2b5\ub2c8\ub2e4. \uae30\uc874 \uc9c0\ub3c4 \uc790\ub8cc\uc640 \uae30\ub85d\uc740 \ubcc0\uacbd\ud558\uc9c0 \uc54a\uc558\uc2b5\ub2c8\ub2e4. \uc778\ud130\ub137 \uc5f0\uacb0 \ubc0f \uc800\uc7a5 \uacf5\uac04\uc744 \ud655\uc778\ud558\uace0 \ub2e4\uc2dc \uc2e4\ud589\ud558\uc138\uc694."+"\n"+e.Message,Title,MessageBoxButtons.OK,MessageBoxIcon.Warning);return 1;}
 }
}

