"""Player-facing release identity and paths shared by the desktop and local atlas."""
from pathlib import Path
import sys
import re

APP_NAME = "蓝色星原领航台"
APP_SHORT_NAME = "星图"
APP_VERSION = "v1.2.0"
APP_KO_VERSION = "1.20k"

def release_display_version(tag: str) -> str:
    match = re.fullmatch(r"v1\.2\.0-(beta|preview)\.([0-9]+)", str(tag))
    if match:
        return f"{APP_KO_VERSION} {match.group(1)}.{match.group(2)}"
    return APP_KO_VERSION if tag == APP_VERSION else str(tag)

def build_display_version(executable: Path | None = None) -> str:
    """Display a locally bound package tag, not an update-eligibility decision."""
    if executable is None:
        return APP_KO_VERSION
    import hashlib
    import json
    path=Path(executable)
    manifest=path.parent/"BUILD_PROVENANCE.json"
    fallback=f"{APP_KO_VERSION} (빌드 확인 불가)"
    try:
        if manifest.is_symlink() or manifest.is_junction() or not manifest.is_file():
            return fallback
        with manifest.open("rb") as f:
            raw=f.read(8*1024*1024+1)
        if len(raw)>8*1024*1024:return fallback
        m=json.loads(raw)
        tag=m["release_tag"]
        if (m.get("schema")!="staratlas-release-provenance-v1"
            or m.get("stage")!="local_package_validated"
            or not all(m.get(k) is True for k in ("package_validated","source_commit_binding_verified","release_isolation_screen_passed"))
            or not isinstance(tag,str) or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-(?:beta|preview)\.[0-9]+)?",tag)
            or len(tag)>80
            or (path.parent.parent.name=="staratlas-versions" and path.parent.name!=tag)):
            return fallback
        with path.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=m.get("exe_sha256"):return fallback
        return release_display_version(tag)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
        return fallback

PORTABLE_RELEASE_TAG = "v1.2.0-beta.123"
DISPLAY_VERSION = (build_display_version(Path(sys.executable)) if getattr(sys,"frozen",False) else
    release_display_version(PORTABLE_RELEASE_TAG) if Path(__file__).parent.parent.name == "StarAtlas-Manual" else APP_KO_VERSION)
ENGINE_VERSION = "1.0-d3d11-165hz-desktop"
BUILD_TAG = "v1.2.0-pyqt6"

# Author & community metadata
AUTHOR_NAME = "天之圣杯hikari"
UPSTREAM_AUTHOR_URL = "https://space.bilibili.com/587247"
# Own fork's verified HTTPS release page: empty until owner establishes it.
RELEASE_URL = ""
HOMEPAGE_PLACEHOLDER = UPSTREAM_AUTHOR_URL
QQ_GROUP_NAME = "星图交流群"
QQ_GROUP_NUMBER = "535714492"
QQ_GROUP = f"{QQ_GROUP_NAME}（{QQ_GROUP_NUMBER}）"
ANTI_RESALE_NOTICE = "本项目自有发布渠道免费提供。原软件保留 MIT 许可；与 GPL 版 PyQt 结合的程序按 GPLv3 及各组件许可分发，可依相应许可使用、修改和再分发（包括收费）。地图、图像和第三方数据权利另行确认，请注意冒充官方发布。"

OVERLAY_TITLE = f"{APP_SHORT_NAME} v1.2 · 桌面165Hz"
DATA_SOURCE_SUMMARY = "离线数据源自开源社区共享地图数据 · 纯本地零侵入视觉识别"
DATA_SOURCE_DETAIL = (
    "内置地图与探索点位源自开源社区共享数据，涵盖新芽山谷、弗利斯城邦与夏露露村三大区域点位、"
    "首领立绘与常用扫图路线。所有地图、图标与探索进度均在本机离线保存与使用。"
)
CAPTURE_DETAIL = (
    "Windows 11 优先用 WGC 采集游戏窗口。Windows 10 前台用 DXGI 采集游戏区域，后台用 PrintWindow 读取窗口画面。"
    "图层由 D3D11 绘制，零进程注入、零内存读写。"
)


