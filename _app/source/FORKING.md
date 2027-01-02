# StarAtlas AI 활용과 직접 개조 안내 / Forking

## 사용자를 위한 안내

**AI를 사용한다는 이유로 공식 업데이트가 꺼지지 않습니다.** 질문, 사용법 상담, 정적 지도 검색, 경로 초안 작성, MCP 연결, 설정 변경은 개조판 설치와 다릅니다. 직접 코드나 실행 파일을 바꾸려는 경우에만 아래 안내를 읽고 선택하세요.

여기서 '공식판'은 StarAtlas 한국어판 프로젝트가 검증한 자체 배포판을 뜻합니다. 게임사나 원작자의 공식 제품이라는 뜻은 아닙니다.

| 하고 싶은 일 | 업데이트 방식 |
|---|---|
| 평소처럼 사용하거나 AI에게 도움 받기 | 현재 설치판의 업데이트 선택 유지 |
| 검증된 공식판에서 새 기능 먼저 사용 | 설정 → 공유·업데이트·정보 → 테스트 업데이트 받기 |
| 소스 수정·개인 기능 추가 | 별도 개발판 또는 개조판을 만들고 수동 업데이트 |

공식판의 테스트 업데이트는 기본적으로 꺼져 있습니다. 켜면 오류 가능성을 안내한 뒤 같은 설치 폴더와 진행 기록으로 더 새로운 테스트판을 받습니다. 끄더라도 이전 안정판으로 강제 하향하지 않으며 더 새로운 호환 안정판을 기다립니다. 현재 설치판과 받을 업데이트는 별도 표시됩니다. 채널 선택과 자동 확인·설치 옵션은 서로 다릅니다. 이 기능은 채널을 지원하는 검증된 공식판에서만 사용할 수 있으며, 현재 비공개 개발 빌드에는 공식 업데이트가 제공되지 않습니다.

## 개조하기 전에

**직접 수정하면 공식 자동 업데이트가 중지됩니다. 개조한 기능이 덮어써지는 것을 방지하기 위한 조치입니다.**

정확히는 이 절차로 만든 개발·개조 빌드에 공식 자동 업데이트를 적용하지 않는다는 뜻입니다. 소스를 읽거나 다른 폴더의 소스 파일을 수정했다고 해서 현재 공식 설치판의 업데이트가 꺼지지 않습니다. AI 사용 자체를 감지하거나 금지하는 장치도 아닙니다. 임의로 수정한 외부 실행 파일을 항상 자동 판별할 수 있다는 의미는 아닙니다.

1. 원본 설치판을 보존하고 별도 소스 작업 폴더와 별도 개조판 설치 폴더를 준비합니다.
2. 설치판을 정상 종료한 뒤 루트의 `state/`와 기존 버전·설치 메타데이터를 별도 백업합니다. 소스 변경사항도 별도 커밋이나 백업에 보존합니다. 실제 사용자 기록을 개발 테스트에 사용하지 않습니다.
3. AI 코딩 도구에는 [AGENTS.md](AGENTS.md)와 이 문서를 먼저 읽게 하고, 원하는 기능·변경 금지 대상·검증 범위를 명확히 전달합니다. 설치판 전환, 덮어쓰기, 배포는 별도로 승인합니다.
4. 검증된 별도 개조판을 선택하기 전까지 현재 공식판과 공식 업데이트 선택은 그대로 유지합니다. 언제든 개조하지 않는 선택을 할 수 있습니다.

## AI 개발자·포크 유지보수자 절차

- Python 3.12 x64와 `requirements-windows-py312.lock.txt`의 검증된 의존성을 사용합니다. 원본 SHA와 Git 변경을 확인하고 정확한 깨끗한 커밋에서 빌드합니다.
- 포크 고유 식별자는 자신의 `owner/project` 형식으로 계속 유지합니다. 예시 명령은 별도 소스에서만 실행하며 버전 번호는 재사용하지 않습니다.

