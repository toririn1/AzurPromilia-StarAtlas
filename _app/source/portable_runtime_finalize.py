"""Finalize only pip-generated, unused Windows entry-point wrappers in a new stage.

The pinned wheels install console wrappers with absolute staging paths. Their
contents and RECORD hashes therefore differ per installation. The application
uses Python modules directly. Remove only the enumerated, verified wrappers
before the runtime is published; retain the remaining package files and metadata.
"""
from pathlib import Path
import base64, csv, hashlib, importlib.metadata, io, os, re, stat, sys, uuid, zipfile

EXPECTED={"fastapi":{"fastapi"},"idna":{"idna"},"numpy":{"f2py","numpy-config"},
          "pyqt6":{"pylupdate6","pyuic6"},
          "pywin32":{"pywin32_postinstall","pywin32_testall"},"uvicorn":{"uvicorn"}}

def require(ok):
    if not ok:raise ValueError("Unexpected portable runtime layout")

def plain(path):
    for p in reversed((path,*path.parents)):
        s=p.lstat()
        require(not stat.S_ISLNK(s.st_mode) and not getattr(s,"st_file_attributes",0)&0x400)
    return path

def digest(data):return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
def normalize(name):return re.sub(r"[-_.]+","-",name).lower()

def plan(tree, executable):
    """Read-only validation. Return exact files to remove and RECORD replacements."""
    tree=plain(Path(tree));py=plain(tree/"python");site=plain(py/"Lib/site-packages")
    scripts=plain(py/"Scripts");exe=str(executable)
    quoted=('"'+exe+'"') if " " in exe else exe
    shebang=("#!"+quoted+"\n").encode("utf8")
    expected_names={n+".exe" for group in EXPECTED.values() for n in group}
    require({p.name for p in scripts.iterdir() if p.suffix.lower()==".exe"}==expected_names)
    seen=set();removals=[];records={}
    for dist in importlib.metadata.distributions(path=[str(site)]):
        owner=normalize(dist.metadata["Name"] or "")
        if owner not in EXPECTED:continue
        require(owner not in seen);seen.add(owner)
        require({e.name for e in dist.entry_points if e.group in ("console_scripts","gui_scripts")}==EXPECTED[owner])
        files=list(dist.files or ())
        record_entries=[f for f in files if str(f).endswith(".dist-info/RECORD")]
        require(len(record_entries)==1)
        record=plain(Path(dist.locate_file(record_entries[0])))
        require(record.parent.parent==site and record.name=="RECORD")
        names={"../../Scripts/"+n+".exe" for n in EXPECTED[owner]}
        raw=record.read_bytes();lines=raw.splitlines(keepends=True);kept=[];found=set()
        for line in lines:
            row=next(csv.reader([line.decode("utf8")],strict=True))
            if not row or row[0] not in names:
                kept.append(line);continue
            require(len(row)==3 and row[0] not in found);found.add(row[0])
            target=plain(scripts/Path(row[0]).name)
            require(target.is_file());data=target.read_bytes()
            require(row[1]=="sha256="+digest(data) and row[2]==str(len(data)))
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                require(z.namelist()==["__main__.py"] and z.testzip() is None)
                offset=z.infolist()[0].header_offset
            start=data.rfind(b"#!",0,offset)
            require(start>0 and data[start:offset]==shebang)
            removals.append(target)
        require(found==names)
        records[record]=b"".join(kept)
    require(seen==set(EXPECTED) and len(removals)==len(expected_names))
    return removals,records

def main():
    require(os.name=="nt" and len(sys.argv)==2)
    root=plain(Path(__file__).absolute().parents[2]);tree=plain(Path(sys.argv[1]).absolute())
    require(tree.name=="runtime" and re.fullmatch(r"prepare-[0-9a-f]{32}",tree.parent.name)
            and tree.parent.parent==root/"_work")
    require(plain(Path(sys.executable).absolute())==tree/"python/python.exe")
    removals,records=plan(tree,sys.executable)
    # The launcher owns this fresh staging directory. A failure blocks the
    # directory move; no installed runtime or user state is modified.
    for record,data in records.items():
        tmp=record.with_name(".finalize-"+uuid.uuid4().hex)
        with tmp.open("xb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,record)
    for p in removals:p.unlink()
    return 0

if __name__=="__main__":
    try:sys.exit(main())
    except (OSError,ValueError,KeyError,zipfile.BadZipFile):
        print("Portable runtime finalization failed; staging was not activated.",file=sys.stderr)
        sys.exit(1)
