"""One-time GUI bridge for the previous Korean portable updater.
Subsequent updates use the app's own update button. No game input or state edits.
"""
import os,sys,threading,queue
from pathlib import Path
from ap_map_overlay import portable_activation as activation,portable_delta as delta
from ap_map_overlay import portable_update_controller as controller,release_channel as channel
from scripts.bootstrap_code_delta import closed_app_guard


def upgrade(root,progress=lambda n,total:None):
    root=delta._chain(Path(root))
    updated=False
    with closed_app_guard():
        # A legacy client may need several authenticated deltas. Never launch
        # an intermediate version; leave progress and the previous pointer intact.
        for _ in range(20):
            old=activation.read_pointer(root)
            release=channel.check_release(old.current.tag)
            if release is None:return updated
            if release.format!="delta":raise ValueError("code-only release required")
            pending=controller.prepare_update(release,root=root,progress=progress)
            ok=activation.activate_after_clean_exit(root,expected_current=old.current,target=pending.target,clean_exit=True,
                 verify_stage=lambda path,v:bool(delta.verify_target(path,release)),launch=lambda path:None)
            if not ok:raise ValueError("activation failed")
            updated=True
        raise ValueError("too many intermediate updates")


def main():
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    win=tk.Tk();win.title("StarAtlas 1.20k 업데이트");win.geometry("460x230");win.resizable(False,False)
    title=ttk.Label(win,text="기존 시험판 업데이트",font=("맑은 고딕",17,"bold"));title.pack(pady=(16,7))
    ttk.Label(win,text="먼저 StarAtlas를 종료한 뒤 설치 폴더를 선택하세요.\n지도와 진행 기록은 그대로 유지됩니다.",justify="center").pack()
    status=tk.StringVar(value="설치 폴더 선택");ttk.Label(win,textvariable=status).pack(pady=(14,3));bar=ttk.Progressbar(win,length=390,mode="determinate");bar.pack()
    messages=queue.Queue();selected=[None];running=[False]
    auto_root=None
    if len(sys.argv)==3 and sys.argv[1]=="--auto-root":
        auto_root=Path(sys.argv[2])
    def finish():
        if selected[0] is not None:
            exe=selected[0]/("StarAtlas-Launcher.exe" if auto_root is not None else "StarAtlas.exe")
            os.startfile(str(exe));win.destroy()
    def worker(path):
        try:
            result=upgrade(path,lambda n,total:messages.put(("progress",n,total)));messages.put(("success",result))
        except delta.RecoveryRequired:messages.put(("error","설치 파일이 현재 업데이트와 맞지 않습니다. 기존 기록은 그대로입니다."))
        except delta.u.UpdateError as exc:
            messages.put(("error","다운로드 폴더가 연결 폴더인 경우 StarAtlas 전체 폴더를 다른 일반 폴더에 옮긴 후 다시 선택하세요." if "linked or nonregular" in str(exc) else "설치 경로를 확인해 주세요. 기존 기록은 그대로입니다."))
        except Exception:messages.put(("error","업데이트를 완료하지 못했습니다. StarAtlas가 종료되었고 올바른 설치 폴더인지 확인해 주세요. 기존 기록은 그대로입니다."))
    def choose():
        folder=filedialog.askdirectory(title="기존 StarAtlas 설치 폴더 선택")
        if not folder:return
        selected[0]=Path(folder);running[0]=True;button.config(state="disabled");status.set("업데이트 확인 중…")
        threading.Thread(target=worker,args=(selected[0],),daemon=True).start()
    def poll():
        try:
            while True:
                msg=messages.get_nowait()
                if msg[0]=="progress":bar["value"]=100*msg[1]/max(1,msg[2]);status.set(f"받는 중 {int(bar['value'])}%")
                elif msg[0]=="success":
                    running[0]=False;bar["value"]=100;status.set("업데이트 완료" if msg[1] else "최신 버전입니다");button.config(text="StarAtlas 실행",command=finish,state="normal")
                    if auto_root is not None:win.after(250,finish)
                else:running[0]=False;status.set(msg[1]);button.config(state="normal");messagebox.showwarning("StarAtlas",msg[1])
        except queue.Empty:pass
        win.after(100,poll)
    def close():
        if not running[0]:win.destroy()
    button=ttk.Button(win,text="설치 폴더 선택",command=choose);button.pack(pady=10)
    if auto_root is not None:
        selected[0]=auto_root;running[0]=True;button.config(state="disabled");status.set("업데이트 확인 중…")
        threading.Thread(target=worker,args=(auto_root,),daemon=True).start()
    win.protocol("WM_DELETE_WINDOW",close);poll();win.mainloop()
if __name__=="__main__":main()
