"""Presentation-only first-use guidance, derived from existing tracking status."""
from dataclasses import dataclass


@dataclass(frozen=True)
class RecoveryPlan:
    button: str
    page: str
    emphasize: bool
    note: str
    diagnostic_button: str = "게임 연결 설정"
    diagnostic_page: str = "connection"


def recovery_plan(status, *, manual=False, gpu_error=False):
    """No inference about new fixes or capture, and no automatic recovery action."""
    if status == "paused":
        return RecoveryPlan("게임 연결", "connection", False,
                            "오버레이가 꺼져 있습니다. 다시 사용하려면 상단 오버레이 스위치를 켜세요.")
    if gpu_error:
        return RecoveryPlan("문제 진단", "diagnostics", True,
                            "오버레이 오류입니다. 앱의 전체 지도는 계속 이용할 수 있습니다. 문제 진단에서 로컬 로그를 확인하거나 게임 연결 설정을 점검하세요.")
    if status == "target_missing":
        return RecoveryPlan("게임 연결", "connection", True,
                            "대상 창을 찾지 못했습니다. 게임 창을 연 뒤 목록을 갱신하거나 현재 창을 직접 지정하세요." if manual else
                            "게임 창 대기 중입니다. 이 PC에서 게임을 실행하고 게임 화면으로 돌아가세요. 원격·클라우드 창 자체를 인식할 때만 직접 선택하세요.")
    if status in ("route_mismatch", "map_mismatch"):
        return RecoveryPlan("경로 보기", "routes", True,
                            "안내 지역과 현재 인식한 지역이 다릅니다. 안내 지역으로 직접 이동하거나 원하는 경로를 선택하세요. 현재 진행은 유지됩니다.",
                            "현재 경로 보기", "routes")
    if status == "coast":
        return RecoveryPlan("인식 점검", "diagnostics", True,
                            "추정 위치 상태입니다. 게임 화면으로 돌아가 미니맵이 가려지지 않았는지 확인하세요. 경로는 유지됩니다.")
    if status == "map_hold":
        return RecoveryPlan("인식 점검", "diagnostics", True,
                            "큰 지도의 마지막 위치만 알려져 있습니다. 게임 화면이나 큰 지도를 다시 확인하세요. 위치가 확인되기 전에는 추정 안내를 실제 좌표로 보지 마세요.")
    if status == "lost":
        return RecoveryPlan("인식 점검", "diagnostics", True,
                            "게임 창은 연결됐지만 위치를 확인하지 못했습니다. 게임 화면의 미니맵 또는 큰 지도를 확인하세요. 계속 안 되면 문제 진단에서 로그를 확인하세요.")
    if status == "map":
        return RecoveryPlan("게임 연결", "connection", False,
                            "큰 지도를 인식했습니다. 플레이어 위치 안내가 필요하면 게임 화면으로 돌아가 미니맵을 확인하세요.")
    return RecoveryPlan("게임 연결", "connection", False,
                        "게임 연결과 위치 인식 상태를 확인했습니다. 문제가 발생하면 이 화면에서 연결 설정과 로컬 로그를 확인하세요.")
