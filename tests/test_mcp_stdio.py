"""Offline MCP regression tests; synthetic provider, bounded stdio, no game/runtime."""
import io,json,os,sys,tempfile,unittest,subprocess,stat
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace as NS
from ap_map_overlay import route_catalog as rc
from ap_map_overlay.mcp_static_catalog import StaticPoint,StaticArea,in_bounds
from ap_map_overlay.mcp_tools import ToolCore,SCHEMAS
from ap_map_overlay.mcp_stdio import Protocol,serve,MAX_REQUEST
from ap_map_overlay.mcp_draft import preview_draft

def point(i,region=100000):
    return StaticPoint("synthetic-"+str(i),region,"kibo_spawn","Synthetic","Synthetic",i*3.0,i*4.0,
                       100.0+i,200.0+i,"capturable_kibo",("Sample",))
class Dummy:
    def get(self,region):
        return StaticArea(region,8192,8192,((0,0),(8192,0),(8192,8192),(0,8192))),tuple(point(i,region) for i in (1,2,3))
def request(i,method,params=None):
    r={"jsonrpc":"2.0","id":i,"method":method}
    if params is not None:r["params"]=params
    return r
def init(version):
    return request(1,"initialize",{"protocolVersion":version,"capabilities":{},"clientInfo":{"name":"synthetic","version":"1"}})
def notification():
    return {"jsonrpc":"2.0","method":"notifications/initialized"}
def wire(obj):return json.dumps(obj).encode()+b"\n"
def run(lines):
    out=io.BytesIO();serve(io.BytesIO(b"".join(lines)),out,Protocol(ToolCore(static=Dummy())))
    return [json.loads(x) for x in out.getvalue().splitlines()]
