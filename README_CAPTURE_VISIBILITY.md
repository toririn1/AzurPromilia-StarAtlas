# 게임 연결과 방송·원격 화면 표시 / Capture visibility

제어판 **연결·문제 해결 → 게임 연결**에서 두 가지를 따로 선택합니다.

| 사용 상황 | 대상 게임 창 | 화면 공유 방식 (이 PC) |
|---|---|---|
| 이 PC에서 직접 게임 | 로컬 자동 인식 | 일반 사용 · 공유 화면에는 숨김 |
| 이 PC에서 게임하며 OBS 방송 또는 Moonlight 원격 화면에도 오버레이 표시 | 로컬 자동 인식 | 방송·원격 화면에 오버레이 표시 |
| 클라우드 게임 또는 원격 데스크톱 창 자체를 인식 대상으로 사용 | 게임 창 직접 선택 | 원하는 방송·원격 화면 표시 여부에 따라 선택 |

게임 창 직접 선택에서 창 목록이 비어 있으면 먼저 대상 창을 열고 **창 목록 새로 고침**을 누릅니다. 전체 화면 전환 때문에 창 선택이 어려우면 **3초 뒤 현재 활성 창 지정**을 누르고 원하는 화면으로 직접 돌아갑니다. 직접 선택 모드에서는 간편 화면에서도 이 버튼이 표시됩니다. 화면 공유 방식만 변경하려는 경우에는 대상 게임 창 설정을 바꾸지 않습니다.

화면 공유 방식은 PC별 설정입니다. 선택 후 저장되지만 현재 실행의 표시 정책이나 캡처 방식은 즉시 바뀌지 않습니다. **변경 후 재시작 필요** 안내가 보이면 앱을 완전히 종료한 뒤 일반 실행 방법으로 다시 시작하세요. 선택과 현재 적용 중인 설정을 구분해서 표시합니다. 게임이나 방송 프로그램을 자동 종료하지 않습니다.

- 일반 사용: 원본 OS별 캡처 정책(Win10 DXGI, Win11 기존 WGC), 공유 화면에서는 오버레이를 제외하는 기존 정책.
- 방송·원격 화면에 표시: 대상 창 WGC 또는 창 전용 PrintWindow 대체 방식. Win10 WGC 노란 테두리는 정상일 수 있습니다. 실제 OBS 캡처 종류 및 원격 환경에 따라 표시 여부가 달라질 수 있으며, 현재 테스트에서 모든 방송/원격 환경을 검증한 것은 아닙니다.
- Start-Korean-Moonlight.cmd는 기존 --record-demo 옵션을 이번 실행에만 적용하며 저장된 설정을 덮어쓰지 않습니다. CLI --capture-visibility pc 또는 moonlight도 실행 옵션이며 --record-demo가 우선합니다.
- 설정 저장 경로는 앱 자신의 state/capture_visibility.json입니다. 다른 사람의 설정을 복사할 필요가 없으며, 게임 계정의 연결·경로·진행 기록과 별개입니다.

## 연결 상태에서 다음 행동

게임 창 대기/위치 미확인/추정 위치/지역 불일치/오버레이 오류에 따라 상단 바로가기가 게임 연결, 인식 점검, 경로 보기 또는 문제 진단으로 바뀝니다. 바로가기는 해당 페이지를 열 뿐 게임 창을 강제로 복원하거나 캡처를 재시작하지 않습니다. 연결이 안 되어도 웹 지도와 경로 미리보기는 사용할 수 있습니다. 자세한 문제는 제어판의 문제 진단에서 로컬 로그로 확인하세요.

No new capture backend, no new capture request, no live WDA changes, no OS border suppression, no automatic game actions. The original --record-demo uses target-window WGC or window-only PrintWindow fallback, not desktop duplication with recorder feedback. The local source launcher does not auto-elevate. A standalone binary's real privileged game/hotkey compatibility still requires verification.
