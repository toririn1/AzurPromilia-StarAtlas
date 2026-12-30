# AI 경로 만들기 (격리된 소스 후보)

공개 경로 목록에서 **AI 경로 만들기**를 누르고 지역·분류·이름/종 검색을 선택하세요. 권장 20–80개, 최대 200개이며 후보가 너무 많으면 더 좁혀야 합니다. 자동 생략하지 않습니다. 기본값은 모든 후보를 한 번씩 방문합니다. 일부 지점만 선택하거나 독립 구간을 만들려면 프롬프트 복사 전에 명시적으로 허용하세요.

1. 이름과 요청을 입력하고 **AI용 프롬프트 복사**를 누릅니다.
2. 원하는 무료 Gemini/GPT/기타 LLM에 직접 붙여넣습니다. API 키, 유료 기능, 자동 전송, 계정 로그인 연동은 필요하지 않습니다.
3. 응답을 붙여넣고 **응답 검증 및 미리보기**를 누릅니다. 형식은 아래와 같습니다. 실제 CTX와 별칭은 매번 선택한 후보 및 요청에 맞게 생성됩니다.
```text
CTX: 0123456789abcdef
ROUTE: A001 A003 A002
```
명시적으로 구간 분리를 허용했다면 별칭 사이에 | 를 사용할 수 있습니다. 임의 좌표, 폐루프, 중복 지점, 미확인 별칭, 다른 CTX, 빈 구간, 여러 CTX/ROUTE 블록과 허용하지 않은 구간은 거부합니다. 일부 허용을 선택하지 않은 경우 모든 후보가 한 번씩 포함되어야 합니다.
4. 순서·구간 수·직선거리와 경로 미리보기를 확인한 뒤 새 로컬 경로 목록으로 저장합니다. 기존 목록과 함께 새로운 카탈로그 폴더를 만들며 기존 목록을 덮어쓰지 않습니다. 현재 안내/완료 기록은 변경되지 않습니다. 안내 시작은 기존 별도 사용자 확인 절차로 합니다.

복사 대상은 사용자가 선택한 정적 지역, 지점 별칭, 이름, 분류, 소수 1자리 월드 좌표와 사용자가 직접 입력한 요청뿐입니다. 로컬 고유 POI ID, 정밀 픽셀 좌표, 계정 ID, 현재 위치, 진행도, 기존 사용자 경로와 다른 작성자의 데이터는 복사하지 않습니다. 입력 요청에 개인정보를 넣지 마세요. 12,000자 프롬프트와 64KiB 응답 상한을 적용합니다. 짧은 16자리 CTX는 내부 전체 SHA-256 후보/요청/옵션 컨텍스트에 묶입니다.

AI 답변은 방문 순서 제안입니다. 실제 지형·장애물·이동 가능성·텔레포트·최단 경로를 보장하지 않습니다. 정확한 정적 POI 좌표는 로컬 DB에서만 검증하고, 엄격한 지도 경계 내 지점만 허용합니다. 안내용이며 완료 체크에는 연결되지 않습니다. 외부 서비스 호출, 폴링, 백그라운드 작업, 게임 입력은 없습니다.

## Lightweight reproducible tests
Run from repository root:
```text
python -B -m unittest discover -s tests -p test_ai_route_prompt.py
python -B -m scripts.ai_route_free_model_fixture
python -B -m scripts.ai_route_free_model_fixture --reply path/to/manually-saved-reply.txt
```
The free-model fixture uses eight fictional points. Geometry/order validation does not require one unique answer or certify route optimality. Actual Gemini output has not been obtained by this candidate. GUI testing is deferred while the game is active. This branch is source-only, not deployed or pushed.
