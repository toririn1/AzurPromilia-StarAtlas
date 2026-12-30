
using System;
using System.IO;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class StarAtlasOverwriteLauncher {
    const string RepairHash = "C156D2A69F1FDCE5423D1C155BDEDA53A68E10DE025604AD5C2D725154CC1397";
    const string LauncherHash = "AFC08E6609B17B5B8C08544BD0CF599C668D266A4AB7B864224C50F36AE2BC79";
    static void Verify(string path,string sha) {
        if(!File.Exists(path) || (File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0) throw new IOException("실행 파일을 찾을 수 없습니다.");
        using(var f=File.OpenRead(path)) using(var h=SHA256.Create())
            if(!String.Equals(BitConverter.ToString(h.ComputeHash(f)).Replace("-",""),sha,StringComparison.OrdinalIgnoreCase))
                throw new IOException("실행 파일 확인에 실패했습니다.");
    }
    static bool Ready(string tag) {
        var m=Regex.Match(tag,@"^v(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?$");
        if(!m.Success) throw new IOException("설치 판본을 확인할 수 없습니다.");
        var v=new Version(Int32.Parse(m.Groups[1].Value),Int32.Parse(m.Groups[2].Value),Int32.Parse(m.Groups[3].Value));
        int cmp=v.CompareTo(new Version(1,2,0));
        return cmp>0 || (cmp==0 && (!m.Groups[4].Success || Int32.Parse(m.Groups[4].Value)>=5));
    }
    [STAThread] static int Main(string[] args) {
        try {
            string root=Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory).TrimEnd(Path.DirectorySeparatorChar);
            var marker=Path.Combine(root,".staratlas-portable.json");
            var pointer=Path.Combine(root,"active-version.json");
            if(!File.Exists(marker)||!File.Exists(pointer)||!Directory.Exists(Path.Combine(root,"state"))||!Directory.Exists(Path.Combine(root,"staratlas-versions")))
                throw new IOException("기존 StarAtlas 폴더에 압축을 풀어 주세요.");
            if(new FileInfo(pointer).Length>4096)throw new IOException("설치 정보를 확인할 수 없습니다.");
            var info=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(pointer));
            if((string)info["schema"]!="staratlas-active-v1")throw new IOException("설치 정보를 확인할 수 없습니다.");
            bool ready=Ready((string)info["current"]);
            string launcher=Path.Combine(root,"StarAtlas-Launcher.exe");
            string repair=Path.Combine(root,"StarAtlas-Repair.exe");
            Verify(launcher,LauncherHash);
            if(!ready)Verify(repair,RepairHash);
            if(args.Length==1&&args[0]=="--validate-only")return 0;
            var start=new ProcessStartInfo(ready?launcher:repair);
            start.WorkingDirectory=root;start.UseShellExecute=true;
            if(!ready)start.Arguments="--auto-root \""+root+"\"";
            Process.Start(start).Dispose();
            return 0;
        } catch(Exception e) {
            if(args.Length==1&&args[0]=="--validate-only")return 1;
            MessageBox.Show(e.Message+"\n기존 기록은 변경되지 않았습니다.","StarAtlas",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 1;
        }
    }
}