class MCPTests(unittest.TestCase):
    def setUp(self):self.core=ToolCore(static=Dummy())
    def test_legacy_lifecycle_and_text(self):
        r=run([wire(init("2024-11-05")),wire(request(2,"tools/list")),wire(notification()),
            wire(request(3,"tools/list")),wire(request(4,"tools/call",{"name":"list_regions","arguments":{}}))])
        self.assertEqual(r[0]["result"]["protocolVersion"],"2024-11-05")
        self.assertEqual(r[1]["error"]["code"],-32002)
        self.assertEqual(len(r),4)
        self.assertNotIn("annotations",r[2]["result"]["tools"][0])
        self.assertNotIn("structuredContent",r[3]["result"])
        self.assertTrue(json.loads(r[3]["result"]["content"][0]["text"])["static_only"])
    def test_new_legacy_annotations_structured(self):
        r=run([wire(init("2025-11-25")),wire(notification()),wire(request(2,"tools/list")),
               wire(request(3,"tools/call",{"name":"list_regions"}))])
        self.assertTrue(r[1]["result"]["tools"][0]["annotations"]["readOnlyHint"])
        self.assertIn("structuredContent",r[2]["result"])
    def test_modern_discovery_explicitly_unsupported(self):
        r=run([wire(request(1,"server/discover")),wire(init("2026-07-28"))])
        self.assertEqual(r[0]["error"]["code"],-32601)
        self.assertEqual(r[1]["result"]["protocolVersion"],"2025-11-25")
    def test_bad_json_size_and_recovery(self):
        r=run([b'{"method":"a","method":"b"}\n',b'{"x":NaN}\n',b'\xff\n',b'x'*(MAX_REQUEST+20)+b'\n',
               wire(request(9,"ping"))])
        self.assertEqual([x["error"]["code"] for x in r[:4]],[-32700,-32700,-32700,-32600])
        self.assertEqual(r[4]["result"],{})
    def test_unknown_tool_and_schema(self):
        for name,args in (("shell",{}),("search_points",{"region":True}),("search_points",{"region":100000,"path":"secret"}),
                          ("search_points",{"region":100000,"limit":101}),("get_route",{"key":"../state"})):
            with self.subTest(name=name),self.assertRaises(ValueError):self.core.call(name,args)
    def test_filter_paging_and_static_only(self):
        r=self.core.call("search_points",{"region":100000,"query":"sample","limit":2})
        self.assertEqual(r["total"],3);self.assertEqual(r["next_offset"],2)
        self.assertNotIn("done_map",json.dumps(r))
        self.assertEqual(set(r["items"][0]),{"id","region","category","name","x","z","native_x","native_y"})
    def test_draft_exact_repeat_no_writes(self):
        args={"region":100000,"ids":["synthetic-3","synthetic-1"],"break_before":[1],"title":"Example"}
        a=self.core.call("create_route_draft",args);b=self.core.call("create_route_draft",args)
        self.assertEqual(a,b);self.assertEqual(a["strokes"],2);self.assertEqual(a["straight_line_distance_m"],0)
        area,p=Dummy().get(100000)
        r=preview_draft(a["draft_json"],{q.id:q for q in p},{100000:area},in_bounds)
        self.assertEqual([s["points"] for s in r["route"]["strokes"]],[[[103.0,203.0]],[[101.0,201.0]]])
        self.assertTrue(all("poi_ids" not in s for s in r["route"]["strokes"]))
        changed=json.loads(a["draft_json"]);changed["ids"].reverse()
        with self.assertRaises(ValueError):preview_draft(json.dumps(changed),{q.id:q for q in p},{100000:area},in_bounds)
    def test_unknown_duplicate_cross_region_and_bad_break(self):
        for ids,breaks in ((["unknown"],[]),(["synthetic-1"]*2,[]),(["synthetic-1"],[1])):
            with self.assertRaises(ValueError):
                self.core.call("create_route_draft",{"region":100000,"ids":ids,"break_before":breaks,"title":"X"})
    def test_catalog_disabled_and_selected_no_writes(self):
        with self.assertRaises(ValueError):self.core.call("list_routes",{})
        args={"region":100000,"ids":["synthetic-1"],"title":"Example"}
        area,p=Dummy().get(100000)
        route=preview_draft(self.core.call("create_route_draft",args)["draft_json"],{q.id:q for q in p},{100000:area},in_bounds)["route"]
        idx,payloads=rc.build_index([route]);key=next(iter(payloads))
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            root=Path(td);(root/"routes").mkdir();(root/"index.json").write_bytes(rc._encode(idx))
            (root/"routes"/(key+".json")).write_bytes(payloads[key])
            before={str(f.relative_to(root)):f.read_bytes() for f in root.rglob("*") if f.is_file()}
            core=ToolCore(root/"index.json",static=Dummy())
            self.assertEqual(core.call("list_routes",{})["total"],1)
            self.assertEqual(core.call("get_route",{"key":key})["selected_poi_ids"],["synthetic-1"])
            with self.assertRaises(ValueError):core.call("get_route",{"key":"../state"})
            after={str(f.relative_to(root)):f.read_bytes() for f in root.rglob("*") if f.is_file()}
            self.assertEqual(before,after)
    def test_symlink_rejected_if_supported(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            root=Path(td);target=root/"target.json";target.write_text('{"schema":"staratlas-private-route-index-v1","entries":{}}')
            p=root/"index.json"
            try:os.symlink(target,p)
            except OSError:self.skipTest("Symlink creation unavailable")
            with self.assertRaises(ValueError):ToolCore(p,static=Dummy())
    def test_simulated_windows_reparse_rejected(self):
        from ap_map_overlay.mcp_static_catalog import safe_path
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            path=Path(td)/"index.json";path.write_text("{}")
            original=Path.lstat
            def fake(p,*args,**kwargs):
                if p==path:return NS(st_mode=stat.S_IFREG,st_file_attributes=0x400)
                return original(p,*args,**kwargs)
            with patch.object(Path,"lstat",fake),self.assertRaises(ValueError):safe_path(path)
    def test_no_runtime_modules(self):
        # A fresh pure import is required because the wider test suite imports
        # GUI and CV elsewhere. This is not an actual MCP host launch.
        code="import sys; import ap_map_overlay.mcp_stdio; assert not any(n in sys.modules for n in ('ap_map_overlay.database','cv2','numpy','PyQt6'))"
        r=subprocess.run([sys.executable,"-B","-c",code],capture_output=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr.decode("utf-8",errors="replace"))
if __name__=="__main__":unittest.main()
