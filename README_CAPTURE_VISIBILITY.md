## Moonlight / recording mode
Start-Korean-Moonlight.cmd invokes the existing upstream --record-demo option.
It uses target-window WGC (or window-only PrintWindow fallback) and an overlay-only
transparent layer visible to recorders, never desktop duplication with feedback.
Windows 10 may show the normal WGC capture border. The regular launcher retains
the saved per-PC preference, or the original DXGI and capture-excluded behavior
if no valid preference exists. Do not run both simultaneously.

In the desktop hub, choose 프로필 및 창 → 화면 공유 방식 (이 PC):
- PC용 DXGI (default): original capture/visibility policy (Win10 DXGI, Win11 existing WGC).
- 문라이트용 WGC: window-only capture and share-visible overlay, normal Win10 yellow border.
- 변경 후 재시작 필요: changes save immediately in state/capture_visibility.json, but do
  not change the running capture session. Use the regular launcher after closing the app.
- Start-Korean-Moonlight.cmd explicitly overrides the saved setting without overwriting it.
  CLI --capture-visibility pc or moonlight optionally overrides; --record-demo takes precedence.
No new capture backend, no live WDA changes, no OS border suppression, no profile changes.
