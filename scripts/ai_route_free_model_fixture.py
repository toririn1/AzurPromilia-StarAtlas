"""Generate/validate a fictional free-model prompt; no account data or network."""
import argparse
from pathlib import Path
from types import SimpleNamespace
from ap_map_overlay.ai_route_prompt import make_prompt,preview_response

TASK="가상의 8개 지점 모두 한 번씩 방문하고, 지점 사이 직선거리 합계를 줄이는 동선을 제안해 주세요. A001에서 시작하세요."
REGION=100000
POINTS=[("가상 키보 A",0,0),("가상 키보 B",10,1),("가상 키보 C",18,2),("가상 키보 D",20,15),
        ("가상 키보 E",13,18),("가상 키보 F",2,17),("가상 키보 G",1,8),("가상 키보 H",9,9)]

def fixtures():
    return [SimpleNamespace(id=f"synthetic-{i:03d}",name=n,name_ko=n,category="kibo",area_id=REGION,
            world_x=x,world_z=z,native_px=100+x*5,native_py=100+z*5,species=())
            for i,(n,x,z) in enumerate(POINTS,1)]
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reply",type=Path,help="Manually saved free-model reply text")
    args=parser.parse_args()
    points=fixtures();prompt,ctx=make_prompt(points,REGION,TASK)
    if not args.reply:
        print(prompt);return
    with args.reply.open("rb") as f:raw=f.read(65537)
    if len(raw)>65536:raise ValueError("Reply too large")
    area=SimpleNamespace(area_id=REGION,boundary_z7=[(0,0),(8192,0),(8192,8192),(0,8192)])
    r=preview_response(raw.decode("utf-8-sig"),pois=points,region=REGION,expected_context=ctx,
         poi_by_id={p.id:p for p in points},area=area,in_bounds=lambda a,x,y:0<x<8192 and 0<y<8192,
         title="Synthetic free-model fixture",task=TASK)
    print(f"PASS {len(r['ids'])} points, {r['strokes']} stroke, straight-line distance {r['distance']:.2f}")
    print("Start alias A001 requested:",r["ids"][0]=="synthetic-001")
if __name__=="__main__":main()
