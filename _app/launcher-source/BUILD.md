# Portable launcher build

The included StarAtlas.exe is compiled from PortableLauncher.cs with launcher.manifest
(asInvoker). The embedded build script below normalizes the PE timestamp and module
identifier for reproducible builds. On Windows x64, with Python 3.12 and the
.NET Framework 4.x x64 C# compiler available, run from this directory:

    python -c "import pathlib,sys; t=pathlib.Path('BUILD.md').read_text(encoding='utf8'); f=chr(96)*3; sys.argv=['build',sys.argv[1]]; exec(compile(t.split(f+'python'+chr(10),1)[1].split(chr(10)+f,1)[0],'BUILD.md','exec'))" <new-output-directory>\StarAtlas.exe

The output must not exist. Place the result beside _app in the portable root.
The launcher embeds the SHA256 of _app/clean-source-manifest.json. If changing
the application, regenerate the source inventory and update ManifestSha in
PortableLauncher.cs before building. The source manifest lists every application
source file with its size and SHA256. Do not include runtime or user data in a
source release. First-run installation and dependency details are documented in
../source/PUBLIC-SETUP-KO.md and ../source/SOURCE-PROFILE-NOTICE.md.

```python
from pathlib import Path
import argparse, hashlib, os, struct, subprocess, tempfile

def build(output):
    here = Path.cwd()
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    def run(*args):
        return subprocess.check_output([str(x) for x in args], stderr=subprocess.STDOUT)
    with tempfile.TemporaryDirectory(dir=output.parent) as td:
        td = Path(td)
        helper = td / "mvid.exe"
        (td / "Mvid.cs").write_text('using System;\nusing System.Reflection;\nclass Mvid { static void Main(string[] a) { Console.WriteLine(BitConverter.ToString(Assembly.ReflectionOnlyLoadFrom(a[0]).ManifestModule.ModuleVersionId.ToByteArray()).Replace("-", "")); } }\n', encoding="utf8")
        run(csc, "/nologo", "/target:exe", f"/out:{helper}", td / "Mvid.cs")
        exe = td / "StarAtlas.exe"
        run(csc, "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
            "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
            "/reference:System.Web.Extensions.dll", f"/win32manifest:{here / 'launcher.manifest'}",
            f"/out:{exe}", here / "PortableLauncher.cs")
        b = bytearray(exe.read_bytes())
        pe = struct.unpack_from("<I", b, 0x3c)[0]
        if b[pe:pe+4] != b"PE\0\0":
            raise ValueError("Invalid PE")
        mvid = bytes.fromhex(run(helper, exe).decode().strip())
        if len(mvid) != 16 or b.count(mvid) != 1:
            raise ValueError("Unexpected module identifier")
        pos = b.index(mvid)
        b[pe+8:pe+12] = bytes(4)
        b[pos:pos+16] = bytes(16)
        ident = bytearray(hashlib.sha256(b).digest()[:16])
        ident[6] = (ident[6] & 15) | 0x50
        ident[8] = (ident[8] & 63) | 0x80
        b[pos:pos+16] = ident
        with output.open("xb") as f:
            f.write(b)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output")
    build(p.parse_args().output)
```