# Korean display metadata (window identity and raw API values remain unchanged).
APP_DISPLAY_NAME = "StarAtlas"
APP_SHORT_DISPLAY_NAME = "StarAtlas"
KOREAN_TRANSLATION_CREDIT = "한국어화 및 개선: HatsuneMiku"
FAN_PROJECT_NOTICE_KO = (
    "StarAtlas 한국어판은 아주르 프로밀리아의 플레이 편의를 위한 무료 비공식 팬 프로젝트이며, 게임 개발사 및 운영사와 관련이 없습니다. "
    "게임 이미지·지도·관련 자료의 권리는 각 권리자에게 있으며, 원본 프로젝트와 공유 경로의 제작자 표기를 유지합니다. "
    "권리자의 수정 또는 삭제 요청이 있을 경우 확인 후 해당 자료를 조치하겠습니다. "
    "프로그램의 정상 작동 및 게임 업데이트 이후의 호환성을 보장하지 않습니다. "
    "한국어화 및 개선: HatsuneMiku."
)
UPSTREAM_PROJECT_URL = "https://github.com/hikari1995/AzurPromilia-StarAtlas"
NEXON_GUIDE_URL = "https://member.nexon.com/policy/policywrapper.aspx?date=20240913&policytype=37"
FAN_PROJECT_REFERENCES_KO = (
    "원본 프로젝트: "+UPSTREAM_PROJECT_URL+"\n"
    "넥슨 일반 가이드 참고: "+NEXON_GUIDE_URL+"\n"
    "이 참고 링크는 자료 재배포 허가나 게임사의 승인을 의미하지 않습니다."
)
OVERLAY_DISPLAY_TITLE = f"{APP_DISPLAY_NAME} {DISPLAY_VERSION} · 데스크톱"
QQ_GROUP_DISPLAY_NAME = "StarAtlas QQ 커뮤니티"
QQ_GROUP_DISPLAY = f"{QQ_GROUP_DISPLAY_NAME} ({QQ_GROUP_NUMBER})"
ANTI_RESALE_NOTICE_KO = "프로젝트 자체 배포처는 무료입니다. 원본 MIT 고지를 유지하며 PyQt 결합 프로그램은 GPLv3 및 각 구성요소 라이선스에 따라 사용·수정·재배포할 수 있습니다. 지도·이미지·외부 데이터 권리는 별도입니다."
DATA_SOURCE_SUMMARY_KO = "오픈소스 커뮤니티의 오프라인 지도 데이터 · 순수 로컬 비침습 화면 인식"
DATA_SOURCE_DETAIL_KO = "내장 지도와 탐색 지점은 오픈소스 커뮤니티의 공유 데이터를 기반으로 합니다. 새싹 골짜기, 플리스 성방, 샤루루 마을의 지점과 보스 이미지, 자주 쓰는 탐색 경로를 포함합니다. 지도·아이콘·탐색 진행 기록은 모두 PC에 저장되며 오프라인으로 사용됩니다."
CAPTURE_DETAIL_KO = "Windows 11에서는 WGC로 게임 창을 우선 캡처합니다. Windows 10에서는 전경 게임 영역을 DXGI로, 백그라운드 창 화면을 PrintWindow로 캡처합니다. D3D11로 레이어를 렌더링하며 프로세스 주입 및 메모리 읽기·쓰기를 하지 않습니다."
def display_error_text(raw: str) -> str:
    from ap_map_overlay.ui_text_ko import error_text
    return error_text(raw)