```powershell
python -B scripts/build_release.py --check --release-tag v1.2.0-beta.1 --fork-id myname/my-staratlas
python -B scripts/build_release.py --release-tag v1.2.0-beta.1 --fork-id myname/my-staratlas
```

기본 빌드는 `dev/local/source/manual`, 포크 ID를 지정한 빌드는 `fork/<고유 project_id>/manual`입니다. `--upstream-base`에는 실제 비교한 원본 커밋 SHA를 선택적으로 기록합니다. 공식 유지보수 전용 `--official-release-commit`을 개조판에 사용하거나 공식 매니페스트·포인터를 복사하지 않습니다. 별도 포터블 루트 준비는 [업데이트 절차](docs/UPDATE_PORTABLE_KO.md)를 따릅니다(소스 저장소 기준 링크).

- 자동 업데이트 대신 원본 저장소와 내 포크의 공통 기준 SHA를 확인하고 변경을 검토합니다. `git status --short`, `git diff --stat <base-sha> <upstream-sha>`, `git diff <base-sha> <upstream-sha> -- <relevant-path>` 등으로 비교한 뒤 필요한 변경만 선택 병합하거나 재구현합니다.
- 공식 업데이트 주소는 공식판에 남겨 둡니다. 현재 개조판 자체의 자동 바이너리 업데이트 채널은 지원하지 않습니다. 포크 배포판에 공식 주소나 타 포크 패키지를 자동 대입하지 않습니다.
- 격리된 임시 상태와 합성 데이터로 변경 기능, 정확한 패키지 계보, 설정·진행도 보존, 복구를 검증합니다. 실제 게임 메모리·패킷·입력 주입, 계정·비밀정보 접근, 임의 셸 MCP나 사용자 자료 업로드는 금지합니다. 기존 자료·권리와 사용자 권한을 존중합니다.

## 복구 또는 공식판 복귀

개조판의 파일과 기록을 먼저 보존하고, 검증된 공식판을 **별도 루트**에 준비하세요. 공식 복구기를 개조판에 강제로 적용하거나 포인터·계보를 수정해 공식판으로 위장하지 않습니다. 기록 이전은 백업 후 호환성을 확인하고 사용자가 명시적으로 선택한 범위만 수행합니다. 이전 버전이 새 상태를 읽을 수 있다고 가정하지 않습니다. 실패하면 보존한 해당 버전과 호환 백업을 별도로 복구합니다. 공식 채널의 정상 업데이트 실패 복구와 개조판 수동 복구는 구별됩니다.

## 검증과 AI 연결

읽기 전용 MCP는 선택 사항입니다. [MCP 안내](README_MCP_NEXT.md)의 `get_fork_status`는 지정한 매니페스트의 선언만 읽고 실제 설치 상태를 조회하지 않습니다. `get_modding_guide`도 설치·빌드·업데이트 변경을 수행하지 않습니다. MCP를 사용하지 않아도 AI에게 질문하거나 수동으로 경로 초안을 작성할 수 있습니다.

개발 테스트는 별도 작업본, 임시 사용자 경로, offscreen Qt 및 네트워크·업데이트 비활성 조건에서 수행합니다. 기존 합성 검증에는 `test_build_lineage`, `test_preview_channel`, `test_portable_update_transaction`, `test_stable_recovery`, `test_p1j_mcp_readonly`가 있습니다. 저장소의 격리 테스트 절차를 검토한 뒤 실행하며 실제 설치판이나 게임을 테스트 대상으로 삼지 않습니다. 네이티브 실행·업데이트·권리 검증은 별도입니다. 소스 라이선스만으로 지도·이미지 등 제3자 자료의 재배포 권리가 생기지 않습니다.

## English summary

Read-only AI assistance and ordinary use do not change installed update eligibility. Official stable/preview preference is separate from a voluntary source fork. Custom builds default to dev/manual or a distinct fork/manual identity; keep separate roots and backups. No automatic fork channel, arbitrary-edit detection, or DRM. Never impersonate official provenance. Review upstream changes selectively and validate before manual installation. Native testing, asset rights and public distribution are separate gates.
