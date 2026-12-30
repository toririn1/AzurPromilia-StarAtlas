# Local portable resources / 배포 리소스 검사
- 소스 설치 및 배포는 특정 드라이브를 요구하지 않는다. 앱 옆 state/는 개인 설정과 진행도를 저장하며 배포 원본에 포함하지 않는다.
- 경로 목록은 명시적으로 저장된 목록, 개발용 환경변수, state/route_catalog/index.json, 실행 파일 또는 소스 폴더 옆 route_catalog/index.json, 내장 resource_root/route_catalog/index.json 순으로 찾는다. 유효한 index.json 및 route payload만 사용한다. 공개 권한이 검토된 카탈로그만 배포 폴더에 포함할 것. 현재 197개 개인 개발 자료는 자동 복제하거나 배포하지 않는다.
- 세 키보의 개별 이미지가 기존 manifest에서 빠져 있다. 기존 합법적/허가된 원본을 정식 manifest와 리소스 폴더에 추가하는 것이 배포용 해결책이다. 개인 사용자는 권한 있는 로컬 파일을 state/local_assets/kibo/500932.png, 500896.png, 500897.png 위치에 직접 넣을 수 있다. 파일은 정확한 ID, PNG 헤더, 크기 제한, 폴더 내부 경로를 검증한다. 어떤 이미지도 자동 다운로드/복사/재배포하지 않는다.
- 빌드 전 `python -X utf8 scripts/check_portable_assets.py` 실행. 배포 manifest와 모든 키보/채집물 이미지를 개발용 외부 경로 없이 확인한다. 누락 또는 공통 키보 대체가 있으면 종료코드 2. 개발 보고만 필요할 때 --report-only. 리소스 권리 검토, 깨끗한 Windows 머신의 오프라인 실행/실제 UI 검수는 별도다.