RELEASE_NOTES: tuple[dict[str, object], ...] = (
    {
        "version": "v1.2.0",
        "date": "2026-12-16",
        "title": "路线编辑增强、扫图足迹与 PyQt6 架构升级",
        "items": (
            "七页签主控台与网页悬浮设置抽屉：桌面主控台升级为七页签清晰分区，网页星图新增侧滑悬浮设置抽屉，三端同步显示高可见度新版提醒。",
            "路线编辑与工坊管理全面增强：支持任意路线一键反向、改名与单点拖拽插删、传送断点分段合集、50m/80m/100m 探测范围调节，以及工坊作者自主更新与删除。",
            "扫图足迹、自由跟跑罗盘与静默纯净模式：大地图半透明记录本趟扫图轨迹与特殊奇波发现点；支持精准踩点/宽松过站/自由底线三种跟跑与罗盘微调；新增静默模式隐藏顶部状态提示条。",
            "采集物原版图标与全图点位深度清洗：采集物升级为按种类原版图标并支持「单个点位 / 密集片区」双模式；清洗剔除内部相机脏点、补齐典籍信件阅读物，奇波雷达升级柔和星铃音并消除骑乘误报。",
            "PyQt6 架构升级与 Win10/Win11 稳定性加固：全面升级 PyQt6 根治 Intel 核显 D3D9on12 启动闪退，支持浏览器主控自动兜底、单实例防多开，并修复 Win10/Win11 全屏置顶与 165Hz 跨带隐藏掉底。",
        ),
    },
    {
        "version": "v1.1.1",
        "date": "2026-12-11",
        "title": "Win11 无边框全屏修复与罗盘序号显示",
        "items": (
            "Win11 前台隐身修复：修复 Windows 11 无边框全屏与隐藏辅助窗口误触发前台遮罩隐身的问题，游戏切屏与前台显示更稳固。",
            "星弧罗盘显示站号：周身星弧罗盘同步显示当前 GPS 检查点序号与距离，跑图一眼对应站号更直观。",
        ),
    },
    {
        "version": "v1.1.0",
        "date": "2026-12-10",
        "title": "奇波图鉴、星弧罗盘与路线工坊大更新",
        "items": (
            "149 种像素奇波图鉴：独立星图支持按物种勾选筛选，游戏大地图同步显示像素小人、名称数量与锚点引线。",
            "165Hz 星弧罗盘与奇波雷达：角色周身星弧实时指路，自动识别小地图内及边缘稀有奇波并轻声提醒。",
            "星图航道与返航标：小地图显示 40 米航道虚线、偏航琥珀返航标与幽灵站号，主控台可调 15%～100% 透明度。",
            "在线路线创意工坊：侧边栏与托盘新增「路线创意工坊 ↗」直达入口，按需联网浏览、一键载入或分享手绘路线。",
            "自定义热键与多账号：支持自由改绑热键，新增 Alt+E 核销 30 米最近点与 Alt+N 跳站；支持多账号独立进度及 JSON 导入导出。",
            "每日宝箱与 Win11 优化：新增每日宝箱独立分组与三区候选路线、窗口置顶/手动选窗；重构 Win11 采集链路，解决高分双屏切屏隐身问题。",
        ),
    },
    {
        "version": "v1.0.1",
        "date": "2026-12-09",
        "title": "首个公开稳定版",
        "items": (
            "提供大地图点位实时投影、小地图 GPS 实时领航与奇波/宝箱/星律自动核销，纯本地视觉识别零侵入。",
            "内置新芽山谷、弗利斯城邦与夏露露村离线地图、首领立绘与常用扫图路线，按 F9 可打开独立网页星图。",
            "主控台支持按区域统计探索进度、一键导出脱敏诊断日志包与轻量版本更新检查。",
        ),
    },
)


def _norm_version(version: str) -> str:
    return version.strip().lstrip("vV") if isinstance(version, str) else ""


def get_release_note(version: str = APP_VERSION) -> dict[str, object] | None:
    target = _norm_version(version)
    if not target:
        return None
    for entry in RELEASE_NOTES:
        if _norm_version(str(entry.get("version", ""))) == target:
            return entry
    return None


