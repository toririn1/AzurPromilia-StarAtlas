# 포터블 업데이트와 릴리스 절차

## 사용자 안내
- 전체 압축을 풀고 루트 `StarAtlas.exe`를 실행합니다. 작은 실행기가 현재 설치된 버전의 `StarAtlas.exe`를 열며 CMD나 PowerShell 설정 변경이 필요하지 않습니다.
- 기존 완료 기록, 현재 경로, 설정은 루트 `state/`에 보존됩니다. 프로그램 버전은 `staratlas-versions/` 아래에 별도로 저장합니다.
- 처음 실행한 업데이트 지원판은 이 저장소의 공개 릴리스 확인을 켭니다. 기존 사용자의 설정은 유지하며 언제든 끌 수 있습니다. 공개 승인된 새 버전이 없으면 설치하지 않습니다.
- 새 버전이 있으면 화면의 “업데이트·재시작”을 누릅니다. 다운로드, 무결성 검증, 준비 후 기존 앱의 정상 종료를 요청합니다. 종료가 취소되면 기존 앱을 유지합니다. 새 버전이 시작 중 종료되면 이전 버전 버튼 상태로 되돌리도록 설계했습니다. 시작 확인이 늦어지는 경우 실행 중인 프로세스를 강제 종료하지 않습니다.

## 개발자 검증 / 배포 전
- `scripts/build_release.py --check --release-tag v1.2.0-beta.2`는 소스·리소스만 확인합니다. 실제 로컬 EXE를 빌드하려면 `scripts/build_release.py --release-tag v1.2.0-beta.2`를 실행합니다. `--trim-unused-video`는 제품 코드와 PE 가져오기 목록에서 동영상 백엔드 미사용을 확인한 경우에만 선택할 수 있습니다.
- `scripts/prepare_update_ready_package.py --root <새 폴더> --zip <새 ZIP> --tag v1.2.0-beta.2`는 검증된 로컬 EXE의 빈 공통 상태 폴더와 시작 실행기를 만듭니다. Windows .NET Framework 컴파일러가 필요합니다. 사용자 진행 기록이나 로그를 포함하지 않습니다.
- 릴리스 채널은 `toririn1/AzurPromilia-StarAtlas`의 공개 GitHub Releases에 한정됩니다. 베타 태그는 `vX.Y.Z-beta.N`, 안정판은 `vX.Y.Z` 형식입니다. 릴리스에는 `StarAtlas-update.json`과 `StarAtlas-vX.Y.Z-beta.N-update.zip`이 있어야 합니다. ZIP은 버전 폴더 안의 파일(StarAtlas.exe, _internal, BUILD_PROVENANCE.json 등)만 담고 상태/로그/실행기를 담지 않습니다.
- 업데이트 설명 JSON 스키마 `staratlas-update-v1`: `tag`, `archive_name`, `archive_size`, `archive_sha256`, `exe_sha256`, `source_commit`, `notes_ko`(간결한 한국어 문자열 배열 1~6개)를 반드시 기록합니다. GitHub 릴리스 자산의 자체 SHA-256과 이 설명이 일치해야 설치됩니다. 패키지의 실제 파일 전체 해시와 소스 커밋도 검증합니다.
- 현재 빌드 도구는 `public_distribution_approved=false` 상태입니다. 권리 검토 이전에는 이 값을 바꾸거나 공개 업데이트 ZIP을 올리지 않습니다. [에셋 출처](../ASSET_ATTRIBUTIONS.md), [제3자 권리](../THIRD_PARTY_NOTICES.md)를 확인하세요. 현재 로컬 빌드와 합성 테스트는 공개 배포 승인, 실제 게임/성능/다운로드 검증을 대신하지 않습니다.