"""Synthetic tests; no DB instance, game, GPU, clipboard, network or profile access."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
import tempfile
import unittest
from ap_map_overlay import route_catalog as rc
from ap_map_overlay.ai_route_prompt import make_prompt,preview_response,select_candidates,MAX_CANDIDATES
from ap_map_overlay.shared_route_snapshot import preview_changes,save_snapshot

AREA=NS(area_id=100000,boundary_z7=[(0,0),(8192,0),(8192,8192),(0,8192)])
def pt(i,x,z,nx,ny,area=100000,category="kibo",name="Synthetic"):
    return NS(id=f"private-static-id-{i}",name=name,name_ko=name,category=category,
              area_id=area,world_x=x,world_z=z,native_px=nx,native_py=ny,species=("Example",),
              done_map="NEVER_EXPORT",player_location="NEVER_EXPORT")
P=[pt(1,0,0,100.125,200.25),pt(2,3,4,102.75,201.125),pt(3,10,4,110.5,201.75)]
TASK="Visit selected points"
def response(ctx,route):return f"CTX: {ctx[:16]}\nROUTE: {route}"
def preview(perm,*,route="A001 A002 A003",text=None,subset=False,breaks=False,pois=P,mapping=None,task=TASK):
    return preview_response(text if text is not None else response(perm,route),pois=pois,region=100000,
              expected_context=perm,poi_by_id=mapping if mapping is not None else {p.id:p for p in pois},
              area=AREA,in_bounds=lambda a,x,y: 0<x<8192 and 0<y<8192,title="Synthetic route",
              task=task,allow_subset=subset,allow_breaks=breaks,now="2026-12-28T00:00:00Z")
class AITest(unittest.TestCase):
    def context(self,subset=False,breaks=False):
        return make_prompt(P,100000,TASK,allow_subset=subset,allow_breaks=breaks)[1]
    def test_prompt_compact_private_excluded(self):
        prompt,ctx=make_prompt(P,100000,TASK)
        self.assertIn("A001",prompt);self.assertIn(ctx[:16],prompt)
        self.assertNotIn("private-static-id",prompt);self.assertNotIn("NEVER_EXPORT",prompt)
        self.assertNotIn("100.125",prompt)
        self.assertEqual(ctx,make_prompt(list(reversed(P)),100000,TASK)[1])
    def test_exact_native_order_navigation_only(self):
        r=preview(self.context(),route="A003 A001 A002")
        self.assertEqual(r["route"]["strokes"][0]["points"],[[110.5,201.75],[100.125,200.25],[102.75,201.125]])
        self.assertNotIn("poi_ids",r["route"]["strokes"][0])
        self.assertEqual(r["route"]["provenance"]["selected_poi_ids"],[P[2].id,P[0].id,P[1].id])
        self.assertFalse(r["route"]["strokes"][0]["closed"])
        self.assertEqual(r["route"]["provenance"]["url"],"local://staratlas/ai-route")
        self.assertFalse(rc.validate(r["route"])["warnings"])
    def test_fenced_answer_and_surrounding_prose(self):
        ctx=self.context()
        text="Here is the proposed route:\n```text\n"+response(ctx,"A001 A002 A003")+"\n```\nDone"
        self.assertEqual(len(preview(ctx,text=text)["ids"]),3)
    def test_bad_context_and_task(self):
        ctx=self.context()
        with self.assertRaises(ValueError):preview(ctx,text=response("0"*64,"A001 A002 A003"))
        with self.assertRaises(ValueError):preview(ctx,task="Another task")
    def test_invalid_aliases_missing_repeats_coords(self):
        ctx=self.context()
        for line in ("A001 A002 A999","A001 A002 A002","A001 A002","A001 3,4 A003","A001 A002 A003 loop","A001 A002 A003 A001"):
            with self.subTest(line=line),self.assertRaises(ValueError):preview(ctx,route=line)
    def test_multiple_markers_and_wrong_line(self):
        ctx=self.context()
        for text in (response(ctx,"A001 A002 A003")+"\nROUTE: A001",
                     response(ctx,"A001 A002 A003")+"\nprose CTX: test",
                     f"CTX: {ctx[:16]}\nprose\nROUTE: A001 A002 A003"):
            with self.assertRaises(ValueError):preview(ctx,text=text)
    def test_subset_only_explicit(self):
        ctx=self.context(subset=True)
        self.assertEqual(len(preview(ctx,route="A002",subset=True)["ids"]),1)
        with self.assertRaises(ValueError):preview(ctx,route="A002")
    def test_breaks_only_explicit_and_distance(self):
        ctx=self.context(breaks=True)
        r=preview(ctx,route="A001 A002 | A003",breaks=True)
        self.assertEqual(r["strokes"],2);self.assertEqual(r["distance"],5.0)
        for line in ("| A001 A002 A003","A001 A002 || A003","A001 A002 A003 |"):
            with self.assertRaises(ValueError):preview(ctx,route=line,breaks=True)
        with self.assertRaises(ValueError):preview(self.context(),route="A001 A002 | A003")
    def test_changed_database_and_boundary(self):
        ctx=self.context();mapping={p.id:p for p in P};bad=deepcopy(P[0]);bad.native_px=200;mapping[bad.id]=bad
        with self.assertRaises(ValueError):preview(ctx,mapping=mapping)
        outside=[pt(1,0,0,0,200)]
        c=make_prompt(outside,100000,TASK)[1]
        with self.assertRaises(ValueError):preview(c,pois=outside,route="A001")
    def test_filter_and_limits(self):
        other=pt(4,10,20,200,300,area=101000)
        self.assertEqual(len(select_candidates(P+[other],100000,"kibo","example")),3)
        with self.assertRaises(ValueError):make_prompt([pt(i,0,0,100,200) for i in range(MAX_CANDIDATES+1)],100000,TASK)
        long=[pt(i,0,0,100,200,name="x"*500) for i in range(30)]
        with self.assertRaises(ValueError):make_prompt(long,100000,TASK)
        with self.assertRaises(ValueError):preview(self.context(),text="x"*65537)
    def test_local_provenance_narrow_and_snapshot(self):
        r=preview(self.context())["route"]
        bad=deepcopy(r);bad["source"]="external"
        with self.assertRaises(ValueError):rc.validate(bad)
        bad=deepcopy(r);bad["provenance"]["url"]="https://example.com"
        with self.assertRaises(ValueError):rc.validate(bad)
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            index=save_snapshot(Path(td),None,None,[r],expected=preview_changes(None,[r]))
            idx=rc.read_index(index.parent)
            loaded,_=rc.load_selected(index.parent,idx,next(iter(idx["entries"])))
            self.assertEqual(loaded,r)
if __name__=="__main__":unittest.main()