def format_release_notes(*, version: str | None = None, include_header: bool = True) -> str:
    entries = (get_release_note(version),) if version else RELEASE_NOTES
    blocks: list[str] = []
    for entry in entries:
        if not entry:
            continue
        lines: list[str] = []
        if include_header:
            ver = str(entry.get("version", "")).strip()
            date = str(entry.get("date", "")).strip()
            title = str(entry.get("title", "")).strip()
            header = ver
            if date:
                header = f"{header}（{date}）"
            if title:
                header = f"{header} · {title}"
            lines.append(header)
        for item in entry.get("items", ()):
            text = str(item).strip()
            if text:
                lines.append(f"• {text}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)



_KO_RELEASE_TEXT = (('경로 편집 강화, 탐색 이동 기록 및 PyQt6 전환', ('7개 탭 제어판과 웹 오버레이 설정 패널: 데스크톱 제어판을 7개 탭으로 구분하고 웹 지도에 슬라이드 설정 패널을 추가했습니다. 세 환경에 눈에 띄는 새 버전 알림을 동기화합니다.', '경로 편집 및 창작마당 관리 강화: 모든 경로의 한 번에 순서 뒤집기, 이름 변경, 개별 지점 드래그·삽입·삭제, 순간이동 지점별 구간 분리, 50m/80m/100m 탐색 범위 조절, 작성자의 경로 수정·삭제를 지원합니다.', '탐색 이동 기록, 자유 탐색 방향 안내와 간결한 HUD: 큰 지도에서 이번 탐색의 이동 기록과 특수 키보 감지 위치를 반투명하게 표시합니다. 정밀 도달/여유 도달/자유 탐색 모드와 방향 안내 조절, 상단 상태 표시줄 숨기기를 추가했습니다.', '채집물 원본 아이콘과 지도 지점 정리: 채집물의 종류별 원본 아이콘과 개별 지점/밀집 구역 표시를 지원합니다. 잘못 포함된 내부 카메라 지점을 제거하고 책·편지 등 읽을거리를 보완했습니다. 특수 키보 레이더 알림음을 부드러운 종소리로 바꾸고 탑승 중 오탐지를 해결했습니다.', 'PyQt6 전환 및 Win10/Win11 안정성 개선: Intel 내장 그래픽 D3D9on12 실행 시 충돌 문제를 해결했습니다. 웹 제어판 자동 대체, 중복 실행 방지를 지원하고 Win10/Win11 전체 화면의 항상 위 표시와 165Hz 환경에서 오버레이 표시가 사라지는 문제를 수정했습니다.')), ('Win11 테두리 없는 전체 화면 대응 및 방향 안내 지점 번호 표시', ('Win11 활성 창 표시 문제 수정: 테두리 없는 전체 화면과 숨겨진 보조 창이 오버레이 표시를 잘못 중단시키는 문제를 수정했습니다.', '캐릭터 주변 방향 안내에 현재 GPS 경유 지점 번호와 거리를 함께 표시합니다.')), ('키보 도감, 캐릭터 주변 방향 안내 및 공유 경로 개선', ('149종 키보 픽셀 도감: 웹 지도에서 종류별로 필터링하며 큰 지도에 픽셀 아이콘, 이름, 개체 수, 실제 지점 연결선을 표시합니다.', '165Hz 캐릭터 주변 방향 안내와 특수 키보 레이더: 길을 화면에 실시간으로 안내하고 미니맵 내부 및 가장자리의 희귀·특수 키보 아이콘을 화면 인식으로 감지해 알림음을 재생합니다.', '미니맵 경로 가이드선과 복귀 표시: 폭 40m 점선 경로와 이탈 시 황색 복귀 표시, 경유 지점 번호를 표시하며 제어판에서 투명도를 15%~100%로 조절할 수 있습니다.', '온라인 공유 경로 창작마당: 사이드바와 트레이에 바로가기 추가. 필요할 때 연결하여 경로를 둘러보고 불러오거나 직접 만든 경로를 공유할 수 있습니다.', '사용자 지정 단축키와 로컬 프로필: Alt+E로 30m 이내 가장 가까운 지점을 완료 체크하고 Alt+N으로 지점을 건너뛰는 기능, 프로필별 진행 기록 및 JSON 가져오기/내보내기를 지원합니다.', '일일 보물상자 및 Win11 개선: 일일 보물상자 필터와 3개 지역 후보 경로, 항상 위 및 수동 대상 창 지정, Win11 캡처 및 듀얼 모니터 창 전환 표시 관련 수정.')), ('첫 공개 안정 버전', ('큰 지도 지점 실시간 표시, 미니맵 GPS 실시간 길 안내, 키보/보물상자/별의 선율 자동 완료 체크를 제공합니다. 순수 로컬 비침습 화면 인식 방식입니다.', '새싹 골짜기, 플리스 성방, 샤루루 마을의 오프라인 지도와 보스 이미지, 기본 탐색 경로를 포함합니다. F9로 웹 지도를 열 수 있습니다.', '제어판에서 지역별 탐색 진행 기록을 확인하고 민감정보를 가린 진단 로그 묶음 내보내기와 간단한 업데이트 확인을 지원합니다.')))
RELEASE_NOTES_KO = tuple(dict(entry, title=localized[0], items=localized[1])
                         for entry, localized in zip(RELEASE_NOTES, _KO_RELEASE_TEXT))

# Populate only from verified Korean-release metadata. Original notes remain separate.
# These entries describe exact verified Korean package tags, including
# private beta candidates. They are not a declaration of publication.
KO_RELEASE_NOTES_BY_DISPLAY: dict[str, tuple[str, ...]] = {
    "1.20k beta.11": (
        "Windows 기본 트레이 메뉴에서 제어판 등의 동작을 실행하도록 개선했습니다.",
    ),
    "1.20k beta.18": (
        "경로 보관함이나 확인 창을 닫아도 오버레이가 종료되지 않고 트레이에서 계속 실행되도록 수정했습니다.",
    ),
    "1.20k beta.113": (
        "특수 키보 진단 기록을 명시적으로 허용하면 감지 주변의 작은 미니맵 자료를 로컬에 저장합니다.",
        "진단 ZIP의 숫자 변환 오류를 수정하고 저장 실패를 진단 로그에 표시합니다. 기본값은 꺼짐이며 자동 전송하지 않습니다.",
    ),
    "1.20k beta.114": (
        "문제 진단 메뉴와 경로 관련 버튼에 바로 접근하기 쉽도록 배치를 개선했습니다.",
        "진단을 허용한 경우 이로치 미검출 기록 버튼으로 최근 최대 5초의 원형 미니맵을 직접 저장할 수 있습니다.",
        "100번 이상의 경유지 번호도 실제 번호로 표시하도록 수정했습니다.",
    ),
    "1.20k beta.115": (
        "M 지도에서 지점·경로를 한 번에 숨기거나 다시 표시할 수 있으며 기존 필터와 안내 상태를 유지합니다.",
        "특수 키보의 가장자리 감지는 불확실한 후보를 거부하도록 강화했습니다. 오탐 감소를 우선하여 일부 정상 아이콘도 놓칠 수 있습니다.",
        "간편 화면의 버튼 잘림과 창작마당 경로 캐시 복구를 개선했습니다. 복구할 수 없는 이전 경로 기록도 임의로 삭제하지 않습니다.",
    ),
    "1.20k beta.116": (
        "일반 실행은 관리자 권한을 강제하지 않습니다. 실제 권한 오류가 있을 때 원인에 맞는 해결 방법을 안내합니다.",
        "업데이트 시 권한·파일 잠금·저장 공간 문제를 구분해 안내하고, 해당 오류로 기존 버전을 자동 전환하지 않습니다.",
    ),
    "1.20k beta.117": (
        "경로 보관함을 작은 창으로 사용해도 공유 경로 가져오기 버튼을 누를 수 있도록 수정했습니다.",
        "확인된 한국어판 버전별 변경 내역을 원본 프로젝트 기록과 구분하여 표시합니다.",
    ),
    "1.20k beta.118": (
        "위치나 카메라 방향을 다시 확인하는 동안 마지막 방향과 현재 안내를 구분하고, 오래된 거리 숫자를 표시하지 않도록 수정했습니다.",
        "설정·하우징 등 확인된 메뉴로 전환할 때 이전 미니맵 안내를 제거합니다.",
        "상자와 우미는 실제 획득 증거가 확보되기 전까지 자동 완료를 추가하지 않습니다. 기존 수동 완료와 되돌리기를 유지합니다.",
    ),
    "1.20k beta.119": (
        "F9와 전체 지도에서 현재 표시할 종류를 이름 붙여 저장하고, 필터 세트를 적용하거나 되돌릴 수 있습니다.",
        "기존 경로를 최대 8개까지 묶어 이어갈 수 있습니다. 완료된 경로 다음의 안내는 직접 시작합니다.",
        "필터 세트와 경로 대기열은 프로필별로 분리하여 저장합니다. 구버전에서 기록을 다시 저장해도 보존되도록 개선했습니다.",
        "경로 대기열은 작은 창에서도 스크롤과 키보드로 조작할 수 있으며 선택만으로 안내가 시작되지 않습니다.",
        "지도를 닫거나 지역을 바꿀 때 이전 마커의 임시 표시 정보를 정리하여 다른 지역의 점이 남지 않도록 수정했습니다. 설정한 마커 크기는 유지합니다.",
        "일부 단일 경로의 지점 도착 기록은 JSON을 한 번에 기록하도록 개선했습니다. 저장 형식은 그대로이며 여러 경로나 제한을 넘는 데이터에는 기존 저장 방식을 유지합니다.",
    ),
}

def release_notes_key() -> str | None:
    version = DISPLAY_VERSION.strip()
    if not version or "빌드 확인 불가" in version or len(version) > 64:
        return None
    # Source builds retain the legacy original-notes acknowledgement.
    if version == APP_KO_VERSION:
        return APP_VERSION
    return version if KO_RELEASE_NOTES_BY_DISPLAY.get(version) else None

def format_ko_release_notes(version: str | None = None) -> str:
    key = version or release_notes_key()
    return "\n".join("• " + item for item in KO_RELEASE_NOTES_BY_DISPLAY.get(key, ()) if item)

def format_ko_release_history(current: str | None = None) -> str:
    current = DISPLAY_VERSION if current is None else current
    blocks = [version + "\n" + format_ko_release_notes(version)
              for version in reversed(KO_RELEASE_NOTES_BY_DISPLAY)
              if version != current]
    return "\n\n".join(blocks)

def get_release_note_ko(version: str = APP_VERSION) -> dict[str, object] | None:
    target = _norm_version(version)
    if not target:
        return None
    return next((entry for entry in RELEASE_NOTES_KO if _norm_version(str(entry.get("version", ""))) == target), None)

def format_release_notes_ko(*, version: str | None = None, include_header: bool = True) -> str:
    entries = (get_release_note_ko(version),) if version else RELEASE_NOTES_KO
    blocks: list[str] = []
    for entry in entries:
        if not entry:
            continue
        lines: list[str] = []
        if include_header:
            ver = str(entry.get("version", "")).strip()
            date = str(entry.get("date", "")).strip()
            title = str(entry.get("title", "")).strip()
            header = ver
            if date:
                header = f"{header} ({date})"
            if title:
                header = f"{header} · {title}"
            lines.append(header)
        for item in entry.get("items", ()):
            text = str(item).strip()
            if text:
                lines.append(f"• {text}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)

def resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[1]


def _portable_state_dir(executable: Path) -> Path:
    """Stable data directory for explicitly initialized, versioned portable installs.

    Legacy flat installs retain their existing sibling state. A recognized portable
    layout fails closed if its shared state is missing; never create fresh progress
    implicitly when a portable installation is incomplete.
    """
    import json
    base = executable.resolve().parent
    versions = base.parent
    root = versions.parent
    marker = root / ".staratlas-portable.json"
    if versions.name != "staratlas-versions":
        return base / "state"
    try:
        if marker.is_symlink() or marker.is_junction() or not marker.is_file() or marker.stat().st_size > 4096:
            raise ValueError("invalid portable marker")
        with marker.open("rb") as handle:
            raw = handle.read(4097)
        if len(raw) > 4096 or json.loads(raw) != {"schema": "staratlas-portable-v1"}:
            raise ValueError("invalid portable marker")
        shared = root / "state"
        if not shared.is_dir() or shared.is_symlink() or shared.is_junction():
            raise ValueError("shared state unavailable")
        if (base / "state").exists():
            raise ValueError("conflicting version-local state")
        return shared
    except (OSError, ValueError, TypeError) as error:
        raise RuntimeError("StarAtlas 진행 기록 폴더를 확인할 수 없습니다. 기존 기록을 보호하기 위해 시작을 중단합니다.") from error


def state_dir() -> Path:
    if getattr(sys, "frozen", False):
        return _portable_state_dir(Path(sys.executable))
    return resource_root() / "state"


def metadata() -> dict[str, str]:
    return dict(
        app_name=APP_NAME,
        app_short_name=APP_SHORT_NAME,
        app_version=APP_VERSION,
        engine_version=ENGINE_VERSION,
        author_name=AUTHOR_NAME,
        release_url=RELEASE_URL,
        upstream_author_url=UPSTREAM_AUTHOR_URL,
        qq_group=QQ_GROUP,
        anti_resale_notice=ANTI_RESALE_NOTICE,
        data_source_summary=DATA_SOURCE_SUMMARY,
        data_source_detail=DATA_SOURCE_DETAIL,
        capture_detail=CAPTURE_DETAIL,
        app_display_name=APP_DISPLAY_NAME,
        app_short_display_name=APP_SHORT_DISPLAY_NAME,
        korean_translation_credit=KOREAN_TRANSLATION_CREDIT,
        qq_group_ko=QQ_GROUP_DISPLAY,
        anti_resale_notice_ko=ANTI_RESALE_NOTICE_KO,
        data_source_summary_ko=DATA_SOURCE_SUMMARY_KO,
        data_source_detail_ko=DATA_SOURCE_DETAIL_KO,
        capture_detail_ko=CAPTURE_DETAIL_KO,
    )


STATIC_DIR = resource_root() / "ap_map_overlay" / "static"
