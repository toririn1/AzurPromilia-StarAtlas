# 창작마당 / Optional external Workshop

이 서비스는 한국어판 운영자가 제공하는 서비스가 아닙니다. 이용 가능 여부와 권한은 원 서비스 정책에 따릅니다. 한국어판은 기본적으로 외부 창작마당 접근이 꺼져 있습니다.

- **꺼짐**: 외부 요청 차단. 로컬 지도와 직접 선택한 로컬 목록은 계속 사용 가능.
- **공개 열람**: 명시적으로 선택하면 공개 목록·상세 GET 요청을 보냅니다. IP, 사용자 에이전트와 입력한 검색어는 외부 서비스에 전달됩니다. 설치 ID, 인증정보, 사용자 진행도/경로 전송, 다운로드 횟수 기록 POST, 내 게시물/할당량 조회는 허용하지 않습니다.
- **공유**: 별도 경고에 동의한 경우에만 사용자가 직접 공개 게시/수정/삭제 기능을 이용할 수 있습니다. 게시/관리에는 설치 ID 및 사용자가 제공한 경로/저자 데이터가 외부 서비스에 전달될 수 있습니다. 자동 게시/업로드는 없습니다. 요청이 이미 시작된 뒤 차단으로 변경해도 해당 요청은 즉시 취소되지 않을 수 있습니다.
- 설정은 로컬 state/workshop_access.json에 보관됩니다. 차단 또는 공개 열람으로 변경하면 이후 요청 권한이 줄어듭니다. AP_DISABLE_WORKSHOP=1은 외부 창작마당 모두 차단합니다. 다른 PC 또는 다른 사용자의 state를 복사해 기존 동의를 승계하지 마세요.
- 대상 외부 서비스: https://xingtu.lucidmaple.cc (현재 코드가 허용하는 고정 origin). 서비스 운영자 승인, 한국어판 공개 배포 권리, 게임 계정 제재 방지, 지속 운영은 확인되지 않았습니다. 이 주소는 서비스 출처/개인정보 안내이며 한국어판 다운로드 주소가 아닙니다.
- 업데이트 채널과 별개입니다. 업데이트 확인 기본 꺼짐, 검증된 한국어판 배포 채널 없음.

These options are local consent controls, not a promise of third-party service access or permission to redistribute its routes. Local catalog imports are independent of this service.
