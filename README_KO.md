# StarAtlas 한국어판 — 공개 배포 검토 후보
이 문서는 원본 v1.2.0 출시 안내가 아닌 한국어판 현재 소스를 설명합니다. 아직 공개 배포 권리 검토를 완료하지 않았습니다. 원작자 MIT 소스 고지는 [LICENSE](LICENSE)에 보존합니다. 지도·아이콘·이미지·외부 경로 및 바이너리 의존성 권리 검토는 별도입니다.

- 원작: [hikari1995/AzurPromilia-StarAtlas 고정 커밋 08e5f5e](https://github.com/hikari1995/AzurPromilia-StarAtlas/tree/08e5f5e3654d64588c72a1bc51093aa15a8e8767). 원작 출처이며 한국어판 다운로드/업데이트 주소가 아닙니다.
- 한국어 UI와 로컬 경로·진행도 도구: [README_LOCAL_KO.md](README_LOCAL_KO.md).
- 창작마당 네트워크: [README_WORKSHOP_ACCESS.md](README_WORKSHOP_ACCESS.md).
- 에셋·의존성 권리: [ASSET_ATTRIBUTIONS.md](ASSET_ATTRIBUTIONS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- 로컬 바이너리 실행/백업 안내: [README_发布说明.txt](README_发布说明.txt).

## 버전과 검증
앱 내부 원본 버전은 v1.2.0입니다. 한국어판 포터블 시험 빌드는 별도의 버전 태그로 구분합니다. 공개 바이너리는 권리 검토가 완료된 후 [이 저장소의 Releases](https://github.com/toririn1/AzurPromilia-StarAtlas/releases)에서 제공할 예정입니다. 현재는 공개 승인된 다운로드가 없습니다. 검토용 빌드는 소스 커밋과 입력 해시를 포함하는 candidate_build_id로 구분합니다. scripts/build_release.py --check는 소스/리소스 계획만 확인하며, 이전 dist 폴더가 있어도 현재 후보 바이너리 검증으로 간주하지 않습니다. 실제 로컬 패키지 검증을 마친 경우에만 BUILD_PROVENANCE.json이 생성됩니다. 이 파일은 권리 승인·게임사 보증·성능 보장이 아닙니다.

소스 실행은 Windows x64, Python 3.12 x64 및 해시 고정 lockfile과 한국어판 안내를 따릅니다. 사용자 진행도, 개인 공유 경로 목록, 외부 지형/확장 가족 데이터는 기본 패키지에 포함하지 않습니다. 사용자가 직접 선택한 호환 자료만 로컬에서 검증하고 사용합니다.

업데이트 지원 포터블판을 처음 실행하면 이 저장소의 Releases를 한 번 확인합니다. 기존 사용자 설정은 덮어쓰지 않으며 업데이트 확인을 끌 수 있습니다. 소스 실행 및 이전 단일 폴더 버전과 외부 창작마당 접근은 기본 꺼짐입니다. 창작마당 공개 열람/공유는 각각 명시적 동의이며 외부 서버가 필요합니다. 이 저장소에 검증된 공개 릴리스가 없는 동안에는 다운로드나 설치가 시작되지 않습니다. 원작 제작자의 무료 공유 취지를 존중합니다. MIT 소스 허용 범위와 별개로 제3자 자료와 결합된 바이너리의 공개 배포 권리를 주장하지 않습니다.

## 포터블 시험판 사용법

압축을 폴더째 풀고 **StarAtlas.exe**를 실행하세요. 별도의 CMD 또는 Python 설치가 필요하지 않습니다. Windows 관리자 권한 요청이 나타날 수 있습니다. 게임을 자동 조작하지 않습니다.

새 버전이 있으면 화면 아래의 **업데이트·재시작** 버튼을 누르면 됩니다. 변경 내용은 옆의 내용 버튼에서 확인할 수 있습니다. 업데이트가 실패하면 기존 파일과 진행 기록을 보존하도록 설계했습니다. state 폴더를 삭제하지 마세요. 최초 로컬 시험 빌드와 실제 공개 릴리스의 업데이트 검증은 별도입니다.

개발·검증 안내: [포터블 업데이트와 릴리스 절차](docs/UPDATE_PORTABLE_KO.md).
