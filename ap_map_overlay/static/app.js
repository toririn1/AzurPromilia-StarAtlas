(() => {
  const canvas = document.getElementById("mapCanvas");
  const ctx = canvas.getContext("2d");

  const state = {
    areas: [],
    areaMap: {},
    filterGroups: [],
    groupMeta: {},
    currentAreaId: 100000,
    loadedAreaId: 0,
    knownVersion: -1,
    reqSeq: 0,
    followVisionArea: true,
    viewMode: new URLSearchParams(window.location.search).get("mode") === "overlay" ? "overlay" : "atlas",
    filters: {
      active_groups: [],
      show_routes: false,
      hide_done: false,
      auto_verify_kibo_puzzle: true,
      auto_verify_chest_wumi: true,
      auto_verify_astraxiom: false,
      search_query: "",
    },
    pois: [],
    stats: null,
    vision: null,
    gps: null,
    featureModules: {},
    knownGpsVersion: -1,
    gpsDrawMode: false,
    dragWaypoint: null,
    drawCursor: null,
    showDetectRange: true,
    detectRadiusM: 0,
    appVersion: "",
    appDisplayName: "StarAtlas",
    releaseNotes: "",
    updateAvailable: null,
    autoOpenedUpdateUrl: false,
    laneHalfWidthM: 0,
    previewRoute: null,
    hoverStroke: null,
    guideOpen: false,
    camLeft: 1800,
    camTop: 2200,
    camZoom: 0.35,
    dragging: false,
    dragMoved: false,
    dragStartX: 0,
    dragStartY: 0,
    dragStartLeft: 0,
    dragStartTop: 0,
    hoveredPoi: null,
    selectedPoi: null,
    seenToastIds: new Set(),
  };

  const mapImages = {};
  const habitatHits = new Map();
  const mapChrome = document.querySelectorAll(".top-bar, .map-notice");
  const kibo = { byArea: {}, element: "", cardArea: null, changes: Promise.resolve() };
  const collect = { byArea: {}, cat: "", cardArea: null, changes: Promise.resolve(), zoneKey: "", zones: [] };
  const collectZoneHits = [];
  const COLLECT_ZONE_COLORS = {
    "花卉": [244, 198, 92],
    "野果": [244, 126, 138],
    "作物": [122, 214, 136],
    "药草": [88, 218, 192],
    "矿石": [104, 196, 255],
    "石材": [182, 200, 214],
    "木材": [218, 168, 114],
    "灌木": [132, 196, 118],
  };
  // Korean aliases are display-only; raw API keys and stored filters stay unchanged.
  const COLLECT_CATEGORY_KO = Object.freeze({"花卉": "꽃", "野果": "야생 열매", "作物": "농작물", "药草": "약초", "矿石": "광석", "石材": "석재", "木材": "목재", "灌木": "관목", "其他": "기타"});
  const PRESET_LABELS_KO = Object.freeze({"gzhzr-fls-1-full.apbroute": ["弗利斯 · 完整扫图（3 条）", "전체 탐색", "플리스 성방 · 전체 탐색 (3개 구간)"], "gzhzr-fls-2-mini.apbroute": ["弗利斯 · 极简扫图（15 条短线）", "간편 탐색", "플리스 성방 · 간편 탐색 (15개 구간)"], "gzhzr-fls-3-boss.apbroute": ["弗利斯 · 可选 Boss 路线（2 条）", "선택 보스 경로", "플리스 성방 · 선택 보스 경로 (2개 구간)"], "gzhzr-xysg-1-full.apbroute": ["新芽山谷 · 完整扫图（3 条）", "전체 탐색", "새싹 골짜기 · 전체 탐색 (3개 구간)"], "gzhzr-xysg-2-mini.apbroute": ["新芽山谷 · 极简扫图（14 条短线）", "간편 탐색", "새싹 골짜기 · 간편 탐색 (14개 구간)"], "gzhzr-xysg-3-boss.apbroute": ["新芽山谷 · 可选 Boss 路线（2 条）", "선택 보스 경로", "새싹 골짜기 · 선택 보스 경로 (2개 구간)"], "gzhzr-xysg-4-butterfly-bat.apbroute": ["新芽山谷 · 幻蝶 × 影蝠 定向路线", "레피디릭·나이트윙 집중 탐색", "새싹 골짜기 · 레피디릭·나이트윙 집중 탐색"], "daily_chest_100000": ["每日宝箱 · 扫图路线", "일일 보물상자 후보", "새싹 골짜기 · 일일 보물상자 후보"], "daily_chest_101000": ["每日宝箱 · 扫图路线", "일일 보물상자 후보", "플리스 성방 · 일일 보물상자 후보"], "daily_chest_200000": ["每日宝箱 · 扫图路线", "일일 보물상자 후보", "샤루루 마을 · 일일 보물상자 후보"]});
  const GENERATED_PRESET_NAMES_KO = Object.freeze({"预设·弗利斯 · 完整扫图（3 条）": "기본 경로 · 플리스 성방 · 전체 탐색 (3개 구간)", "预设·弗利斯·完整扫图 · 第 1 条": "기본 경로 · 플리스 성방 · 전체 탐색 · 1번 구간", "预设·弗利斯·完整扫图 · 第 2 条": "기본 경로 · 플리스 성방 · 전체 탐색 · 2번 구간", "预设·弗利斯·完整扫图 · 第 3 条": "기본 경로 · 플리스 성방 · 전체 탐색 · 3번 구간", "预设·弗利斯 · 极简扫图（15 条短线）": "기본 경로 · 플리스 성방 · 간편 탐색 (15개 구간)", "预设·弗利斯·极简扫图 · 第 1 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 1번 구간", "预设·弗利斯·极简扫图 · 第 2 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 2번 구간", "预设·弗利斯·极简扫图 · 第 3 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 3번 구간", "预设·弗利斯·极简扫图 · 第 4 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 4번 구간", "预设·弗利斯·极简扫图 · 第 5 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 5번 구간", "预设·弗利斯·极简扫图 · 第 6 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 6번 구간", "预设·弗利斯·极简扫图 · 第 7 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 7번 구간", "预设·弗利斯·极简扫图 · 第 8 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 8번 구간", "预设·弗利斯·极简扫图 · 第 9 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 9번 구간", "预设·弗利斯·极简扫图 · 第 10 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 10번 구간", "预设·弗利斯·极简扫图 · 第 11 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 11번 구간", "预设·弗利斯·极简扫图 · 第 12 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 12번 구간", "预设·弗利斯·极简扫图 · 第 13 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 13번 구간", "预设·弗利斯·极简扫图 · 第 14 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 14번 구간", "预设·弗利斯·极简扫图 · 第 15 条": "기본 경로 · 플리스 성방 · 간편 탐색 · 15번 구간", "预设·弗利斯 · 可选 Boss 路线（2 条）": "기본 경로 · 플리스 성방 · 선택 보스 경로 (2개 구간)", "预设·弗利斯·可选 Boss · B1": "기본 경로 · 플리스 성방 · 선택 보스 경로 · B1", "预设·弗利斯·可选 Boss · B2": "기본 경로 · 플리스 성방 · 선택 보스 경로 · B2", "预设·新芽山谷 · 完整扫图（3 条）": "기본 경로 · 새싹 골짜기 · 전체 탐색 (3개 구간)", "预设·新芽山谷·完整扫图 · 第 1 条": "기본 경로 · 새싹 골짜기 · 전체 탐색 · 1번 구간", "预设·新芽山谷·完整扫图 · 第 2 条": "기본 경로 · 새싹 골짜기 · 전체 탐색 · 2번 구간", "预设·新芽山谷·完整扫图 · 第 3 条": "기본 경로 · 새싹 골짜기 · 전체 탐색 · 3번 구간", "预设·新芽山谷 · 极简扫图（14 条短线）": "기본 경로 · 새싹 골짜기 · 간편 탐색 (14개 구간)", "预设·新芽山谷·极简扫图 · 第 1 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 1번 구간", "预设·新芽山谷·极简扫图 · 第 2 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 2번 구간", "预设·新芽山谷·极简扫图 · 第 3 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 3번 구간", "预设·新芽山谷·极简扫图 · 第 4 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 4번 구간", "预设·新芽山谷·极简扫图 · 第 5 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 5번 구간", "预设·新芽山谷·极简扫图 · 第 6 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 6번 구간", "预设·新芽山谷·极简扫图 · 第 7 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 7번 구간", "预设·新芽山谷·极简扫图 · 第 8 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 8번 구간", "预设·新芽山谷·极简扫图 · 第 9 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 9번 구간", "预设·新芽山谷·极简扫图 · 第 10 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 10번 구간", "预设·新芽山谷·极简扫图 · 第 11 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 11번 구간", "预设·新芽山谷·极简扫图 · 第 12 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 12번 구간", "预设·新芽山谷·极简扫图 · 第 13 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 13번 구간", "预设·新芽山谷·极简扫图 · 第 14 条": "기본 경로 · 새싹 골짜기 · 간편 탐색 · 14번 구간", "预设·新芽山谷 · 可选 Boss 路线（2 条）": "기본 경로 · 새싹 골짜기 · 선택 보스 경로 (2개 구간)", "预设·新芽山谷·可选 Boss · B1": "기본 경로 · 새싹 골짜기 · 선택 보스 경로 · B1", "预设·新芽山谷·可选 Boss · B2": "기본 경로 · 새싹 골짜기 · 선택 보스 경로 · B2", "预设·新芽山谷 · 幻蝶 × 影蝠 定向路线": "기본 경로 · 새싹 골짜기 · 레피디릭·나이트윙 집중 탐색", "预设·新芽山谷·幻蝶 × 影蝠 · 第 1 条": "기본 경로 · 새싹 골짜기 · 레피디릭·나이트윙 집중 탐색 · 1번 구간", "预设·每日宝箱·扫图 · 新芽山谷": "기본 경로 · 새싹 골짜기 · 일일 보물상자 후보", "预设·每日宝箱·扫图 · 弗利斯城邦": "기본 경로 · 플리스 성방 · 일일 보물상자 후보", "预设·每日宝箱·扫图 · 夏露露村": "기본 경로 · 샤루루 마을 · 일일 보물상자 후보", "预设·每日宝箱 · 扫图路线": "기본 경로 · 일일 보물상자 후보"});
  function presetDisplayName(route) {
    const record = PRESET_LABELS_KO[route.id];
    return record && route.name === record[0] ? record[2] : route.name;
  }
  const DAILY_AREAS_KO = Object.freeze({100000:["新芽山谷","새싹 골짜기"],101000:["弗利斯城邦","플리스 성방"],200000:["夏露露村","샤루루 마을"]});
  function generatedRouteId(routeId) {
    return typeof routeId === "string" && /^route_[0-9]+$/.test(routeId);
  }
  function normalizeRouteDots(sourceName) {
    return typeof sourceName === "string" ? sourceName.replace(/ *· */g, "·") : "";
  }
  const NORMALIZED_PRESETS_KO = Object.freeze(Object.fromEntries(
    Object.entries(GENERATED_PRESET_NAMES_KO).map(([raw, label]) => [normalizeRouteDots(raw), label])
  ));
  function dailyRouteArea(routeId, sourceName, areaId) {
    const area = DAILY_AREAS_KO[areaId];
    if (!generatedRouteId(routeId) || !area) return null;
    const normalized = normalizeRouteDots(sourceName);
    return normalized === "预设·每日宝箱·扫图·" + area[0] || normalized === "预设·每日宝箱·扫图路线" ? area : null;
  }
  function waypointDisplayLabel(gps, rawLabel) {
    const daily = dailyRouteArea(gps.route_id, gps.route_name, gps.area_id);
    return daily && rawLabel === daily[0] ? daily[1] : rawLabel;
  }
  // Curated Korean display-only translations of the public listing on 2026-12-28.
  // Resolve by exact UUID AND unchanged source field; future edits/new routes retain original.
  const PUBLIC_WORKSHOP_KO = Object.freeze({"689d42b2-6edd-4e20-98c1-7b5c3fb004ab":{"title":["新芽山谷全图扫图90%兼宝箱路线","새싹 골짜기 90% 탐색 및 보물상자 경로"],"summary":["12.21,传送怯影之翼直接开始,9蝴蝶蛋 快飞到33附近有角斗蜥蛋,24在桥洞,31宝箱在溶洞里,需要从悬崖上往下飞,然后再飞空中到32,不扫图可以直接跳过32, 点位40平飞41","12/21. 나이트폴로 순간이동하면 바로 시작합니다. 9번은 나비 키보 알, 33번 근처에는 프레이자드 알이 있습니다. 24번은 다리 아래, 31번 상자는 동굴 안에 있으므로 절벽 위에서 아래로 날아가세요. 이후 32번으로 다시 비행합니다. 탐색이 목적이 아니면 32번은 건너뛰세요. 40번에서 41번까지 수평 비행하면 됩니다."]},"54674d70-5010-4425-93fd-3aebbb7e66ff":{"title":["城邦全图90%扫图兼宝箱路线","플리스 성방 90% 탐색 및 보물상자 경로"],"summary":["12.23.点位说明14在二楼15在飞艇,17-19和38附近有派派可以顺带采集,30的宝箱在荷叶上","12/23. 14번은 2층, 15번은 비행선 위입니다. 17~19번 및 38번 근처에서 파파이나무도 함께 채집할 수 있습니다. 30번 상자는 연잎 위에 있습니다."]},"8029039d-8eeb-4844-a079-1d9d77da5096":{"title":["图1找蛋","지도 1 알 찾기"],"summary":["个人用自画找蛋路线,待优化","개인용으로 직접 그린 알 찾기 경로입니다. 추후 개선 예정입니다."]},"e02bc566-8b2d-4e15-b93f-37bfd7e49da8":{"title":["蝴蝶蝙蝠我爱你路线","나비·박쥐 키보 사랑해 경로"],"summary":["先传送到蝴蝶boss,路过含一只三角蜥","먼저 나비 보스로 순간이동하세요. 이동 중 트리자드 한 마리도 만날 수 있습니다."]},"6ce04847-05ef-4df2-86a7-b55064e9a892":{"title":["图2找蛋","지도 2 알 찾기"],"summary":["优化了一下100距离。到检查点切换角色。而不是无脑到点","100m 거리를 기준으로 개선했습니다. 경유 지점에 도착한 뒤 캐릭터를 교체하세요. 무작정 지점만 밟는 경로가 아닙니다."]},"d3da006c-c156-48fe-9b61-62195f90709c":{"title":["新芽山谷每日宝箱","새싹 골짜기 일일 보물상자"],"summary":["",""]},"ec1288c7-7652-42ba-925e-e23de1b20c13":{"title":["扫图 山谷","골짜기 탐색"],"summary":["",""]},"728ac3e9-b93d-448d-a110-892b63055ca8":{"title":["弗利斯城邦每日宝箱","플리스 성방 일일 보물상자"],"summary":["",""]},"c30cbc50-b727-421d-95a5-5b1ad469f236":{"title":["新芽山谷每日宝箱+全图","새싹 골짜기 일일 보물상자 + 전체 탐색"],"summary":["结合每日刷新宝箱点位的跑全图路线,已以80M覆盖范围修正","일일 갱신 보물상자 지점을 포함한 전체 탐색 경로입니다. 80m 탐색 범위를 기준으로 조정했습니다."]},"55435763-66fb-4de5-9f37-5d622033e190":{"title":["城邦主城傳點起掃圖","플리스 성방 본성 순간이동 지점부터 탐색"],"summary":["自用","개인용"]},"b164f9d6-5332-457c-842e-f5e5d73bbbc3":{"title":["路线 1","경로 1"],"summary":["12/13.优化为在检查点切换角色将蛋刷出来.若不是非得到蛋点位.已经自己跑过试过还行","12/13. 경유 지점에서 캐릭터를 교체해 알을 등장시키도록 개선했습니다. 알이 있는 지점까지 반드시 갈 필요는 없습니다. 직접 몇 번 돌아봤고 괜찮았습니다."]},"a48f0cee-18a0-4ec4-9cfe-000166d302fc":{"title":["图2找蛋","지도 2 알 찾기"],"summary":["12/13去掉了无效传送点.依旧存在偶尔不显示路线,无法达成检查点的情况。善用跳过本站。检查点的目的是切换角色刷出蛋。","12/13. 무효한 순간이동 지점을 제거했습니다. 간혹 경로가 표시되지 않거나 경유 지점에 도달하지 못할 수 있으니 현재 지점 건너뛰기를 활용하세요. 경유 지점은 캐릭터를 교체해 알을 등장시키는 것이 목적입니다."]},"68b870c0-97e5-41ef-a72e-1a9858cf0491":{"title":["弗利斯城邦每日宝箱+全图","플리스 성방 일일 보물상자 + 전체 탐색"],"summary":["结合每日刷新宝箱点位的跑全图路线,已以80M覆盖范围修正,有容错率,遇到障碍物可适当绕行","일일 갱신 보물상자 지점을 포함한 전체 탐색 경로입니다. 80m 탐색 범위를 기준으로 조정했으며 여유 범위가 있어 장애물이 나오면 적당히 우회해도 됩니다."]},"780567d9-2dba-4b32-9bb1-f84ec03ab0d8":{"title":["扫图 城邦","성방 탐색"],"summary":["",""]},"8782ce72-e953-43c8-97d3-40b88b172157":{"title":["每日派派","일일 파파이 채집"],"summary":["",""]},"e74ab7cb-55e1-407e-8489-010619c2d8e2":{"title":["我的闪光小黑小白呢","내 반짝 소흑소백은 어디에?"],"summary":["黄鸡我问你我闪光灵巧聪慧黑白呢?","제작사에 묻습니다. 재빠르고 영리한 내 반짝 소흑소백은 어디에 있나요?"]},"2a2044d6-4147-4dd5-aa91-2f5c899cadd2":{"title":["浇水元素照料","물 원소 돌보기 (물 주기)"],"summary":["水岩灵一家+落星猫一家","아쿠아 록 계열 + 루나냥 계열"]},"6bd4da92-0fc7-45e8-9fec-5a56619e1018":{"title":["每日派派PROMAX","일일 파파이 채집 PROMAX"],"summary":["",""]},"1096371c-e046-4ec5-88db-783bc47f62ed":{"title":["铁球蜥分三段跑","아이언 리자드 3구간 파밍"],"summary":["铁球蜥分布比较散,分段跑更方便,有一只在蝙蝠蝴蝶线路上可以顺手抓了","아이언 리자드는 흩어져 있어 구간을 나눠 도는 것이 편합니다. 나비·박쥐 경로에도 한 마리가 있으므로 같이 포획할 수 있습니다."]},"2bf5f4ef-6e07-4f85-b27c-c3bd10668ee6":{"title":["路线 12","경로 12"],"summary":["自用掃圖城1","개인용 성방 탐색 1"]},"8c6925d1-dfe7-4e47-b929-2d50c9860941":{"title":["每日派派最终决定版","일일 파파이 채집 최종 결정판"],"summary":["推荐用寒悠悠跑攻一次大量收割","한요요로 달리기 공격을 활용하면 한 번에 대량 채집할 수 있습니다."]},"920a2f3c-75fd-4f5f-982a-715f0dff69ff":{"title":["自用掃圖山1","개인용 골짜기 탐색 1"],"summary":["",""]},"c5916943-2110-4264-918d-bbaeb8b12ff2":{"title":["自用掃圖山2","개인용 골짜기 탐색 2"],"summary":["",""]},"091e69ac-ca71-4b4e-8bc2-0ba6845abe81":{"title":["自用掃圖城2","개인용 성방 탐색 2"],"summary":["",""]},"2f387eeb-1170-432c-abc2-d33a55939637":{"title":["自用掃圖城4","개인용 성방 탐색 4"],"summary":["",""]},"99091f53-818d-43a9-b457-86d81fa1f50f":{"title":["自用掃圖城3","개인용 성방 탐색 3"],"summary":["",""]},"e7802d9c-dd87-4219-af9e-9d82d30ab9a7":{"title":["新芽山谷全掃","새싹 골짜기 전체 탐색"],"summary":["全掃","전체 탐색"]},"afe74c45-cacb-44c1-b8ea-4fbda6e904e0":{"title":["芽吹蝴蝶蛋起掃圖","새싹 골짜기 나비 키보 알부터 탐색"],"summary":["自用","개인용"]},"00023910-cca9-49c0-a855-c8f0d0a512c8":{"title":["新芽爱心孵蛋路线","새싹 골짜기 하트 모양 알 부화 경로"],"summary":["新芽山谷10个孵蛋,善用附近传送点","새싹 골짜기의 부화 지점 10곳을 도는 경로입니다. 인근 순간이동 지점을 활용하세요."]},"34ce14a1-f4fa-46b8-9689-4e0c7bedd41c":{"title":["我的宝箱","내 보물상자"],"summary":["只看宝箱","보물상자만 확인"]},"d22d3187-400c-4d1e-997e-a417d389aabc":{"title":["每日派派","일일 파파이 채집"],"summary":["",""]},"77501b72-a1bc-476c-8093-f8612381c733":{"title":["弗里斯自用","플리스 성방 개인용"],"summary":["",""]},"59ed1242-445d-4d22-ac65-078c01fcac96":{"title":["城邦星辉矿","성방 부서진 스타링크의 빛 채집"],"summary":["城邦星辉矿","성방 부서진 스타링크의 빛 채집"]},"ae4000cc-6b82-4b53-b7b6-6876931511bc":{"title":["元素微粒","원소 입자"],"summary":["",""]}});
  function publicWorkshopTranslation(id, field, raw) {
    const entry = Object.hasOwn(PUBLIC_WORKSHOP_KO, id) ? PUBLIC_WORKSHOP_KO[id] : null;
    const pair = entry && Object.hasOwn(entry, field) ? entry[field] : null;
    return pair && pair[0] === raw ? pair[1] : raw;
  }
  function publicWorkshopDisplay(route) {
    const id = String(route.id);
    const title = publicWorkshopTranslation(id, "title", route.title);
    const summary = publicWorkshopTranslation(id, "summary", route.summary);
    return { title, summary, translated: title !== route.title || summary !== route.summary,
      untranslated: /[\u3400-\u9fff]/u.test(String(title || "") + String(summary || "")) };
  }
  function routeDisplayName(routeId, sourceName, presetOrigin, areaId) {
    if (typeof routeId === "string" && routeId.startsWith("workshop_")) return publicWorkshopTranslation(routeId.slice(9), "title", sourceName);
    const daily = dailyRouteArea(routeId, sourceName, areaId);
    if (daily) return "기본 경로 · " + daily[1] + " · 일일 보물상자 후보";
    if (routeId === "route_1" && sourceName === "路线 1") return "경로 1";
    if (!generatedRouteId(routeId)) return sourceName;
    const normalized = normalizeRouteDots(sourceName);
    if (!Object.hasOwn(NORMALIZED_PRESETS_KO, normalized)) return sourceName;
    const label = NORMALIZED_PRESETS_KO[normalized];
    const expectedArea = normalized.startsWith("预设·弗利斯·") ? 101000 : normalized.startsWith("预设·新芽山谷·") ? 100000 : null;
    if (expectedArea !== null && areaId === expectedArea) return label;
    return presetOrigin && areaId == null ? label : sourceName;
  }
  function displayAlias(alias, original) {
    return typeof alias === "string" && alias.length > 0 ? alias : (typeof original === "string" ? original : "");
  }
  function areaDisplayName(area) {
    return area ? displayAlias(area.name_ko, area.name) : "";
  }
  function kiboDisplayName(card) {
    return displayAlias(card.name_ko, card.name);
  }
  function poiDisplaySpecies(poi) {
    return displayAlias(poi.display_species_ko, poi.display_species);
  }
  function poiDisplayName(poi) {
    return displayAlias(poi.name_ko, poi.name);
  }
  function poiDisplaySpeciesList(poi) {
    const raw = Array.isArray(poi.species) ? poi.species : [];
    const aliases = Array.isArray(poi.species_ko) && poi.species_ko.length === raw.length ? poi.species_ko : [];
    return raw.map((name, i) => displayAlias(aliases[i], name));
  }
  function collectCategoryDisplayName(raw) {
    return Object.prototype.hasOwnProperty.call(COLLECT_CATEGORY_KO, raw) ? COLLECT_CATEGORY_KO[raw] : raw;
  }
  function kiboNameMatchesQuery(card, query) {
    const term = query.normalize("NFC");
    return card.name.normalize("NFC").includes(term) || kiboDisplayName(card).normalize("NFC").includes(term);
  }
  // Display aliases only. Raw identifiers remain untouched in storage and requests.
  const ELEMENT_LABELS_KO = Object.freeze({"水":"물","火":"불","风":"바람","木":"나무","地":"땅","雷":"번개","冰":"얼음","光":"빛","暗":"어둠"});
  const WORKSHOP_TAGS_KO = Object.freeze({"每日宝箱":"일일 보물상자","闪光奇波":"반짝 키보","扫图":"지도 탐색","采集":"채집"});
  const ERROR_LABELS_KO = Object.freeze({"探索记录格式异常":"탐색 기록 형식이 올바르지 않습니다.","进度文件格式异常":"진행 기록 파일 형식이 올바르지 않습니다.","账号索引与存档不匹配":"프로필 목록과 저장 기록이 일치하지 않습니다.","存档损坏，已保留原文件，请从备份恢复":"저장 기록이 손상되었습니다. 원본은 보존했으니 백업에서 복원하세요.","版本号格式无效":"버전 번호 형식이 올바르지 않습니다.","账号名已存在":"이미 사용 중인 프로필 이름입니다.","找不到该账号":"프로필을 찾을 수 없습니다.","账号不存在或已是最后一个账号":"프로필이 없거나 마지막 프로필은 삭제할 수 없습니다.","不能覆盖程序正在使用的存档":"프로그램이 사용 중인 저장 기록은 덮어쓸 수 없습니다.","奇波物种筛选包含未知名称":"키보 필터에 알 수 없는 이름이 있습니다.","采集物筛选包含未知名称":"채집물 필터에 알 수 없는 이름이 있습니다.","无效的窗口句柄":"유효하지 않은 창 핸들입니다.","采集物显示模式必须为 points 或 zones":"채집물 표시 방식은 개별 지점 또는 밀집 구역이어야 합니다.","识别小图编码失败":"인식 이미지 인코딩에 실패했습니다.","日志服务尚未初始化":"로그 서비스가 초기화되지 않았습니다.","找不到位于地图边界内的检查点":"지도 경계 안의 경유 지점을 찾을 수 없습니다.","预设路线编号超出范围":"기본 경로 번호가 범위를 벗어났습니다.","预设路径编号超出范围":"기본 경로 구간 번호가 범위를 벗어났습니다.","显卡初始化超时":"GPU 초기화 시간 초과","快捷键须为组合键文本":"단축키는 키 조합으로 입력하세요.","请按 Ctrl、Alt、Shift 组合或单个字母、数字、功能键":"Ctrl, Alt, Shift 조합 또는 단일 문자·숫자·기능 키를 누르세요.","与地图操作键冲突，请换一个组合键":"지도 조작 키와 충돌합니다. 다른 키 조합을 선택하세요.","快捷键重复，请为每个操作选择不同的按键":"단축키가 중복되었습니다. 기능마다 다른 키를 선택하세요.","未知快捷键操作":"알 수 없는 단축키 동작입니다.","探测半径须为有效数字（30～120 米）":"탐색 반경은 유효한 숫자(30~120m)여야 합니다.","路线名须为 1–30 个字符，不能包含控制字符":"경로 이름은 1~30자이며 제어 문자를 포함할 수 없습니다.","路线编辑模块未启用":"경로 편집 기능이 꺼져 있습니다.","路线已更新，请重新操作":"경로가 변경되었습니다. 다시 시도하세요.","站点编号超出范围":"경유 지점 번호가 범위를 벗어났습니다.","检查点超出地图边界":"경유 지점이 지도 경계를 벗어났습니다.","吸附点超出地图边界":"스냅 지점이 지도 경계를 벗어났습니다.","路线至少需要两站才能反向":"경로 순서를 뒤집으려면 최소 2개 지점이 필요합니다.","当前站点无效":"현재 경유 지점이 올바르지 않습니다.","路线反向模块未启用":"경로 순서 뒤집기 기능이 꺼져 있습니다.","路线分段模块未启用":"경로 구간 나누기 기능이 꺼져 있습니다.","路线已更新，请重新选择分段":"경로가 변경되었습니다. 구간을 다시 선택하세요.","请先添加起点":"시작 지점을 먼저 추가하세요.","分段编号无效":"구간 번호가 올바르지 않습니다.","没有这个分段":"해당 구간이 없습니다.","工坊作者管理模块未启用":"창작마당 작성자 관리 기능이 꺼져 있습니다.","分页参数无效":"페이지 설정이 올바르지 않습니다.","请求内容格式无效":"요청 형식이 올바르지 않습니다.","请选择工坊提供的分类标签":"창작마당에서 제공하는 분류 태그를 선택하세요.","当前没有可用于替换的手绘路线（至少需要 2 站）":"교체에 사용할 직접 그린 경로가 없습니다(최소 2개 지점).","请先切换到自己绘制的路线后再替换站点":"직접 그린 경로로 전환한 뒤 지점을 교체하세요.","账号名需为 1 至 32 个可显示字符":"프로필 이름은 표시 가능한 문자 1~32자여야 합니다.","请选择有效的目标窗口":"유효한 대상 창을 선택하세요.","航道透明度须为有限数值":"경로 가이드선 투명도는 유효한 숫자여야 합니다.","档案包含重复字段":"프로필 파일에 중복 필드가 있습니다.","档案文件超过 32 MB":"프로필 파일이 32MB를 초과합니다.","不支持的档案格式或版本":"지원하지 않는 프로필 파일 형식 또는 버전입니다.","采集物显示模式无效":"채집물 표시 방식이 올바르지 않습니다.","旧版档案设置字段不完整":"이전 버전 프로필의 설정 필드가 누락되었습니다.","档案设置字段不完整":"프로필 설정 필드가 누락되었습니다.","档案设置类型有误":"프로필 설정 유형이 올바르지 않습니다.","档案包含未知图层":"프로필 파일에 알 수 없는 레이어가 있습니다.","每日宝箱日期有误":"일일 보물상자 날짜가 올바르지 않습니다.","探索记录格式有误":"탐색 기록 형식이 올바르지 않습니다.","完成记录有误":"완료 기록이 올바르지 않습니다.","未完成标记有误":"미완료 표시가 올바르지 않습니다.","撤销历史与进度不符":"취소 이력과 진행 기록이 일치하지 않습니다.","档案内容不完整或 JSON 已损坏":"프로필 파일의 내용이 누락되었거나 JSON이 손상되었습니다.","请从本地星图打开工坊":"로컬 StarAtlas에서 창작마당을 여세요.","请从本地星图操作":"로컬 StarAtlas에서 작업하세요.","账号已切换，请刷新后重试":"프로필이 전환되었습니다. 새로 고침 후 다시 시도하세요.","足迹图层或区域不可用":"이동 기록 레이어 또는 지역을 사용할 수 없습니다.","功能未启用":"기능이 꺼져 있습니다.","该路线模块未启用":"해당 경로 기능이 꺼져 있습니다.","路线保存失败，请检查本地存档目录":"경로 저장에 실패했습니다. 로컬 저장 폴더를 확인하세요.","请在当前路线所在地图添加分段":"현재 경로가 있는 지도에서 구간을 추가하세요.","路线标题":"경로 제목","署名昵称":"작성자 닉네임","简短说明":"간단한 설명","请移除网址、域名或短链":"URL, 도메인 또는 단축 링크를 제거하세요.","请移除联系方式、群号或交易引流信息":"연락처, 그룹 번호 또는 거래 유도 정보를 제거하세요.","含有不适合公开发布的词语":"공개하기에 부적절한 단어가 포함되어 있습니다.","工坊返回的数据不完整，请重试":"창작마당 응답 데이터가 불완전합니다. 다시 시도하세요.","工坊地址配置无效，请检查服务设置":"창작마당 주소 설정이 올바르지 않습니다. 서비스 설정을 확인하세요.","创意工坊已关闭，仍可离线使用星图":"창작마당이 꺼져 있습니다. 오프라인 지도는 계속 사용할 수 있습니다.","尚未配置工坊服务，可继续使用离线星图":"창작마당 서비스가 설정되지 않았습니다. 오프라인 지도는 계속 사용할 수 있습니다.","路线编号无效":"경로 번호가 올바르지 않습니다.","路线未通过工坊校验，请检查后重试":"창작마당에서 경로 검증에 실패했습니다. 확인 후 다시 시도하세요.","管理密钥无效":"관리 키가 올바르지 않습니다.","工坊拒绝了这次操作":"창작마당에서 이 작업을 거부했습니다.","这条路线已下架或不存在":"이 경로가 삭제되었거나 존재하지 않습니다.","今日上传次数已用完，请明天再来":"오늘 업로드 횟수를 모두 사용했습니다. 내일 다시 시도하세요.","暂时无法连接工坊，请稍后重试":"창작마당에 연결할 수 없습니다. 잠시 후 다시 시도하세요.","暂时连不上创意工坊，请检查网络后重试":"창작마당에 연결할 수 없습니다. 네트워크 확인 후 다시 시도하세요.","请选择有效的地图区域":"유효한 지도 지역을 선택하세요.","路线须包含 2～200 站":"경로에는 2~200개 지점이 필요합니다.","本地匿名编号不可用，请检查存档目录后重试":"로컬 익명 식별 번호를 사용할 수 없습니다. 저장 폴더를 확인한 후 다시 시도하세요.","筛选区域无效":"필터 지역이 올바르지 않습니다.","筛选条件或页码无效":"필터 조건 또는 페이지 번호가 올바르지 않습니다.","当前路线已更改，请重新打开上传浮层":"현재 경로가 변경되었습니다. 업로드 패널을 다시 여세요.","工坊路线内容或站点未通过校验":"창작마당 경로 내용 또는 지점 검증에 실패했습니다.","GPS 路线保存失败，请检查存档目录后重试":"GPS 경로 저장에 실패했습니다. 저장 폴더 확인 후 다시 시도하세요."});
  const ERROR_PATTERNS_KO = [["^设置值超出允许范围或类型不正确（(.+)）$","설정 값이 허용 범위를 벗어났거나 형식이 올바르지 않습니다 ($1)."],["^(路线标题|署名昵称|简短说明)须为 (\\d+)～(\\d+) 字$","$1은(는) $2~$3자여야 합니다."],["^(路线标题|署名昵称|简短说明)含有不可见字符$","$1에 보이지 않는 문자가 포함되어 있습니다."],["^第 (\\d+) 站与路线区域不一致$","$1번 지점이 경로 지역과 일치하지 않습니다."],["^第 (\\d+) 站缺少地图坐标$","$1번 지점에 지도 좌표가 없습니다."],["^第 (\\d+) 站超出地图边界或坐标无效$","$1번 지점이 지도 경계를 벗어났거나 좌표가 올바르지 않습니다."]].map(([pattern, replacement]) => [new RegExp(pattern), replacement]);
  function exactDisplayLabel(dict, raw) {
    return Object.prototype.hasOwnProperty.call(dict, raw) ? dict[raw] : raw;
  }
  function elementDisplayName(raw) { return exactDisplayLabel(ELEMENT_LABELS_KO, raw); }
  function workshopTagDisplayName(raw) { return exactDisplayLabel(WORKSHOP_TAGS_KO, raw); }
  function errorDisplayText(raw) {
    if (typeof raw !== "string") return "";
    const exact = exactDisplayLabel(ERROR_LABELS_KO, raw);
    if (exact !== raw) return exact;
    for (const [pattern, replacement] of ERROR_PATTERNS_KO) {
      if (pattern.test(raw)) {
        return raw.replace(pattern, replacement)
          .replace(/^(路线标题|署名昵称|简短说明)/, key => exactDisplayLabel(ERROR_LABELS_KO, key));
      }
    }
    return raw;
  }
  function collectDisplayName(card) { return displayAlias(card.name_ko, card.name); }
  const iconImages = {};
  const importedStrokes = new WeakMap();
  const byId = (id) => document.getElementById(id);
  const workshop = {
    pane: "filters", area: "all", tag: "all", page: 1, rules: null, access: "off",
    listRequest: 0, detailRequest: 0, searchTimer: 0, preview: null, previousView: null,
    cameraFrame: 0, loadingId: null, draft: null, quota: null, publishing: false,
  };

  function getMapImage(areaId, kind) {
    const key = `${areaId}_${kind}`;
    if (!mapImages[key]) {
      const img = new Image();
      img.src = `/assets/map/${areaId}/${kind}`;
      img.onload = () => requestRender();
      mapImages[key] = img;
    }
    return mapImages[key];
  }

  function getIconImage(iconRel, url = `/assets/icon/${iconRel}`) {
    if (!iconRel) return null;
    if (!iconImages[url]) {
      const img = new Image();
      img.onload = () => requestRender();
      img.src = url;
      iconImages[url] = img;
    }
    return iconImages[url];
  }

  let renderQueued = false;
  function requestRender() {
    if (!renderQueued) {
      renderQueued = true;
      requestAnimationFrame(() => {
        renderQueued = false;
        renderCanvas();
      });
    }
  }

  let stackedMap;
  function resizeCanvas() {
    const dpr = window.devicePixelRatio || 1;
    const w = window.innerWidth;
    const h = window.innerHeight;
    const stacked = w <= 740;
    const railMoved = stackedMap !== undefined && stackedMap !== stacked;
    stackedMap = stacked;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (workshop.preview) {
      framePreset(workshop.preview.stops.map(p => [p.x, p.y]), false, true);
    } else if (railMoved && state.viewMode === "atlas") {
      frameCurrentRouteOrArea();
    }
    requestRender();
  }

  window.addEventListener("resize", resizeCanvas);

  function frameCurrentRouteOrArea() {
    const gps = state.gps;
    if (gps?.area_id === state.currentAreaId && gps.waypoints?.length) {
      framePreset(gps.waypoints.map(p => [p.npx, p.npy]));
    } else {
      fitCurrentArea();
    }
  }

  function fitCurrentArea() {
    const area = state.areaMap[state.currentAreaId];
    if (!area) return;
    const w = window.innerWidth;
    const h = window.innerHeight;
    const stacked = w <= 740;
    const railOffset = stacked ? 16 : 336;
    const mapTop = stacked ? document.querySelector(".map-tools").getBoundingClientRect().bottom : 0;
    const mapBottom = stacked ? byId("controlRail").getBoundingClientRect().top : h;
    const availW = Math.max(1, w - railOffset - (stacked ? 16 : 32));
    const availH = Math.max(1, mapBottom - mapTop - 48);

    let minX = 0, minY = 0, maxX = area.width, maxY = area.height;
    if (area.boundary_z7 && area.boundary_z7.length > 4) {
      const xs = area.boundary_z7.map(p => (area.area_id === 200000 ? p[0] - 3072 : p[0]));
      const ys = area.boundary_z7.map(p => (area.area_id === 200000 ? p[1] - 3072 : p[1]));
      minX = Math.max(0, Math.min(...xs) - 220);
      maxX = Math.min(area.width, Math.max(...xs) + 220);
      minY = Math.max(0, Math.min(...ys) - 220);
      maxY = Math.min(area.height, Math.max(...ys) + 220);
    }
    const spanW = Math.max(400, maxX - minX);
    const spanH = Math.max(400, maxY - minY);
    const z = Math.min(availW / spanW, availH / spanH);
    state.camZoom = z;
    const cx = (minX + maxX) * 0.5;
    const cy = (minY + maxY) * 0.5;
    const screenCenterX = railOffset + availW * 0.5;
    const screenCenterY = (mapTop + mapBottom) * 0.5;
    state.camLeft = cx - screenCenterX / z;
    state.camTop = cy - screenCenterY / z;
    closePoiCard();
    requestRender();
  }

  function focusRealisticBigMapZoom() {
    const area = state.areaMap[state.currentAreaId];
    if (!area) return;
    state.camZoom = 0.88;
    const cx = area.area_id === 200000 ? 1024 : 3150;
    const cy = area.area_id === 200000 ? 1024 : 3850;
    state.camLeft = cx - (316 + (window.innerWidth - 316) * 0.5) / state.camZoom;
    state.camTop = cy - (window.innerHeight * 0.5) / state.camZoom;
    requestRender();
  }

  function nativeToScreen(npx, npy) {
    return [
      (npx - state.camLeft) * state.camZoom,
      (npy - state.camTop) * state.camZoom,
    ];
  }

  function screenToNative(sx, sy) {
    return [
      state.camLeft + sx / state.camZoom,
      state.camTop + sy / state.camZoom,
    ];
  }

  function framePreset(points, onlyIfStartOutside = false, workshopPreview = false) {
    if (!points.length) return;
    const rail = byId("controlRail").getBoundingClientRect();
    const stacked = window.innerWidth <= 740;
    const margin = workshopPreview ? Math.max(30, (innerWidth - (stacked ? 0 : rail.right)) * .10) : 24;
    const left = (stacked ? 0 : rail.right) + margin;
    const top = workshopPreview ? byId("wsPreviewBar").getBoundingClientRect().bottom + 34 :
      Math.max(74, document.querySelector(".map-notices").getBoundingClientRect().bottom + 16);
    const right = window.innerWidth - margin;
    const bottom = (stacked ? rail.top : window.innerHeight) - (workshopPreview ? 42 : 24);
    if (right <= left || bottom <= top) return;
    const [sx, sy] = nativeToScreen(...points[0]);
    if (onlyIfStartOutside && sx >= left && sx <= right && sy >= top && sy <= bottom) return;
    let [x0, y0] = points[0], x1 = x0, y1 = y0;
    for (const [x, y] of points) {
      x0 = Math.min(x0, x); x1 = Math.max(x1, x);
      y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    }
    if (state.showDetectRange && (workshopPreview || !onlyIfStartOutside)) {
      const radius = state.detectRadiusM * state.areaMap[state.currentAreaId].scale_px_per_m;
      x0 -= radius; x1 += radius; y0 -= radius; y1 += radius;
    }
    state.viewMode = "atlas";
    syncModeButtons();
    let zoom = Math.min(2, (right - left) / Math.max(1, x1 - x0), (bottom - top) / Math.max(1, y1 - y0));
    let firstY = (top + bottom - (y1 - y0) * zoom) / 2;
    if (workshopPreview && !stacked && !byId("uploadForm").hidden) {
      const form = byId("uploadForm").getBoundingClientRect();
      // Keep the numbered stops above the form only where their X overlaps it.
      // A diagonal line can still use the full map, including its lower left.
      for (let step = 0; step < 30; step++) {
        firstY = (top + bottom - (y1 - y0) * zoom) / 2;
        for (const [x, y] of points) {
          const sx = (left + right) / 2 + (x - (x0 + x1) / 2) * zoom;
          if (sx >= form.left - 20 && sx <= form.right + 20) {
            firstY = Math.min(firstY, form.top - 20 - (y - y0) * zoom);
          }
        }
        if (firstY >= top || step === 29) break;
        zoom *= .92;
      }
    }
    const tx = (x0 + x1) / 2 - (left + right) / (2 * zoom);
    const ty = y0 - Math.max(top, firstY) / zoom;
    closePoiCard();
    cancelAnimationFrame(workshop.cameraFrame);
    const start = performance.now(), z0 = state.camZoom, l0 = state.camLeft, t0 = state.camTop;
    function move(t) {
      const f = 1 - (1 - Math.min(1, (t - start) / 260)) ** 3;
      state.camZoom = z0 + (zoom - z0) * f;
      state.camLeft = l0 + (tx - l0) * f;
      state.camTop = t0 + (ty - t0) * f;
      requestRender();
      if (f < 1) workshop.cameraFrame = requestAnimationFrame(move);
    }
    if (workshopPreview && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      workshop.cameraFrame = requestAnimationFrame(move);
    } else {
      move(start + 260);
    }
  }

  function drawWorkshopPreview(points) {
    ctx.save();
    ctx.lineCap = ctx.lineJoin = "round";
    ctx.beginPath();
    for (const [i, [x, y]] of points.entries()) {
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "#123e40"; ctx.lineWidth = 7; ctx.stroke();
    ctx.shadowColor = "#33E8C4"; ctx.shadowBlur = 7;
    ctx.strokeStyle = "#67ffe3"; ctx.lineWidth = 3; ctx.stroke();
    ctx.shadowBlur = 0;
    ctx.textBaseline = "middle"; ctx.textAlign = "center";
    ctx.font = "700 12px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
    points.forEach(([x, y], i) => {
      const end = i === 0 || i === points.length - 1;
      ctx.beginPath(); ctx.arc(x, y, end || i >= 99 ? 12 : 10, 0, Math.PI * 2);
      ctx.fillStyle = end ? "#56f2cf" : "#123239"; ctx.fill();
      ctx.strokeStyle = end ? "#102c30" : "#80ffe3"; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = end ? "#092b27" : "#effffc";
      ctx.fillText(String(i + 1), x, y + .5);
    });
    ctx.restore();
  }

  function initDetectRange(boot) {
    const key = "atlasMinimapDetectRange";
    const toggles = document.querySelectorAll(".detect-toggle");
    let radiusCtrl = null;
    try { state.showDetectRange = localStorage.getItem(key) !== "off"; } catch { /* Use the session default. */ }
    const sync = () => {
      for (const button of toggles) button.setAttribute("aria-pressed", String(state.showDetectRange));
      if (radiusCtrl) radiusCtrl.syncVisibility();
      requestRender();
    };
    for (const button of toggles) {
      button.title = `미니맵 탐색 반경 ${state.detectRadiusM}m · 경로 전체 폭 ${2 * state.laneHalfWidthM}m`;
      button.onclick = () => {
        state.showDetectRange = !state.showDetectRange;
        try { localStorage.setItem(key, state.showDetectRange ? "on" : "off"); } catch { /* Session still works. */ }
        sync();
      };
    }
    if (window.XingtuDetectRadiusModule) {
      radiusCtrl = window.XingtuDetectRadiusModule.mount({
        boot,
        state,
        toggles,
        onChange: () => requestRender(),
      });
    }
    sync();
  }

  function sweepPath(points) {
    if (points.length < 2) return null;
    const path = new Path2D();
    const first = points[0];
    path.moveTo(...first);
    let hasLength = false;
    for (let i = 1; i < points.length; i++) {
      path.lineTo(...points[i]);
      if (points[i][0] !== first[0] || points[i][1] !== first[1]) hasLength = true;
    }
    return hasLength ? path : null;
  }

  function paintSweep(layer, path, point, radius) {
    if (path) {
      layer.lineWidth = 2 * radius;
      layer.stroke(path);
    } else {
      // A single station or a route consisting entirely of coincident stops.
      layer.beginPath();
      layer.arc(...point, radius, 0, 2 * Math.PI);
      layer.fill();
    }
  }

  let detectLayer;
  function compositeDetectLayer(opacity) {
    ctx.save();
    ctx.resetTransform();
    ctx.globalAlpha = opacity;
    ctx.drawImage(detectLayer.canvas, 0, 0);
    ctx.restore();
  }

  function drawDetectRange(area, points, cursor, segments, splitPending) {
    if (!state.showDetectRange || (!points.length && !cursor)) return;
    const pxPerMeter = area.scale_px_per_m * state.camZoom;
    const radius = state.detectRadiusM * pxPerMeter;
    if (!(radius > 0)) return;
    if (!detectLayer) detectLayer = document.createElement("canvas").getContext("2d");
    const layer = detectLayer;
    if (layer.canvas.width !== canvas.width) layer.canvas.width = canvas.width;
    if (layer.canvas.height !== canvas.height) layer.canvas.height = canvas.height;
    layer.setTransform(ctx.getTransform());
    layer.clearRect(0, 0, innerWidth + 1, innerHeight + 1);
    layer.save();
    layer.lineCap = layer.lineJoin = "round";
    layer.fillStyle = layer.strokeStyle = "#33e8c4";
    // Composite all runs together. No forecast, coverage or dashed lane may
    // cross a teleport, even when either adjacent run has only one station.
    let path = null;
    const dots = [];
    if (segments?.length > 1) {
      for (const { start_index, count } of segments) {
        const run = sweepPath(points.slice(start_index, start_index + count));
        if (run) {
          if (!path) path = new Path2D();
          path.addPath(run);
        } else {
          dots.push(points[start_index]);
        }
      }
    } else {
      path = sweepPath(points);
      if (!path && points.length) dots.push(points[0]);
    }
    const paintRoute = r => {
      if (path) paintSweep(layer, path, points[0], r);
      for (const point of dots) paintSweep(layer, null, point, r);
    };
    if (cursor) {
      const forecast = points.length && !splitPending ? sweepPath([points[points.length - 1], cursor]) : null;
      layer.globalAlpha = (forecast ? .28 : .08) / .48;
      paintSweep(layer, forecast, cursor, radius);
      if (forecast) {
        layer.globalCompositeOperation = "destination-out";
        layer.globalAlpha = 1 - .08 / .28;
        paintSweep(layer, forecast, cursor, radius - Math.min(1, radius / 3));
      }
    }
    if (points.length) {
      // The opaque route replaces the forecast wherever they overlap.
      layer.globalCompositeOperation = "source-over";
      layer.globalAlpha = 1;
      paintRoute(radius);
      // Punch the whole interior once. Only the outside edge of the union survives at full opacity.
      layer.globalCompositeOperation = "destination-out";
      layer.globalAlpha = 1 - .15 / .48;
      paintRoute(radius - Math.min(1.5, radius / 3));
    }
    layer.restore();
    compositeDetectLayer(.48);

    const halfLane = state.laneHalfWidthM * pxPerMeter;
    if (path && halfLane >= 14) {
      // Cut a thin dashed rim from the union of the 40 m lane on the same backing store.
      layer.clearRect(0, 0, innerWidth + 1, innerHeight + 1);
      layer.save();
      layer.strokeStyle = "#b2ffed";
      layer.lineJoin = "round";
      layer.setLineDash([5, 8]);
      layer.lineWidth = 2 * halfLane;
      layer.stroke(path);
      layer.setLineDash([]);
      layer.lineCap = "round";
      layer.globalCompositeOperation = "destination-out";
      layer.lineWidth -= 2;
      layer.stroke(path);
      layer.restore();
      compositeDetectLayer(.25);
    }
    if (cursor) drawDetectCursor(cursor, radius);
  }

  function drawDetectCursor([x, y], radius) {
    ctx.save();
    ctx.strokeStyle = "rgba(184, 255, 235, .9)";
    ctx.lineWidth = 1.4;
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.moveTo(x - 4, y); ctx.lineTo(x + 4, y);
    ctx.moveTo(x, y - 4); ctx.lineTo(x, y + 4);
    ctx.stroke();

    const label = `≈${Math.round(state.detectRadiusM / 5) * 5}m`;
    ctx.font = "600 12px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
    const width = Math.ceil(ctx.measureText(label).width) + 12;
    const diagonal = radius * Math.SQRT1_2;
    const edgeX = x + (x + diagonal + width / 2 < innerWidth ? diagonal : -diagonal);
    const edgeY = y + (y - diagonal > 20 ? -diagonal : diagonal);
    const lx = Math.max(2, Math.min(innerWidth - width - 2, edgeX - width / 2));
    const ly = Math.max(2, Math.min(innerHeight - 20, edgeY - 9));
    ctx.fillStyle = "rgba(12, 42, 39, .91)";
    ctx.beginPath(); ctx.roundRect(lx, ly, width, 18, 9); ctx.fill();
    ctx.fillStyle = "#c3ffec";
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(label, lx + width / 2, ly + 9);
    ctx.restore();
  }

  function drawPresetPreview() {
    const strokes = state.previewRoute.strokes;
    // Paint the focused path last so crossings never bury its glow or start badge.
    const indices = strokes.map((_, i) => i).filter(i => i !== state.hoverStroke);
    if (state.hoverStroke !== null) indices.push(state.hoverStroke);
    for (const i of indices) {
      const stroke = strokes[i];
      if (!stroke.points_native.length) continue;
      const focused = i === state.hoverStroke;
      const activeStart = state.gps?.waypoints[0]?.uid;
      const selected = activeStart && importedStrokes.get(stroke) === activeStart;
      const color = stroke.color || "#E5B85C";
      const [sx, sy] = nativeToScreen(...stroke.points_native[0]);
      ctx.save();
      ctx.globalAlpha = state.hoverStroke === null || focused ? 1 : 0.24;
      ctx.lineJoin = ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      for (const p of stroke.points_native.slice(1)) ctx.lineTo(...nativeToScreen(...p));
      ctx.strokeStyle = "#111b25";
      ctx.lineWidth = focused ? 8 : 5;
      ctx.stroke();
      ctx.strokeStyle = color;
      ctx.lineWidth = focused ? 4.8 : selected ? 3.8 : 2.8;
      if (focused) { ctx.shadowColor = color; ctx.shadowBlur = 10; }
      ctx.stroke();
      ctx.shadowBlur = 0;
      if (selected) {
        ctx.beginPath();
        ctx.arc(sx, sy, 15, 0, 2 * Math.PI);
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.arc(sx, sy, focused ? 13 : 11, 0, 2 * Math.PI);
      ctx.fillStyle = "#101e2b";
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.4;
      ctx.stroke();
      ctx.font = "bold 12px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#fff";
      ctx.fillText(displayAlias(stroke.label_ko, stroke.label) || String(i + 1), sx, sy + 0.5);
      ctx.restore();
    }
  }

  function drawHaloText(text, x, y, fillColor) {
    ctx.save();
    ctx.font = "600 12px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(7, 12, 18, 0.92)";
    ctx.lineWidth = 3.2;
    ctx.strokeText(text, x, y);
    ctx.fillStyle = fillColor;
    ctx.fillText(text, x, y);
    ctx.restore();
  }

  function drawHabitats(items, occupiedBoxes, w, h) {
    if (!items.length) return;
    const cells = new Set();
    const gridX = state.camLeft * state.camZoom, gridY = state.camTop * state.camZoom;
    function claim(left, top, right, bottom, force = false) {
      const x0 = Math.floor((left + gridX) / 8), x1 = Math.floor((right + gridX) / 8);
      const y0 = Math.floor((top + gridY) / 8), y1 = Math.floor((bottom + gridY) / 8);
      if (!force) {
        for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
          if (cells.has(y * 65536 + x)) return false;
        }
      }
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) cells.add(y * 65536 + x);
      return true;
    }
    for (const box of occupiedBoxes) claim(...box, true);
    for (const element of mapChrome) {
      if (element.hidden) continue;
      const rect = element.getBoundingClientRect();
      if (rect.width && rect.height) claim(rect.left, rect.top, rect.right, rect.bottom, true);
    }
    const rail = byId("controlRail").getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const align = value => Math.round(value * dpr) / dpr;
    const plans = [];
    ctx.save();
    ctx.font = "600 12px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
    for (const {poi, sx, sy, r, hovered} of items) {
      if (sx < 0 || sx > w || sy < 0 || sy > h) continue;
      if (sx >= rail.left && sx <= rail.right && sy >= rail.top && sy <= rail.bottom) continue;
      const half = Math.max(r, Math.ceil(ctx.measureText(poiDisplaySpecies(poi)).width / 2) + 3);
      // Keep a sprite and its caption together. A fine leader retains the precise habitat coordinate.
      let x = sx, y = sy;
      const minX = sx > rail.right ? rail.right : 0;
      const tryPlace = (dx, dy) => {
        const cx = Math.max(minX + half, Math.min(w - half, sx + dx));
        const cy = Math.max(r, Math.min(h - r - 18, sy + dy));
        if (Math.hypot(cx - sx, cy - sy) > 72) return false;
        if (!claim(cx - half, cy - r, cx + half, cy + r + 17)) return false;
        x = cx; y = cy;
        return true;
      };
      let placed = tryPlace(0, 0);
      for (let ring = 1; !placed && ring <= Math.min(8, Math.ceil(72 / Math.max(1, Math.min(half + 3, r + 9)))); ring++) {
        const dx = ring * (half + 3), dy = ring * (r + 9);
        placed = tryPlace(dx, 0) || tryPlace(-dx, 0) || tryPlace(0, dy) || tryPlace(0, -dy)
          || tryPlace(dx, dy) || tryPlace(-dx, dy) || tryPlace(dx, -dy) || tryPlace(-dx, -dy);
      }
      if (Math.hypot(x - sx, y - sy) > 2) {
        ctx.beginPath();
        ctx.moveTo(sx, sy); ctx.lineTo(x, y);
        ctx.strokeStyle = "rgba(16, 38, 39, .44)";
        ctx.lineWidth = 2.6; ctx.stroke();
        ctx.strokeStyle = "rgba(173, 227, 207, .55)"; ctx.lineWidth = 1.1; ctx.stroke();
        ctx.beginPath(); ctx.arc(sx, sy, 2.8, 0, 2 * Math.PI);
        ctx.fillStyle = "rgba(16, 38, 39, .88)"; ctx.fill();
        ctx.beginPath(); ctx.arc(sx, sy, 2.0, 0, 2 * Math.PI);
        ctx.fillStyle = "#c8f3e1"; ctx.fill();
      }
      habitatHits.set(poi.id, {x, y, r, half});
      plans.push({poi, x, y, r, hovered});
    }
    for (const {poi, x, y, r, hovered} of plans) {
      ctx.globalAlpha = state.previewRoute && !hovered ? .5 : poi.status === "done" && !hovered ? .62 : 1;
      ctx.beginPath();
      ctx.ellipse(x, y + r - 1, r * .76, Math.max(2, r * .22), 0, 0, Math.PI * 2);
      ctx.fillStyle = hovered ? "rgba(26, 78, 66, .75)" : "rgba(10, 25, 29, .42)";
      ctx.fill();
      const img = getIconImage(poi.icon, poi.icon_url);
      if (img.complete && img.naturalWidth) {
        const ratio = 2 * r / Math.max(img.naturalWidth, img.naturalHeight);
        const iw = align(img.naturalWidth * ratio), ih = align(img.naturalHeight * ratio);
        ctx.save();
        ctx.imageSmoothingEnabled = !poi.pixel_file;
        ctx.drawImage(img, align(x - iw / 2), align(y + r - ih), iw, ih);
        ctx.restore();
      }
      if (poi.status === "done") {
        ctx.beginPath(); ctx.arc(x + r * .7, y + r * .75, 3, 0, Math.PI * 2);
        ctx.fillStyle = "#68e5b5"; ctx.fill();
      }
      ctx.globalAlpha = state.previewRoute && !hovered ? .75 : 1;
      drawHaloText(poiDisplaySpecies(poi), align(x), align(y + r + 9), hovered ? "#c5ffe9" : "#f3faf6");
    }
    ctx.restore();
  }

  function convexHull2D(pts) {
    if (pts.length <= 2) return pts.slice();
    const sorted = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lower = [];
    for (const p of sorted) {
      while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
      lower.push(p);
    }
    const upper = [];
    for (let i = sorted.length - 1; i >= 0; i--) {
      const p = sorted[i];
      while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
      upper.push(p);
    }
    upper.pop();
    lower.pop();
    return lower.concat(upper);
  }

  function getCollectZones() {
    const key = `${state.currentAreaId}:${state.knownVersion}:${state.pois.length}`;
    if (collect.zoneKey === key) return collect.zones;
    const byName = new Map();
    for (const p of state.pois) {
      if (!p.collect_file) continue;
      let list = byName.get(p.name);
      if (!list) {
        list = [];
        byName.set(p.name, list);
      }
      list.push(p);
    }
    const zones = [];
    const maxSq = 60 * 60;
    for (const [name, items] of byName.entries()) {
      const n = items.length;
      const visited = new Uint8Array(n);
      for (let i = 0; i < n; i++) {
        if (visited[i]) continue;
        visited[i] = 1;
        const stack = [i];
        const comp = [];
        while (stack.length) {
          const u = stack.pop();
          const pu = items[u];
          comp.push(pu);
          for (let v = 0; v < n; v++) {
            if (!visited[v]) {
              const dx = pu.wx - items[v].wx;
              const dz = pu.wz - items[v].wz;
              if (dx * dx + dz * dz <= maxSq) {
                visited[v] = 1;
                stack.push(v);
              }
            }
          }
        }
        let sumX = 0, sumY = 0, doneCount = 0;
        for (const p of comp) {
          sumX += p.npx;
          sumY += p.npy;
          if (p.status === "done") doneCount++;
        }
        const cx = sumX / comp.length;
        const cy = sumY / comp.length;
        let maxR = 0;
        for (const p of comp) {
          const d = Math.hypot(p.npx - cx, p.npy - cy);
          if (d > maxR) maxR = d;
        }
        const hull = comp.length >= 3 ? convexHull2D(comp.map((p) => [p.npx, p.npy])) : [];
        zones.push({
          name,
          name_ko: comp[0].name_ko,
          cat: comp[0].collect_cat || "其他",
          icon: comp[0].icon,
          icon_url: comp[0].icon_url,
          count: comp.length,
          doneCount,
          cx,
          cy,
          maxR,
          hull,
          members: comp,
        });
      }
    }
    collect.zoneKey = key;
    collect.zones = zones;
    return zones;
  }

  function traceSmoothZonePath(screenPts, cx, cy, padPx) {
    const expanded = screenPts.map(([px, py]) => {
      const dx = px - cx;
      const dy = py - cy;
      const len = Math.hypot(dx, dy) || 1;
      return [px + (dx / len) * padPx, py + (dy / len) * padPx];
    });
    const m = expanded.length;
    ctx.beginPath();
    if (m < 3) return false;
    const mid = (a, b) => [(a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5];
    const start = mid(expanded[m - 1], expanded[0]);
    ctx.moveTo(start[0], start[1]);
    for (let i = 0; i < m; i++) {
      const curr = expanded[i];
      const next = expanded[(i + 1) % m];
      const mp = mid(curr, next);
      ctx.quadraticCurveTo(curr[0], curr[1], mp[0], mp[1]);
    }
    ctx.closePath();
    return true;
  }

  function drawCollectZones(w, h) {
    collectZoneHits.length = 0;
    const zones = getCollectZones();
    if (!zones.length) return;
    const zoom = state.camZoom;
    const detailIndividuals = zoom >= 0.72;
    const dim = state.previewRoute ? 0.45 : 1;
    // Pass 1: organic ecological zone envelopes + subtle member anchors
    for (const z of zones) {
      if (z.count < 2) continue;
      const [scx, scy] = nativeToScreen(z.cx, z.cy);
      const sr = z.maxR * zoom;
      if (scx + sr + 60 < 0 || scy + sr + 60 < 0 || scx - sr - 60 > w || scy - sr - 60 > h) continue;
      const [cr, cg, cb] = COLLECT_ZONE_COLORS[z.cat] || [136, 196, 120];
      const allDone = z.doneCount >= z.count;
      ctx.save();
      ctx.globalAlpha = (allDone ? 0.35 : 1) * dim;
      if (z.hull.length >= 3) {
        const sHull = z.hull.map(([nx, ny]) => nativeToScreen(nx, ny));
        const padPx = Math.max(14, Math.min(26, 10 + zoom * 16));
        traceSmoothZonePath(sHull, scx, scy, padPx);
      } else {
        const rDraw = Math.max(18, sr + 14);
        ctx.beginPath();
        ctx.arc(scx, scy, rDraw, 0, Math.PI * 2);
      }
      ctx.fillStyle = `rgba(${cr}, ${cg}, ${cb}, ${detailIndividuals ? 0.13 : 0.22})`;
      ctx.fill();
      ctx.setLineDash([5, 4]);
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, ${detailIndividuals ? 0.58 : 0.78})`;
      ctx.stroke();
      ctx.setLineDash([]);

      if (!detailIndividuals) {
        for (const m of z.members) {
          const [mx, my] = nativeToScreen(m.npx, m.npy);
          ctx.beginPath();
          ctx.arc(mx, my, 2.3, 0, Math.PI * 2);
          ctx.fillStyle = m.status === "done"
            ? "rgba(60, 200, 150, 0.55)"
            : `rgba(${cr}, ${cg}, ${cb}, 0.85)`;
          ctx.fill();
        }
      }
      ctx.restore();
    }
    // Pass 2: crisp center icon medallion + '名称 ×N' pill (hide center badge when zoomed into individual pins)
    if (detailIndividuals) return;
    for (const z of zones) {
      if (z.count < 2) continue;
      const [scx, scy] = nativeToScreen(z.cx, z.cy);
      if (scx < -40 || scy < -40 || scx > w + 40 || scy > h + 40) continue;
      const [cr, cg, cb] = COLLECT_ZONE_COLORS[z.cat] || [136, 196, 120];
      const allDone = z.doneCount >= z.count;
      const medR = z.count >= 8 ? 16 : 14;
      ctx.save();
      ctx.globalAlpha = (allDone ? 0.45 : 1) * dim;
      ctx.beginPath();
      ctx.arc(scx, scy, medR, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(10, 24, 28, 0.88)";
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, 0.92)`;
      ctx.stroke();
      const img = getIconImage(z.icon, z.icon_url);
      if (img && img.complete && img.naturalWidth > 0) {
        const dr = medR * 1.65;
        ctx.imageSmoothingEnabled = true;
        ctx.drawImage(img, scx - dr * 0.5, scy - dr * 0.5, dr, dr);
      }
      const remain = z.count - z.doneCount;
      if (z.count >= 3 || zoom >= 0.48) {
        const zoneLabel = collectDisplayName(z);
        const tag = z.doneCount > 0 ? `${zoneLabel} ${remain}/${z.count}` : `${zoneLabel} ×${z.count}`;
        ctx.font = "600 11.5px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
        drawHaloText(tag, scx, scy + medR + 11, "#f3faf6");
      } else {
        const bx = scx + medR * 0.72, by = scy - medR * 0.72;
        ctx.beginPath();
        ctx.arc(bx, by, 7.5, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(10, 24, 28, 0.92)";
        ctx.fill();
        ctx.lineWidth = 1.2;
        ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, 0.92)`;
        ctx.stroke();
        ctx.font = "700 9.5px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
        ctx.fillStyle = "#f3faf6";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(String(z.count), bx, by + 0.5);
      }
      ctx.restore();
      collectZoneHits.push({ zone: z, x: scx, y: scy, r: medR + 8 });
    }
  }

  // ---------------------------------------------------------------------------
  // Canvas Rendering (Authentic Azur Promilia Native Medallions & Halo Text)
  // ---------------------------------------------------------------------------
  function renderCanvas() {
    habitatHits.clear();
    collectZoneHits.length = 0;
    const w = window.innerWidth;
    const h = window.innerHeight;
    ctx.clearRect(0, 0, w, h);

    const area = state.areaMap[state.currentAreaId];
    if (!area) return;

    if (
      state.viewMode === "overlay" &&
      state.vision &&
      state.vision.big_map_view &&
      state.vision.big_map_view.area_id === area.area_id
    ) {
      const bv = state.vision.big_map_view;
      const vpW = (state.vision.viewport_rect && state.vision.viewport_rect[2]) || 1920;
      const ratio = w / vpW;
      state.camZoom = (1.0 / bv.scale) * ratio;
      state.camLeft = bv.left;
      state.camTop = bv.top;
    }

    const [x0, y0] = nativeToScreen(0, 0);
    const drawW = area.width * state.camZoom;
    const drawH = area.height * state.camZoom;

    // 1. Progressive full-color map canvas (instant 1024px color thumb -> seamless 4096px HD upgrade, never blank!)
    const thumbImg = area.has_hd ? getMapImage(area.area_id, "thumb") : null;
    const nativeImg = getMapImage(area.area_id, "native");
    const hdImg = area.has_hd ? getMapImage(area.area_id, "hd") : null;
    if (hdImg && hdImg.complete && hdImg.naturalWidth > 0) {
      if (area.area_id === 200000) {
        ctx.drawImage(hdImg, 1536, 1536, 1024, 1024, x0, y0, drawW, drawH);
      } else {
        ctx.drawImage(hdImg, x0, y0, drawW, drawH);
      }
    } else if (thumbImg && thumbImg.complete && thumbImg.naturalWidth > 0) {
      if (area.area_id === 200000) {
        ctx.drawImage(thumbImg, 384, 384, 256, 256, x0, y0, drawW, drawH);
      } else {
        ctx.drawImage(thumbImg, x0, y0, drawW, drawH);
      }
    } else if (nativeImg && nativeImg.complete && nativeImg.naturalWidth > 0) {
      ctx.drawImage(nativeImg, x0, y0, drawW, drawH);
    }

    // Soft edge vignette feathering into #0B1218
    const feather = Math.max(24, Math.min(96, Math.min(drawW, drawH) * 0.07));
    ctx.save();
    let grad = ctx.createLinearGradient(0, y0, 0, y0 + feather);
    grad.addColorStop(0, "#0B1218");
    grad.addColorStop(1, "rgba(11, 18, 24, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(x0 - 2, y0 - 2, drawW + 4, feather + 2);

    grad = ctx.createLinearGradient(0, y0 + drawH - feather, 0, y0 + drawH);
    grad.addColorStop(0, "rgba(11, 18, 24, 0)");
    grad.addColorStop(1, "#0B1218");
    ctx.fillStyle = grad;
    ctx.fillRect(x0 - 2, y0 + drawH - feather, drawW + 4, feather + 2);

    grad = ctx.createLinearGradient(x0, 0, x0 + feather, 0);
    grad.addColorStop(0, "#0B1218");
    grad.addColorStop(1, "rgba(11, 18, 24, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(x0 - 2, y0 - 2, feather + 2, drawH + 4);

    grad = ctx.createLinearGradient(x0 + drawW - feather, 0, x0 + drawW, 0);
    grad.addColorStop(0, "rgba(11, 18, 24, 0)");
    grad.addColorStop(1, "#0B1218");
    ctx.fillStyle = grad;
    ctx.fillRect(x0 + drawW - feather, y0 - 2, feather + 2, drawH + 4);
    ctx.restore();

    const preview = workshop.preview?.area_id === area.area_id ? workshop.preview : null;
    const sweep = !preview && state.featureModules?.sweep_footprint && state.filters.sweep_footprint_enabled
      && footprint?.area === area.area_id && footprint.revision === state.profileRevision ? footprint : null;
    if (sweep) {
      ctx.save();
      ctx.globalAlpha = .21;
      ctx.drawImage(sweep.mask, x0, y0, drawW, drawH);
      ctx.restore();
    }
    const waypoints = state.gps?.area_id === area.area_id && Array.isArray(state.gps.waypoints) && (!state.gps.completed || state.gpsDrawMode) ? state.gps.waypoints : [];
    const routePoints = preview ? preview.stops.map(p => nativeToScreen(p.x, p.y)) :
      waypoints.map(p => nativeToScreen(p.npx, p.npy));
    const drag = state.dragWaypoint;
    if (!preview && drag && drag.version === state.knownGpsVersion && waypoints[drag.index]) {
      routePoints[drag.index] = drag.screen;
    }
    if (preview) {
      ctx.fillStyle = "rgba(5, 23, 27, .33)";
      ctx.fillRect(0, 0, w, h);
    }
    const showCursor = !preview && state.gpsDrawMode && !(state.dragging && state.dragMoved);
    const splitEnabled = !preview && waypoints.length && state.featureModules.route_segments;
    const segments = splitEnabled && state.gps.segments;
    drawDetectRange(area, routePoints, showCursor ? state.drawCursor : null, segments,
      splitEnabled && state.gps.segment_break_pending);

    // 2. Subregion outlines
    const subregionLabels = [];
    if (!preview && area.subregions && state.viewMode === "atlas") {
      ctx.save();
      ctx.lineWidth = 1.2;
      ctx.strokeStyle = "rgba(220, 236, 248, 0.22)";
      ctx.setLineDash([5, 5]);
      for (const sr of area.subregions) {
        const pts = sr.outline_z7;
        if (!pts || pts.length < 3) continue;
        ctx.beginPath();
        let sumX = 0, sumY = 0;
        pts.forEach((pt, idx) => {
          const nx = area.area_id === 200000 ? pt[0] - 3072 : pt[0];
          const ny = area.area_id === 200000 ? pt[1] - 3072 : pt[1];
          const [sx, sy] = nativeToScreen(nx, ny);
          sumX += sx;
          sumY += sy;
          if (idx === 0) ctx.moveTo(sx, sy);
          else ctx.lineTo(sx, sy);
        });
        ctx.closePath();
        ctx.stroke();
        if (state.camZoom < 0.65 && sr.name) {
          subregionLabels.push({ name: displayAlias(sr.name_ko, sr.name), cx: sumX / pts.length, cy: sumY / pts.length });
        }
      }
      ctx.restore();
    }

    // 3. Equidistant arc-length routes
    if (!preview && !state.previewRoute && state.filters.show_routes && area.routes) {
      const arrowStep = 76;
      for (const rt of area.routes) {
        for (const st of rt.strokes || []) {
          const pts = st.points_native || [];
          if (pts.length < 2) continue;
          ctx.save();
          ctx.lineJoin = "round";
          ctx.lineCap = "round";
          ctx.strokeStyle = "rgba(8, 14, 20, 0.72)";
          ctx.lineWidth = 4.6;
          ctx.beginPath();
          const arrows = [];
          let acc = arrowStep * 0.45;
          for (let i = 0; i < pts.length; i++) {
            const [sx, sy] = nativeToScreen(pts[i][0], pts[i][1]);
            if (i === 0) {
              ctx.moveTo(sx, sy);
            } else {
              ctx.lineTo(sx, sy);
              const [px, py] = nativeToScreen(pts[i - 1][0], pts[i - 1][1]);
              const seg = Math.hypot(sx - px, sy - py);
              if (seg > 0.1) {
                const ux = (sx - px) / seg, uy = (sy - py) / seg;
                const ang = Math.atan2(sy - py, sx - px);
                let rem = seg, cx = px, cy = py;
                while (acc + rem >= arrowStep) {
                  const need = arrowStep - acc;
                  cx += ux * need;
                  cy += uy * need;
                  if (cx >= -20 && cx <= w + 20 && cy >= -20 && cy <= h + 20) {
                    arrows.push([cx, cy, ang]);
                  }
                  rem -= need;
                  acc = 0;
                }
                acc += rem;
              }
            }
          }
          ctx.stroke();
          ctx.strokeStyle = st.color || "#E5B85C";
          ctx.lineWidth = 2.4;
          ctx.stroke();

          ctx.fillStyle = "#FAF0D2";
          ctx.strokeStyle = "rgba(8, 14, 20, 0.75)";
          ctx.lineWidth = 1;
          for (const [ax, ay, ang] of arrows) {
            ctx.save();
            ctx.translate(ax, ay);
            ctx.rotate(ang);
            ctx.beginPath();
            ctx.moveTo(5.2, 0);
            ctx.lineTo(-3.8, -3.5);
            ctx.lineTo(-3.8, 3.5);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();
            ctx.restore();
          }
          ctx.restore();
        }
      }
    }

    // 4. Live Player Minimap Radar & 12~43m Tri-State Ring
    if (
      !preview && state.vision &&
      state.vision.player_known &&
      state.vision.active_area_id === area.area_id
    ) {
      const [px, py] = nativeToScreen(state.vision.player_npx, state.vision.player_npy);
      const pxPerMeter = area.scale_px_per_m * state.camZoom;
      const rOuter = 52.5 * pxPerMeter;
      const rGoldMax = 43.0 * pxPerMeter;
      const rGoldMin = 12.0 * pxPerMeter;

      ctx.save();
      if (rGoldMax >= 10) {
        ctx.beginPath();
        ctx.arc(px, py, rGoldMax, 0, Math.PI * 2);
        ctx.arc(px, py, rGoldMin, 0, Math.PI * 2, true);
        ctx.fillStyle = "rgba(60, 200, 150, 0.12)";
        ctx.fill();

        ctx.beginPath();
        ctx.arc(px, py, rOuter, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(94, 194, 242, 0.45)";
        ctx.lineWidth = 1.3;
        ctx.setLineDash([4, 4]);
        ctx.stroke();
      }

      const rad = ((state.vision.player_heading_deg || 0) * Math.PI) / 180;
      ctx.translate(px, py);
      ctx.rotate(rad);
      ctx.beginPath();
      ctx.moveTo(0, -13);
      ctx.lineTo(9, 10);
      ctx.lineTo(0, 5);
      ctx.lineTo(-9, 10);
      ctx.closePath();
      ctx.fillStyle = "#FFD54F";
      ctx.strokeStyle = "#0B1218";
      ctx.lineWidth = 2.2;
      ctx.stroke();
      ctx.fill();
      ctx.restore();
    }

    // 5. POI Markers (Authentic Boss Portraits + Clean Halo Labels)
    if (state.loadedAreaId !== area.area_id) {
      if (preview) drawWorkshopPreview(routePoints);
      return;
    }

    const baseRadius = Math.max(5.6, Math.min(14.5, 14.2 * Math.pow(state.camZoom, 0.40)));
    const drawInnerIcons = baseRadius >= 6.8;
    const hasSearch = Boolean(state.filters.search_query);
    const zoomDetailLabels = state.camZoom >= 1.15;
    const occupiedBoxes = [];
    // Reserve subregion landmark label boxes first so POI names never collide with region names in overview!
    if (subregionLabels.length > 0) {
      ctx.save();
      ctx.font = "600 12px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
      for (const lb of subregionLabels) {
        const tw = ctx.measureText(lb.name).width;
        occupiedBoxes.push([lb.cx - tw * 0.5 - 6, lb.cy - 10, lb.cx + tw * 0.5 + 6, lb.cy + 10]);
      }
      ctx.restore();
    }
    const pad = 44;

    const bossBgImg = getIconImage("game/mapnode_boss_sjbg.png");
    const bossFrameRed = getIconImage("game/mapnode_boss_02.png");
    const bossFrameGod = getIconImage("game/mapnode_godboss_02.png");

    // Draw normal/done first, bosses & hovered on top
    const ordered = [...state.pois].sort((a, b) => {
      const pa = a.group_id === "boss" ? 2 : a.status === "done" ? 0 : 1;
      const pb = b.group_id === "boss" ? 2 : b.status === "done" ? 0 : 1;
      return pa - pb;
    });

    const collectZoneMode = state.filters.collect_display_mode === "zones";
    const collectZoneDetail = state.camZoom >= 0.72;
    let zoneMultiIds = null;
    if (collectZoneMode && state.loadedAreaId === state.currentAreaId) {
      drawCollectZones(w, h);
      if (!collectZoneDetail) {
        zoneMultiIds = new Set();
        for (const z of getCollectZones()) {
          if (z.count >= 2) {
            for (const m of z.members) zoneMultiIds.add(m.id);
          }
        }
      }
    }

    const habitatItems = [];
    for (const poi of ordered) {
      if (zoneMultiIds && zoneMultiIds.has(poi.id)) continue;
      const [sx, sy] = nativeToScreen(poi.npx, poi.npy);
      if (sx < -pad || sy < -pad || sx > w + pad || sy > h + pad) continue;

      const isDone = poi.status === "done";
      const isVerifiedUndone = poi.status === "verified_undone";
      const isBoss = poi.group_id === "boss";
      const isChest = poi.group_id === "chest" && poi.icon === "game/mapnode_box.png";
      const isCollect = Boolean(poi.collect_file);
      const isHovered = (state.hoveredPoi && state.hoveredPoi.id === poi.id) ||
                        (state.selectedPoi && state.selectedPoi.id === poi.id);
      const grp = state.groupMeta[poi.group_id] || { color: "#5EC2F2" };
      const r = (isHovered ? Math.max(13, baseRadius + 2.8) : baseRadius) * (isBoss ? 1.26 : 1.0);
      if (poi.display_species && !isCollect && (poi.species_filtered || state.camZoom >= .36 || hasSearch || isHovered)) {
        habitatItems.push({poi, sx, sy, r: Math.round(Math.max(14, baseRadius * 1.35)), hovered: isHovered});
        continue;
      }

      ctx.save();
      if (isDone && !isHovered) {
        ctx.globalAlpha = 0.36;
      }
      if (state.previewRoute && !isHovered) ctx.globalAlpha *= 0.4;

      if (isVerifiedUndone) {
        ctx.beginPath();
        ctx.arc(sx, sy, r + 4.5, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(245, 198, 98, 0.90)";
        ctx.lineWidth = 1.9;
        ctx.stroke();
      }

      if (isBoss && drawInnerIcons) {
        if (bossBgImg && bossBgImg.complete && bossBgImg.naturalWidth > 0) {
          ctx.drawImage(bossBgImg, sx - r, sy - r, r * 2, r * 2);
        }
        const portImg = getIconImage(poi.icon);
        if (portImg && portImg.complete && portImg.naturalWidth > 0) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(sx, sy, r * 0.88, 0, Math.PI * 2);
          ctx.clip();
          ctx.drawImage(portImg, sx - r * 0.96, sy - r * 0.96, r * 1.92, r * 1.92);
          ctx.restore();
        }
        const fImg = poi.tier === "boss_god" ? bossFrameGod : bossFrameRed;
        if (fImg && fImg.complete && fImg.naturalWidth > 0) {
          const fr = r * 1.18;
          ctx.drawImage(fImg, sx - fr, sy - fr, fr * 2, fr * 2);
        }
      } else if (isCollect) {
        const cr = Math.max(10.5, isHovered ? Math.max(15, r * 1.32) : r * 1.18);
        ctx.beginPath();
        ctx.arc(sx, sy, cr, 0, Math.PI * 2);
        ctx.fillStyle = isHovered ? "rgba(24, 62, 56, 0.88)" : "rgba(11, 24, 28, 0.72)";
        ctx.fill();
        ctx.lineWidth = isHovered ? 1.8 : 1.05;
        ctx.strokeStyle = isDone ? "#3CC896" : isHovered ? "#86f1ca" : "rgba(136, 196, 120, 0.72)";
        ctx.stroke();
        const colImg = getIconImage(poi.icon, poi.icon_url);
        if (colImg && colImg.complete && colImg.naturalWidth > 0) {
          const dr = cr * 1.72;
          ctx.imageSmoothingEnabled = true;
          ctx.drawImage(colImg, sx - dr * 0.5, sy - dr * 0.5, dr, dr);
        }
      } else if (isChest && drawInnerIcons) {
        const boxImg = getIconImage(poi.icon);
        if (boxImg && boxImg.complete && boxImg.naturalWidth > 0) {
          const dr = r * 1.08;
          ctx.drawImage(boxImg, sx - dr, sy - dr, dr * 2, dr * 2);
        }
        if (poi.tier === "gold" || poi.tier === "silver" || isHovered || isDone) {
          ctx.beginPath();
          ctx.arc(sx, sy, r * 0.98, 0, Math.PI * 2);
          ctx.strokeStyle = isDone ? "#3CC896" : poi.tier === "gold" ? "#F0C362" : "#9CD2F5";
          ctx.lineWidth = 1.8;
          ctx.stroke();
        }
      } else {
        ctx.beginPath();
        ctx.arc(sx, sy, r, 0, Math.PI * 2);
        ctx.fillStyle = poi.tier === "gold" ? "rgba(24, 21, 16, 0.84)" : "rgba(14, 22, 30, 0.80)";
        ctx.fill();

        ctx.lineWidth = poi.tier === "gold" || isHovered ? 1.8 : 1.3;
        ctx.strokeStyle = isDone ? "#3CC896" : poi.tier === "gold" ? "#F0C362" : grp.color;
        ctx.stroke();

        if (drawInnerIcons || isHovered) {
          const img = getIconImage(poi.icon);
          if (img && img.complete && img.naturalWidth > 0) {
            const ir = r * 1.40;
            ctx.drawImage(img, sx - ir * 0.5, sy - ir * 0.5, ir, ir);
          }
        }
      }

      if (isDone && r >= 6.5) {
        ctx.globalAlpha = 0.96;
        ctx.beginPath();
        ctx.arc(sx + r * 0.66, sy + r * 0.64, Math.max(3.2, r * 0.35), 0, Math.PI * 2);
        ctx.fillStyle = "#3CC896";
        ctx.fill();
      }

      const wantLabel = isHovered || (
        !isDone && (
          hasSearch ||
          isBoss ||
          isVerifiedUndone ||
          (zoomDetailLabels && (poi.group_id === "kibo_puzzle" || poi.group_id === "challenge" || isCollect))
        )
      );

      if (wantLabel && (!state.previewRoute || isHovered)) {
        ctx.globalAlpha = 1.0;
        const localizedName = poiDisplayName(poi);
        const subtitle = displayAlias(poi.subtitle_ko, poi.subtitle);
      const label = subtitle && isHovered ? `${localizedName} · ${subtitle}` : localizedName;
        ctx.font = "600 12px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
        const tw = ctx.measureText(label).width;
        const bw = tw + 10;
        const bh = 18;
        const lx = sx - bw * 0.5;
        const ly = sy + r + 5;
        const collides = !isHovered && occupiedBoxes.some(
          b => !(lx + bw < b[0] || lx > b[2] || ly + bh < b[1] || ly > b[3])
        );
        if (!collides) {
          occupiedBoxes.push([lx - 2, ly - 1, lx + bw + 2, ly + bh + 1]);
          const fg = (isBoss || poi.tier === "gold") ? "#F7D486" : isVerifiedUndone ? "#7CE8BE" : "#F2F6FA";
          drawHaloText(label, sx, ly + 8.5, fg);
        }
      }

      ctx.restore();
    }

    drawHabitats(habitatItems, occupiedBoxes, w, h);
    if (sweep) {
      ctx.save();
      ctx.lineJoin = "round";
      for (const mark of sweep.marks) {
        const [x, y] = nativeToScreen(mark.npx, mark.npy);
        ctx.beginPath();
        ctx.moveTo(x, y-10); ctx.lineTo(x+9, y); ctx.lineTo(x, y+10); ctx.lineTo(x-9, y);
        ctx.closePath();
        ctx.strokeStyle = "#372638"; ctx.lineWidth = 5; ctx.stroke();
        ctx.fillStyle = "#FFBF42"; ctx.fill();
        ctx.strokeStyle = "#FFF0AB"; ctx.lineWidth = 1.8; ctx.stroke();
      }
      ctx.restore();
    }
    if (subregionLabels.length > 0) {
      for (const lb of subregionLabels) {
        drawHaloText(lb.name, lb.cx, lb.cy, "#EDF3F8");
      }
    }

    if (preview) {
      drawWorkshopPreview(routePoints);
      return;
    }

    // 6. Active GPS Multi-Checkpoint Route & Numbered Beacons
    if (!state.previewRoute && waypoints.length) {
      const wps = waypoints;
      const actIdx = state.gps.completed ? wps.length : Math.min(state.gps.active_idx || 0, wps.length - 1);
      const scrPts = routePoints;
      const runColor = i => segments?.length > 1 ? segments[wps[i].segment_id].color : null;

      const drawGpsSegment = (p0, p1, color, opacity, withArrows, directConnector = false) => {
        ctx.save();
        ctx.globalAlpha = opacity;
        // Original route legs stay solid. Only the unverified straight connector is dashed.
        if (directConnector) ctx.setLineDash([7, 5]);
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.strokeStyle = "rgba(7, 13, 19, 0.82)";
        ctx.lineWidth = 5.4;
        ctx.beginPath();
        ctx.moveTo(p0[0], p0[1]);
        ctx.lineTo(p1[0], p1[1]);
        ctx.stroke();

        ctx.strokeStyle = color;
        ctx.lineWidth = 2.9;
        ctx.stroke();

        if (withArrows) {
          const seg = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
          if (seg >= 32) {
            const ux = (p1[0] - p0[0]) / seg;
            const uy = (p1[1] - p0[1]) / seg;
            const ang = Math.atan2(uy, ux);
            ctx.fillStyle = segments?.length > 1 ? color : "#6CF7D2";
            ctx.strokeStyle = "rgba(7, 13, 19, 0.85)";
            ctx.lineWidth = 1.1;
            for (let d = Math.min(seg * 0.5, 42); d < seg - 18; d += 70) {
              const ax = p0[0] + ux * d;
              const ay = p0[1] + uy * d;
              ctx.save();
              ctx.translate(ax, ay);
              ctx.rotate(ang);
              ctx.beginPath();
              ctx.moveTo(5.6, 0);
              ctx.lineTo(-4.0, -3.7);
              ctx.lineTo(-4.0, 3.7);
              ctx.closePath();
              ctx.fill();
              ctx.stroke();
              ctx.restore();
            }
          }
        }
        ctx.restore();
      };

      if (
        !state.gps.completed &&
        state.gps.paused !== true &&
        state.vision &&
        state.vision.player_known &&
        state.vision.active_area_id === area.area_id &&
        actIdx < scrPts.length &&
        !(splitEnabled && state.gps.at_transfer &&
          Math.hypot(wps[actIdx].wx - state.vision.player_wx, wps[actIdx].wz - state.vision.player_wz) > 50)
      ) {
        const pScr = nativeToScreen(state.vision.player_npx, state.vision.player_npy);
        drawGpsSegment(pScr, scrPts[actIdx], runColor(actIdx) || "#4AF2C2", 0.96, false, true);
      }

      for (let i = 0; i < scrPts.length - 1; i++) {
        if (splitEnabled && wps[i].segment_id !== wps[i + 1].segment_id) continue;
        if (i < actIdx) {
          drawGpsSegment(scrPts[i], scrPts[i + 1], runColor(i) || "#5EC2F2", state.gps.completed ? 0.56 : 0.36, false);
        } else {
          drawGpsSegment(scrPts[i], scrPts[i + 1], runColor(i) || (i === actIdx ? "#4AF2C2" : "#5EC2F2"), i === actIdx ? 0.96 : 0.78, state.gps.paused !== true);
        }
      }

      for (let i = 0; i < scrPts.length; i++) {
        const [sx, sy] = scrPts[i];
        const isDoneWp = i < actIdx;
        const isActWp = i === actIdx && !state.gps.completed;
        const rWp = isActWp ? 12.5 : 10.5;
        ctx.save();
        if (isDoneWp) ctx.globalAlpha = 0.52;
        if (isActWp) {
          ctx.beginPath();
          ctx.arc(sx, sy, rWp + 3.6, 0, Math.PI * 2);
          ctx.strokeStyle = "rgba(245, 198, 98, 0.92)";
          ctx.lineWidth = 1.8;
          ctx.stroke();
        }
        ctx.beginPath();
        ctx.arc(sx, sy, rWp, 0, Math.PI * 2);
        ctx.fillStyle = isActWp ? "rgba(11, 26, 32, 0.96)" : "rgba(13, 22, 30, 0.92)";
        ctx.fill();
        ctx.lineWidth = isActWp ? 2.2 : 1.7;
        ctx.strokeStyle = runColor(i) || (isDoneWp ? "#3CC896" : isActWp ? "#52F5C6" : "#5EC2F2");
        ctx.stroke();

        ctx.fillStyle = "#F4FFFC";
        ctx.font = "700 11.5px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(isDoneWp ? "✓" : String(i + 1), sx, sy + 0.5);
        ctx.restore();

        if (isActWp) {
          const wp = wps[i];
          let distTxt = state.gps.paused === true ? " · 안내 일시정지" : "";
          if (state.gps.paused !== true && state.vision && state.vision.player_known && state.vision.active_area_id === area.area_id) {
            const dm = Math.hypot(wp.wx - state.vision.player_wx, wp.wz - state.vision.player_wz);
            distTxt = ` · ${Math.round(dm)}m`;
          }
          drawHaloText(`#${i + 1} ${displayAlias(wp.label_ko, waypointDisplayLabel(state.gps, wp.label))}${distTxt}`, sx, sy - rWp - 11, "#6CF7D2");
        } else if (state.gps.completed && i === 0) {
          drawHaloText("↺ #1 시작 지점 (클릭하여 처음부터 안내)", sx, sy - rWp - 10, "#FFE29A");
        }
      }
    }

    if (state.previewRoute) drawPresetPreview();

    if (state.viewMode === "overlay") {
      ctx.save();
      ctx.font = "500 12.5px 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', 'Microsoft YaHei UI', sans-serif";
      const hint = "데스크톱 165Hz 동기화 미리보기 · 게임에서 M으로 큰 지도를 열고 F6을 눌러 GPS 경로를 그리세요. 탐색 중 왼쪽 위 미니맵에 경로 안내선이 실시간으로 표시됩니다";
      const tw = ctx.measureText(hint).width;
      const bx = Math.max(348, (w + 316 - tw) * 0.5 - 14);
      const by = h - 42;
      ctx.fillStyle = "rgba(11, 18, 24, 0.84)";
      ctx.strokeStyle = "rgba(229, 184, 92, 0.36)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(bx, by, tw + 28, 28, 14);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#E5B85C";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(hint, bx + 14, by + 14);
      ctx.restore();
    }

    updatePoiCardPosition();
  }

  // ---------------------------------------------------------------------------
  // Pointer Interactions
  // ---------------------------------------------------------------------------
  function hitTestGpsWaypoint(sx, sy) {
    if (
      state.previewRoute || !state.gps || (state.gps.completed && !state.gpsDrawMode) ||
      state.gps.area_id !== state.currentAreaId ||
      !Array.isArray(state.gps.waypoints)
    ) {
      return -1;
    }
    const wps = state.gps.waypoints;
    for (let i = wps.length - 1; i >= 0; i--) {
      const [wx, wy] = nativeToScreen(wps[i].npx, wps[i].npy);
      if (Math.hypot(wx - sx, wy - sy) <= 15) {
        return i;
      }
    }
    return -1;
  }

  function hitTestGpsLine(sx, sy) {
    if (state.previewRoute || state.gps?.area_id !== state.currentAreaId || (state.gps.completed && !state.gpsDrawMode)) return -1;
    const points = state.gps.waypoints.map(p => nativeToScreen(p.npx, p.npy));
    let best = -1, distance = 10;
    for (let i = 0; i + 1 < points.length; i++) {
      if (state.featureModules.route_segments &&
          state.gps.waypoints[i].segment_id !== state.gps.waypoints[i + 1].segment_id) continue;
      const [ax, ay] = points[i], [bx, by] = points[i + 1];
      const dx = bx - ax, dy = by - ay;
      const length2 = dx * dx + dy * dy;
      if (!length2) continue;
      const t = ((sx - ax) * dx + (sy - ay) * dy) / length2;
      if (t <= 0 || t >= 1) continue;
      const gap = Math.hypot(sx - ax - t * dx, sy - ay - t * dy);
      if (gap < distance) { best = i; distance = gap; }
    }
    return best;
  }

  function cancelPointDrag() {
    if (state.dragWaypoint) {
      state.dragWaypoint = null;
      state.dragging = false;
      canvas.style.cursor = state.gpsDrawMode ? "crosshair" : "grab";
      requestRender();
    }
  }

  function hitTestPoi(sx, sy) {
    if (workshop.preview) return null;
    if (state.loadedAreaId !== state.currentAreaId) return null;
    const hitR = state.camZoom >= 0.85 ? 16 : 13;
    let best = null;
    let bestD = Infinity;
    for (let i = state.pois.length - 1; i >= 0; i--) {
      const p = state.pois[i];
      const marker = habitatHits.get(p.id);
      if (marker && Math.abs(sx - marker.x) <= marker.half && sy >= marker.y + marker.r
          && sy <= marker.y + marker.r + 17) return p;
      const [px, py] = marker ? [marker.x, marker.y] : nativeToScreen(p.npx, p.npy);
      const rEff = marker?.r || (p.group_id === "boss" ? hitR * 1.25 : hitR);
      const d = Math.hypot(px - sx, py - sy);
      if (d <= rEff && d < bestD) {
        best = p;
        bestD = d;
      }
    }
    return best;
  }

  canvas.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    cancelAnimationFrame(workshop.cameraFrame);
    state.dragging = true;
    state.dragMoved = false;
    state.dragStartX = e.clientX;
    state.dragStartY = e.clientY;
    state.dragStartLeft = state.camLeft;
    state.dragStartTop = state.camTop;
    if (state.featureModules.route_editing && state.gpsDrawMode && !workshop.preview && !e.altKey) {
      const index = hitTestGpsWaypoint(e.clientX, e.clientY);
      if (index >= 0) {
        const p = state.gps.waypoints[index];
        state.dragWaypoint = { index, version: state.knownGpsVersion, screen: nativeToScreen(p.npx, p.npy) };
        canvas.style.cursor = "grabbing";
      }
    }
  });

  function clearDrawCursor() {
    if (!state.drawCursor) return;
    state.drawCursor = null;
    requestRender();
  }
  canvas.addEventListener("mouseleave", clearDrawCursor);
  window.addEventListener("blur", clearDrawCursor);
  window.addEventListener("blur", cancelPointDrag);

  window.addEventListener("mousemove", (e) => {
    if (state.gpsDrawMode && e.target === canvas) {
      state.drawCursor = [e.clientX, e.clientY];
      if (state.showDetectRange) requestRender();
    }
    if (state.dragging) {
      const dx = e.clientX - state.dragStartX;
      const dy = e.clientY - state.dragStartY;
      if (Math.hypot(dx, dy) > 3) state.dragMoved = true;
      if (state.dragWaypoint) {
        if (state.dragMoved) state.dragWaypoint.screen = [e.clientX, e.clientY];
        requestRender();
        return;
      }
      state.camLeft = state.dragStartLeft - dx / state.camZoom;
      state.camTop = state.dragStartTop - dy / state.camZoom;
      requestRender();
      return;
    }
    if (e.target === canvas) {
      const hit = hitTestPoi(e.clientX, e.clientY);
      if (hit !== state.hoveredPoi) {
        state.hoveredPoi = hit;
        canvas.style.cursor = state.gpsDrawMode ? "crosshair" : (hit ? "pointer" : "grab");
        requestRender();
      }
    }
  });

  canvas.addEventListener("contextmenu", async (e) => {
    if (state.gpsDrawMode) {
      e.preventDefault();
      if (state.featureModules.route_editing) {
        if (state.dragWaypoint) { cancelPointDrag(); return; }
        const index = hitTestGpsWaypoint(e.clientX, e.clientY);
        if (index >= 0) return changeRoute("waypoint/delete", { index, gps_version: state.knownGpsVersion });
      }
      await undoGpsWaypoint();
    }
  });

  window.addEventListener("mouseup", async (e) => {
    if (!state.dragging || e.button !== 0) return;
    state.dragging = false;
    const drag = state.dragWaypoint;
    cancelPointDrag();
    if (state.dragMoved && state.drawCursor) requestRender();
    if (workshop.preview) return;
    if (state.featureModules.route_editing && state.gpsDrawMode && e.target === canvas) {
      const [npx, npy] = screenToNative(e.clientX, e.clientY);
      if (drag && state.dragMoved) {
        return changeRoute("waypoint/move", { index: drag.index, npx, npy, snap: e.shiftKey, gps_version: drag.version });
      }
      if (!state.dragMoved && e.altKey) {
        const after_index = hitTestGpsLine(e.clientX, e.clientY);
        if (after_index < 0) return showToast({ title: "지점 삽입 실패", detail: "Alt를 누른 채 두 지점을 잇는 선을 클릭하세요" });
        return changeRoute("waypoint/insert", { after_index, npx, npy, snap: e.shiftKey, gps_version: state.knownGpsVersion });
      }
    }
    if (!state.dragMoved && e.target === canvas) {
      const hitWpIdx = hitTestGpsWaypoint(e.clientX, e.clientY);
      if (hitWpIdx >= 0) {
        if (hitWpIdx === 0) await runGpsAction("restart");
        else await setActiveGpsWaypoint(hitWpIdx);
        return;
      }
      const hit = hitTestPoi(e.clientX, e.clientY);
      if (state.gpsDrawMode) {
        if (hit) {
          await addGpsWaypoint({ area_id: state.currentAreaId, npx: hit.npx, npy: hit.npy, poi_id: hit.id, snap: true, fork_if_completed: true });
        } else {
          const [nx, ny] = screenToNative(e.clientX, e.clientY);
          await addGpsWaypoint({ area_id: state.currentAreaId, npx: nx, npy: ny, snap: true, fork_if_completed: true });
        }
        return;
      }
      if (hit) {
        if (e.shiftKey) {
          await togglePoiDone(hit.id, hit.status !== "done");
        } else {
          openPoiCard(hit);
        }
      } else {
        const hitZone = collectZoneHits.find((item) => Math.hypot(item.x - e.clientX, item.y - e.clientY) <= item.r);
        if (hitZone) {
          closePoiCard();
          const z = hitZone.zone;
          const vw = window.innerWidth, vh = window.innerHeight;
          const targetZoom = Math.max(0.85, Math.min(1.6, Math.min(vw, vh) / Math.max(180, z.maxR * 2.8)));
          state.camZoom = targetZoom;
          state.camLeft = z.cx - vw / (2 * targetZoom);
          state.camTop = z.cy - vh / (2 * targetZoom);
          requestRender();
        } else {
          closePoiCard();
        }
      }
    }
  });

  canvas.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      cancelAnimationFrame(workshop.cameraFrame);
      const [nx, ny] = screenToNative(e.clientX, e.clientY);
      const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
      const nextZoom = Math.min(4.5, Math.max(0.08, state.camZoom * factor));
      state.camZoom = nextZoom;
      state.camLeft = nx - e.clientX / nextZoom;
      state.camTop = ny - e.clientY / nextZoom;
      requestRender();
    },
    { passive: false }
  );

  // ---------------------------------------------------------------------------
  // UI Controls & Race-Free Versioned Server Sync
  // ---------------------------------------------------------------------------
  const poiCard = document.getElementById("poiCard");
  function openPoiCard(poi) {
    state.selectedPoi = poi;
    byId("cardIcon").src = poi.icon_url || `/assets/icon/${poi.icon}`;
    byId("cardIcon").classList.toggle("kibo-pixel", Boolean(poi.pixel_file));
    byId("cardTitle").textContent = poiDisplaySpecies(poi) || poiDisplayName(poi);
    const statusText =
      poi.status === "done"
        ? poi.done_source === "auto_minimap"
          ? "완료 (미니맵 자동 완료 체크)"
          : poi.done_source === "external_vibe_reviewed"
          ? "완료 (바이브 가져오기 · 개별 확인 아님)"
          : "완료"
        : poi.status === "verified_undone"
        ? "미니맵 인식 결과 미완료"
        : "미완료";
    document.getElementById("cardCategory").textContent = `${displayAlias(poi.category_label_ko, poi.category_label)} · ${statusText}`;
    byId("cardSubtitle").textContent = [poi.species?.length > 1 ? poiDisplaySpeciesList(poi).join(", ") : "", displayAlias(poi.subtitle_ko, poi.subtitle)]
      .filter(Boolean).join(" · ");
    document.getElementById("cardCoords").textContent = `월드 좌표 (${poi.wx}, ${poi.wy}, ${poi.wz})`;

    const btn = document.getElementById("cardToggleBtn");
    const isDone = poi.status === "done";
    btn.textContent = isDone ? "미완료로 되돌리기" : "완료로 표시";
    btn.classList.toggle("is-done", isDone);
    btn.onclick = () => togglePoiDone(poi.id, !isDone);

    const gpsBtn = document.getElementById("cardAddGpsBtn");
    if (gpsBtn) {
      gpsBtn.onclick = async () => {
        await addGpsWaypoint({ area_id: state.currentAreaId, npx: poi.npx, npy: poi.npy, poi_id: poi.id, snap: true });
      };
    }

    poiCard.classList.add("visible");
    updatePoiCardPosition();
    requestRender();
  }

  function closePoiCard() {
    state.selectedPoi = null;
    poiCard.classList.remove("visible");
    requestRender();
  }

  function updatePoiCardPosition() {
    if (!state.selectedPoi || !poiCard.classList.contains("visible")) return;
    const marker = habitatHits.get(state.selectedPoi.id);
    const [sx, sy] = marker ? [marker.x, marker.y] : nativeToScreen(state.selectedPoi.npx, state.selectedPoi.npy);
    const left = Math.min(window.innerWidth - 296, Math.max(344, sx + 18));
    const top = Math.min(window.innerHeight - 170, Math.max(16, sy - 36));
    poiCard.style.left = `${left}px`;
    poiCard.style.top = `${top}px`;
  }

  async function updateProfile(path, values, revision = state.profileRevision) {
    try {
      const response = await window.StarAtlasLocalFetch(path + "?profile_revision=" + revision, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
      });
      if (response.status === 409) {
        showToast({ title: "로컬 프로필이 전환되었습니다", detail: "이전 작업은 실행되지 않았습니다. 로컬 프로필을 확인한 후 다시 시도하세요" });
      } else if (!response.ok) throw new Error("save");
    } catch {
      showToast({ title: "저장 실패", detail: "로컬 서비스와 저장 폴더의 쓰기 권한을 확인하세요" });
    }
    state.knownVersion = -1;
    await refreshLive();
  }

  async function togglePoiDone(poiId, explicitDone) {
    await updateProfile("/api/poi/toggle", { poi_id: poiId, done: explicitDone });
    if (state.selectedPoi && state.selectedPoi.id === poiId) {
      const updated = state.pois.find((p) => p.id === poiId);
      if (updated) openPoiCard(updated);
      else closePoiCard();
    }
  }

  async function pushFilterPatch(patch) {
    await updateProfile("/api/filters", patch);
  }

  const FOLLOW_HINTS = {
    strict: "정밀 · 10.5m",
    relaxed: "여유 · 32m",
    free: "자유 · 전체 경로 안내선 항상 표시",
  };

  function syncFollowSeg(val) {
    const seg = document.getElementById("gpsFollowSeg");
    if (seg) {
      for (const btn of seg.querySelectorAll("[data-follow-mode]")) {
        btn.classList.toggle("active", btn.dataset.followMode === val);
      }
    }
    const hint = document.getElementById("gpsFollowHint");
    if (hint) hint.textContent = FOLLOW_HINTS[val] || FOLLOW_HINTS.strict;
  }

  const moduleControls = [];
  function initModuleControls(flags) {
    for (const row of document.querySelectorAll("[data-module]")) {
      if (!flags?.[row.dataset.module]) continue;
      row.hidden = false;
      for (const control of row.querySelectorAll("input, select")) {
        moduleControls.push(control);
        if (control.type === "range") {
          control.oninput = () => {
            const out = row.querySelector("output");
            if (out) {
              out.value = control.id === "star_compass_radius_scale"
                ? Math.round(control.value * 100) + "%" : control.value + " px";
            }
          };
        }
        control.onchange = () => {
          const value = control.type === "checkbox" ? control.checked
            : control.hasAttribute("data-number") ? Number(control.value) : control.value;
          if (control.id === "gps_follow_mode") syncFollowSeg(value);
          pushFilterPatch({ [control.id]: value });
        };
      }
    }
    const seg = document.getElementById("gpsFollowSeg");
    const sel = document.getElementById("gps_follow_mode");
    if (seg && sel && flags?.free_follow_compass) {
      for (const btn of seg.querySelectorAll("[data-follow-mode]")) {
        btn.onclick = () => {
          const mode = btn.dataset.followMode;
          sel.value = mode;
          syncFollowSeg(mode);
          pushFilterPatch({ gps_follow_mode: mode });
        };
      }
    }
    const helperGroup = document.getElementById("drawerHelperGroup");
    if (helperGroup && !flags?.sweep_footprint && !flags?.quiet_hud) {
      helperGroup.hidden = true;
    }
    if (flags?.sweep_footprint) {
      byId("clearFootprint").onclick = () => updateProfile("/api/footprint/clear");
    }
  }

  let footprint = null;
  let sweepRequest = null;
  async function refreshFootprint(data) {
    const area = data.area_id, revision = data.profile_revision;
    if (!state.featureModules?.sweep_footprint || area !== state.currentAreaId) return;
    byId("sweepStats").textContent = `현재 지역 ${data.footprint_cells}칸 · 키보 표식 ${data.footprint_kibo_count}개`;
    if (!data.filters.sweep_footprint_enabled || (!data.footprint_cells && !data.footprint_kibo_count)) {
      footprint = sweepRequest = null;
      return;
    }
    if (footprint?.area === area && footprint.revision === revision &&
        footprint.version === data.footprint_version) return;
    if (sweepRequest?.area === area && sweepRequest.revision === revision) return;
    const request = sweepRequest = { area, revision };
    try {
      const response = await window.StarAtlasLocalFetch(`/api/footprint?area_id=${area}&profile_revision=${revision}`, {cache: "no-store"});
      if (!response.ok) return;
      const detail = await response.json();
      if (request !== sweepRequest || area !== state.currentAreaId || revision !== state.profileRevision) return;
      // Bake into one opaque mask only when the trip changes. Apply alpha once at composition.
      const meta = state.areaMap[area];
      const mask = document.createElement("canvas");
      mask.width = mask.height = 1024;
      const layer = mask.getContext("2d");
      layer.scale(mask.width / meta.width, mask.height / meta.height);
      layer.fillStyle = "#36DFBA";
      for (const { npx, npy, radius_m } of detail.cells) {
        layer.beginPath();
        layer.arc(npx, npy, radius_m * meta.scale_px_per_m, 0, 2*Math.PI);
        layer.fill();
      }
      footprint = {area, revision, mask, version: detail.footprint_version, marks: detail.marks};
      requestRender();
    } catch {
      // Retain the previous layer while disconnected and retry on the next live poll.
    } finally {
      if (sweepRequest === request) sweepRequest = null;
    }
  }

  function switchArea(newAreaId, manual) {
    if (newAreaId === state.currentAreaId) return;
    state.currentAreaId = newAreaId;
    state.loadedAreaId = 0;
    state.knownVersion = -1;
    state.pois = [];
    state.hoveredPoi = null;
    clearDrawCursor();
    closePoiCard();
    if (manual) state.followVisionArea = false;
    buildAreaTabs();
    renderKiboBrowser();
    populateGpsPresetRoutes();
    renderGpsPanel();
  }

  // Serialize switches so rapid finish/reopen cannot strand a tab in drawing mode.
  let drawingSync = Promise.resolve();
  let drawingTab;
  function syncDrawing(enabled) {
    drawingSync = drawingSync.then(async () => {
      const response = await window.StarAtlasLocalFetch("/api/gps/editing", {
        method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled, client_id: drawingTab }),
      });
      if (!response.ok || !(await response.json()).ok) throw new Error();
    }).catch(() => showToast({ title: "경로 그리기 상태 동기화 실패", detail: "StarAtlas 로컬 연결을 확인하세요" }));
  }

  function setGpsDrawMode(on) {
    if (state.featureModules.route_editing && state.gpsDrawMode !== Boolean(on)) {
      syncDrawing(Boolean(on));
      cancelPointDrag();
    }
    state.gpsDrawMode = Boolean(on);
    if (!on) clearDrawCursor();
    canvas.classList.toggle("gps-drawing", state.gpsDrawMode);
    canvas.style.cursor = state.gpsDrawMode ? "crosshair" : "grab";
    const btnTop = document.getElementById("btnGpsDrawTop");
    const btnSide = document.getElementById("btnGpsDrawSide");
    if (btnTop) {
      btnTop.classList.toggle("active", state.gpsDrawMode);
      btnTop.textContent = state.gpsDrawMode ? "GPS 경로 그리기 완료" : "GPS 경로 그리기";
    }
    if (btnSide) {
      btnSide.classList.toggle("active", state.gpsDrawMode);
      btnSide.textContent = state.gpsDrawMode ? "완료" : "경로 그리기";
    }
    if (state.gpsDrawMode) {
      state.guideOpen = false;
      closePoiCard();
      closePresetSegments();
    }
    updateGpsNotices();
    requestRender();
  }

  async function addGpsWaypoint(payload) {
    if (state.featureModules.route_editing && state.gpsDrawMode) {
      await drawingSync;
      payload.fork_if_completed = false;
    }
    const resp = await window.StarAtlasLocalFetch("/api/gps/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok) return showToast({ title: "경유 지점 추가 실패", detail: displayAlias(data.detail_ko, data.detail) || "지도 지역을 확인하세요" });
    if (data.ok && data.gps) {
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      renderGpsPanel();
      requestRender();
    }
  }

  async function undoGpsWaypoint() {
    const resp = await window.StarAtlasLocalFetch("/api/gps/undo", { method: "POST" });
    const data = await resp.json();
    if (data.gps) {
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      renderGpsPanel();
      requestRender();
    }
  }

  async function clearGpsRoute() {
    const resp = await window.StarAtlasLocalFetch("/api/gps/delete", { method: "POST" });
    const data = await resp.json();
    if (data.gps) {
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      renderGpsPanel();
      requestRender();
    }
  }

  async function runGpsAction(action, payload) {
    const options = { method: "POST" };
    if (payload !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(payload);
    }
    const resp = await window.StarAtlasLocalFetch("/api/gps/" + action, options);
    const data = await resp.json();
    if (!resp.ok) throw new Error(errorDisplayText(displayAlias(data.detail_ko, data.detail)) || "GPS 작업 실패");
    if (data.gps && data.gps.gps_version >= state.knownGpsVersion) {
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      renderGpsPanel();
      requestRender();
    }
  }

  async function changeRoute(action, payload) {
    try {
      await runGpsAction(action, payload);
    } catch (error) {
      showToast({ title: "경로 작업을 완료하지 못했습니다", detail: error.message });
      requestRender();
    }
  }

  async function createNewGpsRoute() {
    const resp = await window.StarAtlasLocalFetch("/api/gps/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "" }),
    });
    const data = await resp.json();
    if (data.gps) {
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      setGpsDrawMode(true);
      renderGpsPanel();
      requestRender();
    }
  }

  async function switchGpsRoute(routeId) {
    closePresetSegments();
    const resp = await window.StarAtlasLocalFetch("/api/gps/switch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ route_id: routeId }),
    });
    const data = await resp.json();
    if (data.gps) {
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      if (data.gps.area_id && data.gps.area_id !== state.currentAreaId && state.areaMap[data.gps.area_id]) {
        switchArea(data.gps.area_id, true);
        await refreshLive();
        fitCurrentArea();
      }
      renderGpsPanel();
      requestRender();
    }
  }

  async function setActiveGpsWaypoint(index) {
    const resp = await window.StarAtlasLocalFetch("/api/gps/active", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ index }),
    });
    const data = await resp.json();
    if (data.gps) {
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      renderGpsPanel();
      requestRender();
    }
  }

  function populateGpsPresetRoutes() {
    const sel = document.getElementById("gpsPresetSelect");
    if (!sel) return;
    const area = state.areaMap[state.currentAreaId];
    const routes = (area && area.routes) || [];
    closePresetSegments();
    sel.innerHTML = `<option value="">기본 탐색 경로를 GPS로 불러오기…</option>`;
    routes.forEach((rt, idx) => {
      const opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = presetDisplayName(rt) || "추천 탐색 경로";
      sel.appendChild(opt);
    });
    sel.style.display = routes.length > 0 ? "block" : "none";
  }

  let presetChoice = 0;
  let pendingImport = Promise.resolve();

  function closePresetSegments() {
    presetChoice++;
    state.previewRoute = null;
    state.hoverStroke = null;
    document.getElementById("gpsPresetSelect").value = "";
    document.getElementById("gpsPresetSegments").hidden = true;
    document.getElementById("gpsSegmentGrid").replaceChildren();
    requestRender();
  }

  function importPresetStroke(routeIndex, strokeIndex) {
    const areaId = state.currentAreaId;
    const stroke = state.areaMap[areaId].routes[routeIndex].strokes[strokeIndex];
    const choice = ++presetChoice;
    // A quick series of clicks must reach the navigator in the same order.
    pendingImport = pendingImport.then(async () => {
      const resp = await window.StarAtlasLocalFetch("/api/gps/from_route", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ area_id: areaId, route_index: routeIndex, stroke_index: strokeIndex }),
      });
      if (!resp.ok) throw new Error("불러오기 실패");
      const data = await resp.json();
      if (!data.ok || !data.gps?.waypoints.length) throw new Error("경로에 경유 지점이 없습니다");
      state.gps = data.gps;
      state.knownGpsVersion = data.gps.gps_version;
      importedStrokes.set(stroke, data.gps.waypoints[0].uid);
      renderGpsPanel();
      if (choice === presetChoice && areaId === state.currentAreaId) {
        framePreset(stroke.points_native, true);
      }
      requestRender();
    }).catch(() => showToast({ title: "경로 불러오기 실패", detail: "경로를 다시 선택하세요" }));
  }

  function choosePreset(value) {
    closePresetSegments();
    if (value === "") return;
    const routeIndex = Number(value);
    const route = state.areaMap[state.currentAreaId].routes[routeIndex];
    if (!route?.strokes.length) return;
    setGpsDrawMode(false);
    if (route.strokes.length === 1) {
      importPresetStroke(routeIndex, 0);
      return;
    }
    document.getElementById("gpsPresetSelect").value = value;
    state.previewRoute = route;
    const count = route.strokes.length;
    document.getElementById("gpsSegmentHint").textContent =
      `이 경로 세트는 ${count}개의 독립 경로로 구성됩니다. 하나를 선택해 불러오세요 (마우스를 올리면 지도에서 강조):`;
    const grid = document.getElementById("gpsSegmentGrid");
    grid.classList.toggle("dense", count > 6);
    function highlight(index) {
      state.hoverStroke = index;
      requestRender();
    }
    route.strokes.forEach((stroke, i) => {
      const label = String(displayAlias(stroke.label_ko, stroke.label) || i + 1);
      const pill = document.createElement("button");
      pill.type = "button";
      pill.className = "segment-pill";
      pill.textContent = count <= 6 && /^\d+$/.test(label) ? `경로 ${label}` : label;
      pill.title = `${pill.textContent} · 지점 ${stroke.points_native.length}개`;
      pill.style.setProperty("--stroke-color", stroke.color || "#E5B85C");
      pill.onmouseenter = pill.onfocus = () => highlight(i);
      pill.onmouseleave = pill.onblur = () => highlight(null);
      pill.onclick = () => importPresetStroke(routeIndex, i);
      grid.appendChild(pill);
    });
    document.getElementById("gpsPresetSegments").hidden = false;
    renderGpsPanel();
    framePreset(route.strokes.flatMap(stroke => stroke.points_native));
  }

  function updateGpsNotices() {
    document.getElementById("gpsDrawStatus").hidden = !state.gpsDrawMode;
    document.getElementById("gpsGuideBanner").hidden = !state.guideOpen;
    document.getElementById("btnGuideHelp").setAttribute("aria-expanded", String(state.guideOpen));
  }

  function initGpsGuide() {
    const params = new URLSearchParams(location.search);
    const forced = params.get("guide") === "gps";
    const workshopMode = params.get("tab") === "workshop";
    const key = "gpsGuideDismissed";
    let dismissed = false;
    try { dismissed = localStorage.getItem(key) === "1"; } catch { /* Storage can be unavailable. */ }
    state.guideOpen = forced || (!dismissed && !workshopMode);
    const toggle = () => {
      state.guideOpen = !state.guideOpen;
      if (!state.guideOpen) {
        try { localStorage.setItem(key, "1"); } catch { /* Still works for this visit. */ }
      }
      updateGpsNotices();
    };
    document.getElementById("btnDismissGuide").onclick = toggle;
    document.getElementById("btnGuideHelp").onclick = toggle;
    document.getElementById("btnFinishDraw").onclick = () => setGpsDrawMode(false);
    updateGpsNotices();
    if (forced) {
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      document.getElementById("gpsPanel").scrollIntoView({ behavior: reduced ? "instant" : "smooth", block: "nearest" });
      const draw = document.getElementById("btnGpsDrawSide");
      draw.classList.add("guide-highlight");
      setTimeout(() => draw.classList.remove("guide-highlight"), 2400);
    }
  }

  function renderGpsPanel() {
    const statusEl = document.getElementById("gpsStatusText");
    const listEl = document.getElementById("gpsWaypointList");
    const routeSel = document.getElementById("gpsRouteSelect");
    const restartBtn = document.getElementById("btnGpsRestart");
    const newBtn = document.getElementById("btnGpsNew");
    const undoBtn = document.getElementById("btnGpsUndo");
    const clearBtn = document.getElementById("btnGpsClear");
    if (!statusEl || !listEl) return;

    const g = state.gps;
    const wps = (g && g.waypoints) || [];
    if (state.previewRoute) {
      const pills = document.getElementById("gpsSegmentGrid").children;
      state.previewRoute.strokes.forEach((stroke, i) => {
        pills[i].setAttribute("aria-pressed", String(Boolean(wps.length && importedStrokes.get(stroke) === wps[0].uid)));
      });
    }
    const routes = (g && Array.isArray(g.routes)) ? g.routes : [];
    const hasAny = wps.length > 0;
    const hasSaved = routes.length > 0;
    if (state.featureModules.route_segments) renderRouteSegments(g);
    if (state.featureModules.route_reverse) {
      byId("btnGpsReverse").disabled = wps.length < 2;
      byId("btnGpsReverse").setAttribute("aria-pressed", String(Boolean(g?.route_reversed)));
    }
    if (state.featureModules.route_editing) byId("btnGpsRename").disabled = !hasAny;
    document.getElementById("btnGpsSkip").disabled = !g?.active || g.paused === true;

    if (restartBtn) {
      restartBtn.disabled = !hasAny;
      restartBtn.classList.toggle("replay-ready", Boolean(hasAny && g.completed));
    }
    if (newBtn) newBtn.disabled = !hasAny;
    if (undoBtn) undoBtn.disabled = !hasAny;
    if (clearBtn) {
      clearBtn.disabled = !hasAny;
      clearBtn.textContent = routes.length >= 2 ? "현재 경로 삭제" : "비우기";
    }

    if (routeSel) {
      routeSel.innerHTML = "";
      if (!hasAny && !hasSaved) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = `${(g && routeDisplayName(g.route_id, g.route_name, g.preset_origin, g.area_id)) || "경로 1"} (비어 있음)`;
        routeSel.appendChild(opt);
        routeSel.disabled = true;
      } else {
        routeSel.disabled = false;
        if (!hasAny && g) {
          const curEmpty = document.createElement("option");
          curEmpty.value = g.route_id || "";
          curEmpty.textContent = `★ ${routeDisplayName(g.route_id, g.route_name, g.preset_origin, g.area_id) || "새 경로"} (지점 추가 대기 중)`;
          curEmpty.selected = true;
          routeSel.appendChild(curEmpty);
        }
        routes.forEach((rt) => {
          const opt = document.createElement("option");
          opt.value = rt.route_id;
          const aObj = state.areaMap[rt.area_id];
          const aShort = areaDisplayName(aObj);
          const prog = rt.completed ? "안내 완료" : `${(rt.active_idx || 0) + 1}/${rt.total_count} 지점${rt.paused === true ? " · 일시정지" : ""}`;
          opt.textContent = `${rt.is_current ? "★ " : ""}${routeDisplayName(rt.route_id, rt.name, rt.preset_origin, rt.area_id)}${aShort ? " · " + aShort : ""} (${rt.total_count}개 지점 · ${prog})`;
          if (rt.is_current && hasAny) opt.selected = true;
          routeSel.appendChild(opt);
        });
      }
    }

    if (!hasAny) {
      statusEl.textContent = hasSaved ? `${routeDisplayName(g.route_id, g.route_name, g.preset_origin, g.area_id) || "새 경로"} · #1 지점 설정 대기` : "설정된 경로 없음";
      listEl.innerHTML = `<div class="feed-empty">게임에서 F6을 누르거나 위의 「경로 그리기」를 클릭해 #1 시작 지점을 설정하세요. 안내 완료 후 「처음부터 안내」 또는 「＋새 경로」를 선택할 수 있습니다</div>`;
      return;
    }

    const areaInfo = state.areaMap[g.area_id];
    const areaPrefix = g.area_id !== state.currentAreaId && areaInfo ? `${areaDisplayName(areaInfo)} · ` : "";
    if (g.completed) {
      statusEl.textContent = `${areaPrefix}안내 완료 (${wps.length}개 지점) · 처음부터 안내를 눌러 다시 시작`;
    } else if (g.paused === true) {
      statusEl.textContent = `${areaPrefix}${(g.active_idx || 0) + 1}/${wps.length} 지점 · 안내 일시정지`;
    } else {
      const remTxt = g.remaining_m > 0 ? ` · 남은 거리 ${Math.round(g.remaining_m)}m` : "";
      statusEl.textContent = `${areaPrefix}${(g.active_idx || 0) + 1}/${wps.length} 지점${remTxt}`;
    }

    const actIdx = g.completed ? wps.length : Math.min(g.active_idx || 0, wps.length - 1);
    listEl.innerHTML = "";
    wps.forEach((wp, idx) => {
      const row = document.createElement("div");
      const isDone = idx < actIdx;
      const isAct = idx === actIdx && !g.completed;
      row.className = `gps-wp-item ${isAct ? "active" : ""} ${isDone ? "done" : ""}`;

      let rightMeta = isDone ? "통과" : isAct ? (g.paused === true ? "일시정지" : "안내 중") : "이동 대기";
      if (isAct && g.paused !== true && state.vision && state.vision.player_known && state.vision.active_area_id === g.area_id) {
        const dm = Math.hypot(wp.wx - state.vision.player_wx, wp.wz - state.vision.player_wz);
        rightMeta = `${Math.round(dm)}m`;
      }

      const leftSpan = document.createElement("span");
      leftSpan.style.overflow = "hidden";
      leftSpan.style.textOverflow = "ellipsis";
      leftSpan.style.whiteSpace = "nowrap";
      const numBadge = document.createElement("span");
      numBadge.className = "gps-wp-num";
      numBadge.textContent = isDone ? "✓" : String(idx + 1);
      leftSpan.appendChild(numBadge);
      leftSpan.appendChild(document.createTextNode(displayAlias(wp.label_ko, waypointDisplayLabel(g, wp.label)) || `경유 지점 ${idx + 1}`));

      const metaSpan = document.createElement("span");
      metaSpan.style.color = isAct ? "#6CF7D2" : "var(--ink-muted)";
      metaSpan.style.flexShrink = "0";
      metaSpan.textContent = rightMeta;

      row.appendChild(leftSpan);
      row.appendChild(metaSpan);
      row.onclick = () => setActiveGpsWaypoint(idx);
      listEl.appendChild(row);
    });
  }

  function renderRouteSegments(g) {
    const split = byId("btnGpsBreak");
    split.disabled = !g?.waypoints.length;
    split.textContent = g?.segment_break_pending ? "구간 나누기 취소" : "＋순간이동 구간 추가";
    split.setAttribute("aria-pressed", String(Boolean(g?.segment_break_pending)));
    const bar = byId("gpsRouteSegments");
    if (bar.dataset.version === String(g?.gps_version)) return;
    bar.dataset.version = String(g?.gps_version);
    bar.replaceChildren();
    bar.hidden = !(g?.segments?.length > 1);
    if (bar.hidden) return;
    for (const { segment_id, count, color, start_index } of g.segments) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "segment-pill";
      button.style.setProperty("--stroke-color", color);
      button.setAttribute("aria-pressed", String(g.waypoints[g.active_idx]?.segment_id === segment_id));
      button.textContent = `구간 ${segment_id + 1} (${count}개 지점)`;
      button.title = `#${start_index + 1} 지점부터 안내`;
      button.onclick = () => {
        if (state.previewRoute) closePresetSegments();
        return changeRoute("segment/select", { segment_id, gps_version: g.gps_version });
      };
      bar.appendChild(button);
    }
  }

  function buildAreaTabs() {
    const wrap = document.getElementById("areaTabs");
    wrap.innerHTML = "";
    for (const a of state.areas) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `area-tab ${a.area_id === state.currentAreaId ? "active" : ""}`;
      btn.textContent = areaDisplayName(a);
      btn.title = areaDisplayName(a);
      btn.onclick = async () => {
        switchArea(a.area_id, true);
        await refreshLive();
        if (stackedMap && workshop.pane === "routes") frameCurrentRouteOrArea();
        else fitCurrentArea();
      };
      wrap.appendChild(btn);
    }
  }

  function renderFilterChips() {
    const grid = byId("filterGrid");
    const activeSet = new Set(state.filters.active_groups);
    const counts = (state.stats && state.stats.group_counts) || {};
    let hasKibo = false;
    let hasCollect = false;

    for (const g of state.filterGroups) {
      if (g.id === "capturable_kibo") {
        hasKibo = true;
        continue;
      }
      if (g.id === "collect") {
        hasCollect = true;
        continue;
      }
      let btn = byId("filter-" + g.id);
      if (!btn) {
        btn = document.createElement("button");
        btn.type = "button";
        btn.id = "filter-" + g.id;
        btn.innerHTML = `<span class="chip-left"><img class="chip-icon" src="/assets/icon/${g.icon}" alt="" />
          <span class="chip-label"></span></span><span class="chip-count"></span>`;
        grid.appendChild(btn);
      }
      btn.querySelector(".chip-label").textContent = displayAlias(g.label_ko, g.label);
      const isOn = activeSet.has(g.id);
      btn.onclick = () => {
        if (activeSet.has(g.id)) activeSet.delete(g.id);
        else activeSet.add(g.id);
        pushFilterPatch({ active_groups: Array.from(activeSet) });
      };
      btn.className = `filter-chip ${isOn ? "on" : ""}`;
      btn.setAttribute("aria-pressed", String(isOn));
      const c = counts[g.id] || { done: 0, total: 0 };
      btn.querySelector(".chip-count").textContent = `${c.done}/${c.total}`;
    }
    if (hasKibo) {
      const browse = byId("kiboBrowse");
      if (browse.parentElement !== grid) grid.append(browse, byId("kiboPanel"));
    }
    if (hasCollect) {
      const browse = byId("collectBrowse");
      if (browse.parentElement !== grid) grid.append(browse, byId("collectPanel"));
    }
    renderKiboBrowser();
    renderCollectBrowser();
  }

  function changeKiboSelection(name) {
    const revision = state.profileRevision;
    // Each click starts from the committed selection, including earlier clicks in this burst.
    kibo.changes = kibo.changes.then(async () => {
      if (revision !== state.profileRevision || revision == null) return;
      const resp = await window.StarAtlasLocalFetch("/api/filters", { cache: "no-store" });
      if (!resp.ok) throw Error("filters");
      const { filters } = await resp.json();
      const selected = new Set(filters.selected_kibo_species);
      if (!name) selected.clear();
      else if (selected.has(name)) selected.delete(name);
      else selected.add(name);
      const groups = new Set(filters.active_groups);
      if (selected.size > 0) groups.add("capturable_kibo");
      else groups.delete("capturable_kibo");
      const patch = { selected_kibo_species: [...selected], active_groups: [...groups] };
      await updateProfile("/api/filters", patch, revision);
    }).catch(() => showToast({ title: "키보 필터 저장 실패", detail: "StarAtlas 로컬 연결을 확인하세요" }));
  }

  function renderKiboBrowser() {
    const selected = new Set(state.filters.selected_kibo_species);
    const browse = byId("kiboBrowse");
    const countEl = byId("kiboBrowseCount");
    const hasSelected = selected.size > 0;
    browse.classList.toggle("on", hasSelected);
    if (countEl) countEl.textContent = hasSelected ? `${selected.size}종 선택` : "선택 안 함";
    if (byId("kiboPanel").hidden) return;
    const grid = byId("kiboCards");
    const cards = kibo.byArea[state.currentAreaId] || [];
    if (kibo.cardArea !== state.currentAreaId) {
      grid.replaceChildren();
      for (const card of cards) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "kibo-card";
        const displayName = kiboDisplayName(card);
        btn.setAttribute("aria-label", `${displayName}, 서식지 ${card.count}곳`);
        btn.title = [displayName, card.no, [card.e1, card.e2].filter(Boolean).map(elementDisplayName).join(" / ")].filter(Boolean).join(" · ");
        const img = new Image();
        img.alt = "";
        img.loading = "lazy";
        img.src = card.icon_url;
        const label = document.createElement("span");
        label.className = "kibo-card-name";
        label.textContent = displayName;
        const count = document.createElement("span");
        count.className = "kibo-count";
        count.textContent = card.count;
        const caption = document.createElement("span");
        caption.className = "kibo-card-caption";
        caption.append(label, count);
        btn.append(img, caption);
        btn.onclick = () => changeKiboSelection(card.name);
        grid.append(btn);
      }
      kibo.cardArea = state.currentAreaId;
      grid.scrollTop = 0;
    }
    const query = byId("kiboSearch").value.trim();
    let matches = 0;
    cards.forEach((card, index) => {
      const btn = grid.children[index];
      btn.hidden = !kiboNameMatchesQuery(card, query) || Boolean(kibo.element && card.e1 !== kibo.element && card.e2 !== kibo.element);
      btn.setAttribute("aria-pressed", String(selected.has(card.name)));
      if (!btn.hidden) matches++;
    });
    for (const el of byId("kiboElements").children) {
      el.setAttribute("aria-pressed", String(el.value === kibo.element));
    }
    byId("kiboEmpty").hidden = matches > 0;
  }

  function initKiboBrowser(catalog) {
    kibo.byArea = catalog;
    const panel = byId("kiboPanel");
    byId("kiboBrowse").onclick = () => {
      panel.hidden = !panel.hidden;
      byId("kiboBrowse").setAttribute("aria-expanded", String(!panel.hidden));
      renderKiboBrowser();
    };
    for (const element of ["", "水", "火", "风", "木", "地", "雷", "冰", "光", "暗"]) {
      const btn = chip(byId("kiboElements"), elementDisplayName(element) || "전체", !element, () => {
        kibo.element = element;
        renderKiboBrowser();
      });
      btn.value = element;
    }
    byId("kiboSearch").oninput = renderKiboBrowser;
    byId("kiboClear").onclick = () => {
      byId("kiboSearch").value = "";
      kibo.element = "";
      renderKiboBrowser();
      changeKiboSelection(null);
    };
  }

  function changeCollectSelection(name) {
    const revision = state.profileRevision;
    collect.changes = collect.changes.then(async () => {
      if (revision !== state.profileRevision || revision == null) return;
      const resp = await window.StarAtlasLocalFetch("/api/filters", { cache: "no-store" });
      if (!resp.ok) throw Error("filters");
      const { filters } = await resp.json();
      const selected = new Set(filters.selected_collect_items || []);
      if (!name) selected.clear();
      else if (selected.has(name)) selected.delete(name);
      else selected.add(name);
      const groups = new Set(filters.active_groups);
      if (selected.size > 0) groups.add("collect");
      else groups.delete("collect");
      const patch = { selected_collect_items: [...selected], active_groups: [...groups] };
      await updateProfile("/api/filters", patch, revision);
    }).catch(() => showToast({ title: "채집물 필터 저장 실패", detail: "StarAtlas 로컬 연결을 확인하세요" }));
  }

  function renderCollectBrowser() {
    const selected = new Set(state.filters.selected_collect_items || []);
    const mode = state.filters.collect_display_mode === "zones" ? "zones" : "points";
    const browse = byId("collectBrowse");
    const countEl = byId("collectBrowseCount");
    const hasSelected = selected.size > 0;
    browse.classList.toggle("on", hasSelected);
    if (countEl) {
      countEl.textContent = hasSelected
        ? (mode === "zones" ? `${selected.size}종 선택 · 밀집 구역` : `${selected.size}종 선택`)
        : (mode === "zones" ? "선택 안 함 · 밀집 구역" : "선택 안 함");
    }
    const btnPoints = byId("collectModePoints");
    const btnZones = byId("collectModeZones");
    if (btnPoints) btnPoints.setAttribute("aria-pressed", String(mode === "points"));
    if (btnZones) btnZones.setAttribute("aria-pressed", String(mode === "zones"));
    if (byId("collectPanel").hidden) return;
    const grid = byId("collectCards");
    const cards = collect.byArea[state.currentAreaId] || [];
    if (collect.cardArea !== state.currentAreaId) {
      grid.replaceChildren();
      for (const card of cards) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "kibo-card";
        btn.setAttribute("aria-label", `${collectDisplayName(card)}, 채집 지점 ${card.count}곳`);
        btn.title = `${collectDisplayName(card)} · ${collectCategoryDisplayName(card.cat)} · ${card.count}곳`;
        const img = new Image();
        img.alt = "";
        img.loading = "lazy";
        img.src = card.icon_url;
        const label = document.createElement("span");
        label.className = "kibo-card-name";
        label.textContent = collectDisplayName(card);
        const count = document.createElement("span");
        count.className = "kibo-count";
        count.textContent = card.count;
        const caption = document.createElement("span");
        caption.className = "kibo-card-caption";
        caption.append(label, count);
        btn.append(img, caption);
        btn.onclick = () => changeCollectSelection(card.name);
        grid.append(btn);
      }
      collect.cardArea = state.currentAreaId;
      grid.scrollTop = 0;
    }
    const query = byId("collectSearch").value.trim();
    let matches = 0;
    cards.forEach((card, index) => {
      const btn = grid.children[index];
      btn.hidden = !(card.name.includes(query) || collectDisplayName(card).includes(query)) || Boolean(collect.cat && card.cat !== collect.cat);
      btn.setAttribute("aria-pressed", String(selected.has(card.name)));
      if (!btn.hidden) matches++;
    });
    for (const el of byId("collectCats").children) {
      el.setAttribute("aria-pressed", String(el.value === collect.cat));
    }
    byId("collectEmpty").hidden = matches > 0;
  }

  function initCollectBrowser(catalog) {
    collect.byArea = catalog;
    const panel = byId("collectPanel");
    byId("collectBrowse").onclick = () => {
      panel.hidden = !panel.hidden;
      byId("collectBrowse").setAttribute("aria-expanded", String(!panel.hidden));
      renderCollectBrowser();
    };
    for (const cat of ["", "花卉", "野果", "作物", "药草", "矿石", "石材", "木材", "灌木"]) {
      const btn = chip(byId("collectCats"), cat ? collectCategoryDisplayName(cat) : "전체", !cat, () => {
        collect.cat = cat;
        renderCollectBrowser();
      });
      btn.value = cat;
    }
    byId("collectSearch").oninput = renderCollectBrowser;
    byId("collectClear").onclick = () => {
      byId("collectSearch").value = "";
      collect.cat = "";
      renderCollectBrowser();
      changeCollectSelection(null);
    };
    for (const btnId of ["collectModePoints", "collectModeZones"]) {
      const btn = byId(btnId);
      if (btn) {
        btn.onclick = () => {
          const mode = btn.dataset.mode === "zones" ? "zones" : "points";
          if (state.filters.collect_display_mode === mode) return;
          pushFilterPatch({ collect_display_mode: mode });
        };
      }
    }
  }

  function renderAutoFeed() {
    const stats = state.stats;
    if (!stats) return;
    document.getElementById("autoCountText").textContent = `자동 완료 체크 ${stats.total_auto_done}개`;
    const recent = stats.recent_auto || [];
    const undoBtn = document.getElementById("btnUndoAuto");
    undoBtn.disabled = recent.length === 0;

    const feed = document.getElementById("autoFeed");
    if (recent.length === 0) {
      feed.innerHTML = `<div class="feed-empty">탐색 중 이미 완료한 키보 퍼즐을 지나갈 때 자동 완료 체크 (12~43m에서 반응 없음 또는 ✓ 표시)</div>`;
      return;
    }
    feed.replaceChildren();
    for (const r of recent.slice(0, 8)) {
      const item = document.createElement("div");
      item.className = "feed-item";
      const name = document.createElement("span");
      name.textContent = "✓ " + displayAlias(r.name_ko, r.name);
      const info = document.createElement("span");
      info.style.color = "var(--ink-muted)";
      info.textContent = (r.source === "manual_hotkey" ? "단축키" : "자동")
        + (r.distance_m != null ? " · " + r.distance_m + "m" : "");
      item.append(name, info);
      feed.append(item);
    }
  }

  function showToast(t) {
    const stack = document.getElementById("toastStack");
    const div = document.createElement("div");
    div.className = `toast-pill ${t.kind || ""}`;
    div.textContent = `${errorDisplayText(displayAlias(t.title_ko, t.title))} · ${errorDisplayText(displayAlias(t.detail_ko, t.detail))}`;
    stack.appendChild(div);
    setTimeout(() => div.remove(), 4000);
  }

  async function refreshLive() {
    const requestedArea = state.currentAreaId;
    const requestedGpsVersion = state.knownGpsVersion;
    const knownVer = state.loadedAreaId === requestedArea ? state.knownVersion : -1;
    const seq = ++state.reqSeq;

    try {
      const resp = await window.StarAtlasLocalFetch(`/api/live?area_id=${requestedArea}&known_version=${knownVer}`, { cache: "no-store" });
      const data = await resp.json();
      if (seq < state.reqSeq) return; // Drop stale out-of-order response!

      const v = data.vision;
      state.vision = v;
      if (data.app_version) state.appVersion = data.app_version;
      syncWebUpdateUi(data.update_available || null);
      document.getElementById("activeProfile").textContent = data.profile_name;
      if (state.profileRevision !== data.profile_revision) {
        if (workshop.draft && workshop.draft.revision !== data.profile_revision) closeUpload();
        kibo.element = "";
        byId("kiboSearch").value = "";
        state.profileRevision = data.profile_revision;
        closePoiCard();
        state.hoveredPoi = null;
        clearTimeout(searchTimer);
        document.getElementById("searchInput").value = data.filters.search_query || "";
        document.getElementById("searchClear").style.display = data.filters.search_query ? "block" : "none";
      }
      if (data.gps && (state.knownGpsVersion === requestedGpsVersion || data.gps.gps_version >= state.knownGpsVersion)) {
        const prevGpsVer = state.knownGpsVersion;
        state.gps = data.gps;
        if (data.gps.gps_version !== prevGpsVer) {
          state.knownGpsVersion = data.gps.gps_version;
          renderGpsPanel();
        } else if (v.player_known && state.gps.active) {
          renderGpsPanel();
        }
      }

      // Auto-follow game area change cleanly without installing wrong-area POIs!
      if (
        state.followVisionArea &&
        v.window_found &&
        v.active_area_id !== state.currentAreaId &&
        state.areaMap[v.active_area_id]
      ) {
        switchArea(v.active_area_id, false);
        fitCurrentArea();
        return refreshLive();
      }

      if (data.area_id === state.currentAreaId && !data.unchanged) {
        state.pois = data.pois || [];
        state.stats = data.stats || state.stats;
        state.filters = data.filters || state.filters;
        state.loadedAreaId = data.area_id;
        state.knownVersion = data.state_version;
        if (state.selectedPoi?.display_species) {
          const updated = state.pois.find(p => p.id === state.selectedPoi.id);
          if (updated) openPoiCard(updated);
          else closePoiCard();
        }

        for (const key of [
          "overlay_enabled",
          "overlay_bigmap_enabled",
          "overlay_minimap_gps_enabled",
          "minimap_lane_enabled",
          "star_compass_enabled",
          "special_kibo_radar_enabled",
        ]) {
          const el = document.getElementById(key);
          if (el) el.checked = Boolean(state.filters[key]);
        }
        const laneSlider = document.getElementById("minimap_lane_opacity");
        if (laneSlider && state.filters.minimap_lane_opacity != null) {
          laneSlider.value = state.filters.minimap_lane_opacity;
          const out = document.getElementById("laneOpacityOut");
          if (out) out.value = `${Math.round(Number(state.filters.minimap_lane_opacity) * 100)}%`;
        }
        document.getElementById("chkRoutes").checked = state.filters.show_routes;
        document.getElementById("chkHideDone").checked = state.filters.hide_done;
        document.getElementById("chkAutoPuzzle").checked = state.filters.auto_verify_kibo_puzzle;
        const chkCW = document.getElementById("chkAutoChestWumi");
        if (chkCW) chkCW.checked = state.filters.auto_verify_chest_wumi !== false;
        document.getElementById("chkAutoAstra").checked = state.filters.auto_verify_astraxiom;
        for (const control of moduleControls) {
          if (control.type === "checkbox") control.checked = Boolean(state.filters[control.id]);
          else control.value = state.filters[control.id];
          if (control.type === "range") control.oninput();
          if (control.id === "gps_follow_mode") syncFollowSeg(control.value);
        }

        renderFilterChips();
        renderAutoFeed();
      }

      refreshFootprint(data);
      const badge = document.getElementById("liveBadge");
      const modeTxt = document.getElementById("liveModeText");
      if (!state.filters.overlay_enabled) {
        badge.className = "live-badge idle";
        modeTxt.textContent = "지도 지점 표시 일시 정지";
      } else if (!v.window_found) {
        badge.className = "live-badge idle";
        modeTxt.textContent = "아주르 프로밀리아 게임 창 대기 중";
      } else if (v.mode === "big_map") {
        badge.className = "live-badge bigmap";
        modeTxt.textContent = v.big_map_view && v.big_map_view.is_moving ? "큰 지도 부드럽게 추적 중" : "큰 지도 위치 고정 중";
      } else if (v.mode === "overworld") {
        badge.className = "live-badge";
        modeTxt.textContent = "미니맵 화면 인식 중";
      } else {
        badge.className = "live-badge idle";
        modeTxt.textContent = "데스크톱 게임 창 연결됨";
      }

      const areaObj = state.areaMap[state.currentAreaId];
      document.getElementById("telemetryArea").textContent = areaDisplayName(areaObj);
      if (v.player_known && v.active_area_id === state.currentAreaId) {
        document.getElementById("telemetryCoord").textContent = `캐릭터 (${v.player_wx}, ${v.player_wz})`;
      }

      for (const t of v.recent_toasts || []) {
        if (!state.seenToastIds.has(t.id)) {
          state.seenToastIds.add(t.id);
          showToast(t);
        }
      }

      requestRender();
    } catch (_e) {
      // Transient reload guard
    }
  }

  // Presentation metadata only; never substitute application identity or filter keys.
  function localizedBootMeta(boot) {
    const name = [boot.app_display_name, boot.app_short_display_name]
      .find(value => typeof value === "string" && value.trim());
    const notes = [boot.release_notes_ko, boot.release_notes]
      .find(value => typeof value === "string" && value.trim());
    return { name: name ? name.trim() : "StarAtlas", releaseNotes: notes || "" };
  }

  function syncWebUpdateUi(updateInfo) {
    state.updateAvailable = updateInfo || null;
    const banner = document.getElementById("webUpdateBanner");
    const verBadge = document.getElementById("webVerBadge");
    if (verBadge && state.appVersion) {
      verBadge.textContent = state.appVersion;
      verBadge.classList.toggle("has-update", Boolean(state.updateAvailable));
    }
    if (!banner) return;
    if (state.updateAvailable && state.updateAvailable.version) {
      const info = state.updateAvailable;
      const firstLine = (displayAlias(info.changelog_ko, info.changelog) || "")
        .split("\n")
        .map((s) => s.replace(/^[•\-*\s]+/, "").trim())
        .find(Boolean);
      document.getElementById("webUpdateTitle").textContent = `★ 새 버전 발견 ${info.version}`;
      document.getElementById("webUpdateHint").textContent = firstLine || "클릭하여 업데이트 내용을 확인하고 최신 버전 받기";
      banner.hidden = false;
      if (!state.autoOpenedUpdateUrl && new URLSearchParams(window.location.search).get("update") === "1") {
        state.autoOpenedUpdateUrl = true;
        openWebUpdateModal("update");
      }
    } else {
      banner.hidden = true;
    }
  }

  function openWebUpdateModal(preferMode = "auto") {
    const backdrop = document.getElementById("webUpdateBackdrop");
    const modal = document.getElementById("webUpdateModal");
    if (!backdrop || !modal) return;
    const info = state.updateAvailable;
    const isUpdate = Boolean(info && info.version && preferMode !== "history");
    modal.classList.toggle("is-update", isUpdate);
    const heading = document.getElementById("webModalHeading");
    const sub = document.getElementById("webModalSub");
    const body = document.getElementById("webModalBody");
    const dlBtn = document.getElementById("btnWebDownloadUpdate");
    const dismissBtn = document.getElementById("btnDismissUpdateModal");
    const checkBtn = document.getElementById("btnManualCheckUpdate");
    const statusEl = document.getElementById("webCheckStatus");
    if (statusEl) statusEl.textContent = "";

    if (isUpdate) {
      heading.textContent = `★ 새 버전 발견 ${info.version}`;
      sub.textContent = `현재 버전 ${state.appVersion || ""} · 최신 수정 사항과 기능을 이용하려면 업데이트를 권장합니다`;
      body.textContent = displayAlias(info.changelog_ko, info.changelog) || "새 버전이 출시되었습니다. 아래의 「새 버전 다운로드」를 클릭하세요.";
      dlBtn.href = info.download_url || "#";
      dlBtn.hidden = !info.download_url;
      dismissBtn.textContent = "나중에";
      checkBtn.hidden = true;
    } else {
      heading.textContent = `업데이트 기록 (현재 ${state.appVersion || ""})`;
      sub.textContent = "오프라인 내장 버전 기록 · 아래에서 새 버전을 직접 확인할 수도 있습니다";
      body.textContent = state.releaseNotes || `${state.appVersion || ""} 업데이트 설명이 아직 없습니다.`;
      dlBtn.hidden = true;
      dismissBtn.textContent = "확인";
      checkBtn.hidden = false;
    }
    backdrop.hidden = false;
  }

  function closeWebUpdateModal() {
    const backdrop = document.getElementById("webUpdateBackdrop");
    if (backdrop) backdrop.hidden = true;
  }
  function syncModeButtons() {
    document.getElementById("btnModeAtlas").classList.toggle("active", state.viewMode === "atlas");
    document.getElementById("btnModeOverlay").classList.toggle("active", state.viewMode === "overlay");
  }

  async function workshopApi(path, method = "GET", payload) {
    const options = { method, cache: "no-store" };
    if (payload) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(payload);
    }
    let response, data;
    try {
      response = await window.StarAtlasLocalFetch("/api/workshop/" + path, options);
      data = await response.json();
    } catch {
      throw new Error("창작마당에 연결할 수 없습니다. 로컬 서비스와 네트워크를 확인한 후 다시 시도하세요");
    }
    if (!response.ok || data.ok !== true) {
      const error = new Error(errorDisplayText(displayAlias(data.error_ko, data.error) || displayAlias(data.detail_ko, data.detail)) || "창작마당 요청 실패. 다시 시도하세요");
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function closeWorkshopPreview(restore = true) {
    ++workshop.detailRequest;
    cancelAnimationFrame(workshop.cameraFrame);
    workshop.preview = null;
    byId("wsPreviewBar").hidden = true;
    document.querySelectorAll(".ws-card.selected").forEach(card => card.classList.remove("selected"));
    const view = workshop.previousView;
    workshop.previousView = null;
    if (restore && view) {
      switchArea(view.area, false);
      Object.assign(state, view.camera);
      syncModeButtons();
    }
    requestRender();
  }

  function setPane(pane) {
    if (workshop.pane === "workshop" && pane !== "workshop") {
      ++workshop.listRequest;
      clearTimeout(workshop.searchTimer);
      closeWorkshopPreview();
    }
    workshop.pane = pane;
    const online = pane === "workshop";
    document.querySelector(".workspace").classList.toggle("workshop-mode", online);
    byId("controlRail").scrollTop = 0;
    byId("railTitle").textContent = online ? state.appDisplayName + " · 공유 경로 창작마당" : state.appDisplayName;
    byId("filterPane").hidden = pane !== "filters";
    document.querySelector(".auto-box").hidden = pane !== "filters";
    byId("gpsPanel").hidden = pane !== "routes";
    byId("workshopPane").hidden = !online;
    document.querySelectorAll("[data-pane]").forEach(tab => {
      const active = tab.dataset.pane === pane;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    if (online) {
      const drawerEl = document.getElementById("overlaySettingsDrawer");
      const gearBtn = document.getElementById("btnOverlayDrawer");
      if (drawerEl && !drawerEl.hidden) {
        drawerEl.hidden = true;
        if (gearBtn) gearBtn.setAttribute("aria-expanded", "false");
      }
      setGpsDrawMode(false);
      closePresetSegments();
      closePoiCard();
      if (workshop.access !== "off") readWorkshopList();
    }
  }

  function chip(group, label, pressed, action) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.setAttribute("aria-pressed", String(pressed));
    button.onclick = action;
    group.appendChild(button);
    return button;
  }

  function buildWorkshopFilters() {
    function addFilter(group, label, key, value) {
      chip(group, label, workshop[key] === value, event => {
        workshop[key] = value;
        for (const b of group.children) b.setAttribute("aria-pressed", String(b === event.currentTarget));
        readWorkshopList();
      });
    }
    const areas = byId("wsAreas"), tags = byId("wsTags");
    addFilter(areas, "전체 지도", "area", "all");
    for (const area of state.areas) addFilter(areas, areaDisplayName(area), "area", String(area.area_id));
    addFilter(tags, "전체", "tag", "all");
    for (const tag of workshop.rules.tags) addFilter(tags, workshopTagDisplayName(tag), "tag", tag);
  }

  function listStatus(message, retry) {
    byId("wsFeedback").hidden = !message && !retry;
    byId("wsStatus").textContent = message;
    byId("wsStatus").hidden = !message;
    byId("wsRetry").hidden = !retry;
    byId("wsRetry").onclick = retry || null;
  }

  function addRouteCard(route) {
    const card = document.createElement("article");
    card.className = "ws-card";
    const id = String(route.id);
    card.dataset.id = id;
    const title = document.createElement("button");
    title.type = "button";
    title.className = "ws-card-title";
    const localized = publicWorkshopDisplay(route);
    title.textContent = localized.title;
    title.title = route.title;
    const summary = document.createElement("p");
    summary.textContent = localized.summary;
    const actions = document.createElement("div");
    actions.className = "ws-card-actions";
    if (localized.translated) {
      const original = document.createElement("button");
      original.type = "button";
      original.className = "ws-original";
      original.textContent = "원문 보기";
      original.setAttribute("aria-pressed", "false");
      original.onclick = event => {
        event.stopPropagation();
        const showingOriginal = original.getAttribute("aria-pressed") !== "true";
        original.setAttribute("aria-pressed", String(showingOriginal));
        original.textContent = showingOriginal ? "한국어 보기" : "원문 보기";
        title.textContent = showingOriginal ? route.title : localized.title;
        summary.textContent = showingOriginal ? route.summary : localized.summary;
      };
      actions.append(original);
    }
    if (localized.untranslated) {
      const pending = document.createElement("span");
      pending.className = "ws-original-note";
      pending.textContent = localized.translated ? "일부 원문" : "번역 미등록 · 원문";
      actions.append(pending);
    }
    const bottom = document.createElement("div");
    bottom.className = "ws-card-bottom";
    const meta = document.createElement("small");
    const routeArea = state.areaMap[route.area_id];
    const areaLabel = routeArea && routeArea.name === route.area_name ? areaDisplayName(routeArea) : route.area_name;
    meta.textContent = [areaLabel, route.stop_count + "개 지점", route.author,
      Number(route.downloads).toLocaleString("ko-KR") + "회 다운로드"].join(" · ");
    const load = document.createElement("button");
    load.type = "button"; load.className = "ws-secondary"; load.textContent = "경로 안내 불러오기";
    load.disabled = workshop.loadingId !== null;
    load.onclick = event => { event.stopPropagation(); loadWorkshopRoute(id); };
    card.onclick = () => previewWorkshopRoute(id);
    actions.append(load);
    bottom.append(meta, actions);
    card.append(title);
    if (route.summary) card.append(summary);
    card.append(bottom);
    byId("wsCards").append(card);
  }

  async function readWorkshopList(append = false) {
    if (workshop.pane !== "workshop" || workshop.access === "off") return;
    clearTimeout(workshop.searchTimer);
    const seq = ++workshop.listRequest;
    if (!append) {
      closeWorkshopPreview();
      byId("wsCards").replaceChildren();
      byId("wsCards").parentElement.scrollTop = 0;
    }
    const page = append ? workshop.page + 1 : 1;
    byId("wsMore").hidden = true;
    listStatus("창작마당 경로 불러오는 중…");
    const query = new URLSearchParams({ area: workshop.area, tag: workshop.tag, q: byId("wsSearch").value.trim(),
      sort: byId("wsSort").value, page, limit: 20 });
    try {
      const data = await workshopApi("routes?" + query);
      if (seq !== workshop.listRequest) return;
      data.items.forEach(addRouteCard);
      workshop.page = page;
      listStatus(byId("wsCards").childElementCount ? "" : "경로를 찾지 못했습니다. 다른 지역, 태그 또는 검색어를 이용해 보세요.");
      byId("wsMore").hidden = !data.has_more;
    } catch (error) {
      if (seq === workshop.listRequest) listStatus(error.message, () => readWorkshopList(append));
    }
  }

  async function previewWorkshopRoute(id) {
    if (workshop.access === "off") return;
    const seq = ++workshop.detailRequest;
    listStatus("경로 상세 정보 불러오는 중…");
    try {
      const { route } = await workshopApi("routes/" + encodeURIComponent(id));
      if (seq !== workshop.detailRequest) return;
      if (!workshop.previousView) {
        const { camLeft, camTop, camZoom, viewMode, followVisionArea } = state;
        workshop.previousView = { area: state.currentAreaId, camera: { camLeft, camTop, camZoom, viewMode, followVisionArea } };
      }
      switchArea(route.area_id, true);
      state.followVisionArea = false;
      workshop.preview = route;
      const title = byId("wsPreviewTitle");
      title.textContent = "미리보기: " + publicWorkshopDisplay(route).title + " (" + route.stops.length + "개 지점)";
      title.title = route.title;
      byId("wsPreviewBar").hidden = false;
      document.querySelectorAll(".ws-card").forEach(card => card.classList.toggle("selected", card.dataset.id === id));
      framePreset(route.stops.map(p => [p.x, p.y]), false, true);
      listStatus("");
    } catch (error) {
      if (seq === workshop.detailRequest) listStatus(error.message, () => previewWorkshopRoute(id));
    }
  }

  async function loadWorkshopRoute(id) {
    if (workshop.access === "off" || workshop.loadingId !== null) return;
    workshop.loadingId = id;
    const setBusy = busy => {
      byId("wsLoad").disabled = busy;
      document.querySelectorAll(".ws-card .ws-secondary").forEach(b => { b.disabled = busy; });
    };
    setBusy(true);
    const revision = state.profileRevision;
    try {
      const result = await workshopApi("routes/" + encodeURIComponent(id) + "/load?profile_revision=" + revision, "POST");
      if (state.profileRevision !== revision) return;
      state.gps = result.gps;
      state.knownGpsVersion = result.gps.gps_version;
      if (workshop.pane === "workshop") {
        closeWorkshopPreview(false);
        setPane("routes");
        switchArea(result.gps.area_id, true);
        framePreset(result.gps.waypoints.map(p => [p.npx, p.npy]));
      }
      renderGpsPanel();
      showToast({ title: "미니맵 경로 불러오기 완료", detail: routeDisplayName(result.gps.route_id, result.gps.route_name, result.gps.preset_origin, result.gps.area_id) + " · 첫 지점부터 안내" });
    } catch (error) {
      showToast({ title: "경로 불러오기 실패", detail: error.message });
      if (workshop.pane === "workshop") listStatus(error.message, () => loadWorkshopRoute(id));
    } finally {
      workshop.loadingId = null;
      setBusy(false);
    }
  }

  function insideWorkshopMap(area, stop) {
    if (!area || !Number.isFinite(stop.x) || !Number.isFinite(stop.y) ||
        stop.x < 0 || stop.x >= area.width || stop.y < 0 || stop.y >= area.height) return false;
    const points = area.boundary_z7;
    const offset = area.area_id === 200000 ? 3072 : 0;
    const x = Math.fround(stop.x + offset), y = Math.fround(stop.y + offset);
    let inside = false;
    for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
      const [ax, ay] = points[j], [bx, by] = points[i];
      const cross = (x - ax) * (by - ay) - (y - ay) * (bx - ax);
      if (cross === 0 && x >= Math.min(ax, bx) && x <= Math.max(ax, bx)
          && y >= Math.min(ay, by) && y <= Math.max(ay, by)) return false;
      if ((ay > y) !== (by > y) && x < (bx - ax) * (y - ay) / (by - ay) + ax) inside = !inside;
    }
    return inside;
  }

  function uploadFields() {
    return { title: byId("wsTitle").value.trim(), author: byId("wsAuthor").value.trim(),
      summary: byId("wsSummary").value.trim(), tags: [...byId("uploadTags").querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.rawTag) };
  }

  function validateUpload() {
    const draft = workshop.draft;
    if (!draft) return false;
    const fields = uploadFields();
    let message = draft.boundaryError || "";
    for (const [name, [label, min, max]] of Object.entries(workshop.rules.fields)) {
      if (message) break;
      const value = fields[name], length = Array.from(value).length;
      if (length < min || length > max) {
        message = errorDisplayText(label) + "은(는) " + min + "~" + max + "자여야 합니다";
        break;
      }
      const compact = value.normalize("NFKC").toLowerCase().replace(/。/g, ".").replace(/[\s\p{Cf}]/gu, "");
      const rule = workshop.rules.content.find(([pattern]) => pattern.test(compact));
      if (rule) message = errorDisplayText(label) + ": " + errorDisplayText(rule[1]);
      else if (/[\p{Cc}\p{Cf}\p{Cs}]/u.test(value.replace(/\n/g, ""))) message = errorDisplayText(label) + "에 보이지 않는 문자가 포함되어 있습니다";
    }
    if (!message && workshop.quota?.remaining === 0) message = "오늘 업로드 가능 횟수를 모두 사용했습니다. 내일 다시 시도하세요";
    message = draft.error || message;
    byId("wsValidation").textContent = message || "✓ 지도 경계 자동 검증 · 금칙어와 외부 링크 필터링 완료";
    byId("wsValidation").classList.toggle("error", Boolean(message));
    byId("wsPublish").disabled = Boolean(message) || !workshop.quota || workshop.publishing;
    return !byId("wsPublish").disabled;
  }

  async function readQuota() {
    if (workshop.access !== "share") return;
    const draft = workshop.draft;
    if (!draft) return;
    draft.error = "";
    workshop.quota = null;
    byId("wsQuota").textContent = "오늘 업로드 가능 횟수 확인 중…";
    byId("retryQuota").hidden = true;
    validateUpload();
    try {
      const quota = await workshopApi("quota");
      if (workshop.draft !== draft) return;
      workshop.quota = quota;
      byId("wsQuota").textContent = "오늘 남은 횟수 " + quota.remaining + "/" + quota.daily_limit + "회";
    } catch (error) {
      if (workshop.draft !== draft) return;
      byId("wsQuota").textContent = "업로드 가능 횟수를 확인할 수 없습니다";
      byId("retryQuota").hidden = false;
      draft.error = error.message;
    }
    validateUpload();
  }

  function closeUpload() {
    workshop.draft = null;
    byId("uploadForm").hidden = true;
    byId("openUpload").focus();
  }

  function openUpload() {
    if (workshop.access !== "share") return;
    if (workshop.draft) { byId("wsTitle").focus(); return; }
    const gps = state.gps;
    if (!gps || gps.waypoints.length < 2 || gps.preset_origin || gps.route_name.startsWith("预设·") || gps.route_id.startsWith("workshop_")) {
      setPane("routes");
      showToast({ title: "먼저 내 경로를 만들어 주세요", detail: "「내 경로」에서 「경로 그리기」를 클릭하고 지점을 2개 이상 추가하면 업로드할 수 있습니다" });
      return;
    }
    const stops = gps.waypoints.map(p => ({ x: p.native_px, y: p.native_py }));
    const area = state.areaMap[gps.area_id];
    const outside = stops.findIndex(p => !insideWorkshopMap(area, p));
    workshop.draft = { source_route_id: gps.route_id, area_id: gps.area_id, stops, revision: state.profileRevision,
      boundaryError: stops.length > 200 ? "경로는 최대 200개 지점까지 게시할 수 있습니다" : outside >= 0 ? "" + (outside + 1) + "번 지점이 지도 경계를 벗어났습니다" : "" };
    byId("uploadForm").reset();
    byId("wsTitle").value = gps.route_name;
    try { byId("wsAuthor").value = localStorage.getItem("workshopNickname") || ""; } catch { /* Optional local storage. */ }
    byId("uploadTags").replaceChildren();
    for (const tag of workshop.rules.tags) {
      const tagButton = chip(byId("uploadTags"), workshopTagDisplayName(tag), false, e => {
        const b = e.currentTarget;
        b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true"));
        validateUpload();
      });
      tagButton.dataset.rawTag = tag;
    }
    byId("uploadForm").hidden = false;
    if (workshop.preview) framePreset(workshop.preview.stops.map(p => [p.x, p.y]), false, true);
    byId("wsTitle").focus();
    readQuota();
  }

  async function publishRoute(event) {
    event.preventDefault();
    if (workshop.access !== "share" || !validateUpload()) return;
    const draft = workshop.draft, fields = uploadFields();
    workshop.publishing = true;
    byId("wsPublish").textContent = "게시 중…";
    validateUpload();
    try {
      await workshopApi("routes?profile_revision=" + draft.revision, "POST",
        { ...fields, source_route_id: draft.source_route_id, area_id: draft.area_id, stops: draft.stops });
      if (workshop.draft === draft) closeUpload();
      showToast({ title: "경로 게시 완료", detail: fields.title });
      if (workshop.pane === "workshop") readWorkshopList();
    } catch (error) {
      if (workshop.draft !== draft) return;
      draft.error = error.message;
      if (error.status === 429) {
        workshop.quota.remaining = 0;
        byId("wsQuota").textContent = "오늘 남은 횟수 0/" + workshop.quota.daily_limit + "회";
      }
      byId("retryQuota").hidden = false;
    } finally {
      workshop.publishing = false;
      byId("wsPublish").textContent = "게시하기";
      validateUpload();
    }
  }

  function initWorkshop(rules, boot) {
    workshop.access = ["off", "public", "share"].includes(boot.workshop_access) ? boot.workshop_access : "off";
    workshop.rules = { ...rules, content: rules.content.map(([p, reason]) => [new RegExp(p, "u"), reason]) };
    const publicEnabled = workshop.access !== "off";
    const shareEnabled = workshop.access === "share";
    byId("openUpload").hidden = !shareEnabled;
    byId("openUpload").disabled = !shareEnabled;
    byId("uploadForm").hidden = true;
    document.querySelector("#workshopPane .ws-search-row").hidden = !publicEnabled;
    byId("wsAreas").hidden = !publicEnabled;
    byId("wsTags").hidden = !publicEnabled;
    byId("wsAccessNote").textContent = workshop.access === "off"
      ? "창작마당이 꺼져 있습니다. PC 앱 설정에서 공개 경로 조회 또는 경로 공유를 허용한 뒤 페이지를 새로고침하세요. 오프라인 지도는 계속 이용할 수 있습니다."
      : workshop.access === "public"
        ? "공개 경로 조회만 허용됨. 서버에 검색어와 접속 IP가 전달됩니다. 내 경로 업로드와 작성자 관리는 꺼져 있습니다."
        : "공개 조회 및 경로 공유 허용됨. 서버에 검색어와 접속 IP가 전달됩니다. 경로 공유 및 작성자 관리 시 설치 식별자와 직접 입력한 경로·작성자 정보가 전달될 수 있습니다.";
    byId("wsAccessNote").hidden = false;
    if (publicEnabled) buildWorkshopFilters();
    if (shareEnabled && window.XingtuWorkshopAuthorModule) {
      workshop.authorCtrl = window.XingtuWorkshopAuthorModule.mount({
        boot,
        rules,
        state,
        errorDisplayText,
        onPreview: (id) => previewWorkshopRoute(String(id)),
        onToast: showToast,
        onBackToAll: () => readWorkshopList(),
      });
    }
    const tabs = [...document.querySelectorAll("[data-pane]")];
    tabs.forEach((button, i) => {
      button.onclick = () => setPane(button.dataset.pane);
      button.onkeydown = event => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const idx = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 :
          (i + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        tabs[idx].focus();
        tabs[idx].click();
      };
    });
    byId("wsSearch").oninput = () => {
      ++workshop.listRequest;
      clearTimeout(workshop.searchTimer);
      workshop.searchTimer = setTimeout(() => readWorkshopList(), 230);
    };
    byId("wsSort").onchange = () => readWorkshopList();
    byId("wsMore").onclick = () => readWorkshopList(true);
    byId("closePreview").onclick = () => closeWorkshopPreview();
    byId("wsLoad").onclick = () => { if (workshop.preview) loadWorkshopRoute(String(workshop.preview.id)); };
    byId("openUpload").onclick = openUpload;
    byId("closeUpload").onclick = closeUpload;
    byId("retryQuota").onclick = readQuota;
    byId("uploadForm").oninput = () => {
      if (workshop.quota) workshop.draft.error = "";
      validateUpload();
    };
    byId("wsAuthor").onchange = () => {
      try { localStorage.setItem("workshopNickname", byId("wsAuthor").value.trim()); } catch { /* Optional. */ }
    };
    byId("uploadForm").onsubmit = publishRoute;
    const params = new URLSearchParams(location.search);
    const initialPane = params.get("tab") === "workshop"
      ? "workshop"
      : params.get("guide") === "gps"
        ? "routes"
        : "filters";
    setPane(initialPane);
  }

  let searchTimer = null;
  async function init() {
    resizeCanvas();
    const bootResp = await window.StarAtlasLocalFetch("/api/bootstrap", { cache: "no-store" });
    const boot = await bootResp.json();
    state.featureModules = boot.feature_modules || {};
    if (state.featureModules.route_segments) {
      byId("btnGpsBreak").hidden = false;
      byId("btnGpsBreak").onclick = () => changeRoute("segment/break", {
        enabled: !state.gps.segment_break_pending, gps_version: state.knownGpsVersion,
      });
    }
    if (state.featureModules.route_editing) {
      drawingTab = crypto.randomUUID();
      byId("btnGpsRename").hidden = false;
      byId("btnGpsRename").onclick = () => {
        const gps_version = state.knownGpsVersion;
        const name = window.prompt("경로 이름 (1~30자)", state.gps.route_name);
        if (name !== null) return changeRoute("rename", { name, gps_version });
      };
      byId("gpsDrawStatus").querySelector("span").textContent =
        "좌클릭: 지점 추가 · 드래그: 지점 이동 · 우클릭: 지점 삭제, 빈 곳에서 되돌리기 · Alt+연결선 클릭: 지점 삽입 · Shift 누르기: 위치 맞춤";
      byId("gpsGuideBanner").querySelector("span").textContent =
        "지점을 고른 후 「경로 그리기」를 클릭하고 지도에 경유 지점을 추가하세요. 「경로 그리기 완료」를 클릭한 후 게임으로 돌아가 미니맵 안내선을 따라가세요.";
      setInterval(() => { if (state.gpsDrawMode && !document.hidden) syncDrawing(true); }, 10000);
      document.addEventListener("visibilitychange", () => {
        if (state.gpsDrawMode) syncDrawing(!document.hidden);
      });
      window.addEventListener("pagehide", () => { if (state.gpsDrawMode) syncDrawing(false); });
    }
    if (state.featureModules.route_reverse) {
      byId("btnGpsReverse").hidden = false;
      byId("btnGpsReverse").onclick = () => {
        if (state.previewRoute) closePresetSegments();
        return changeRoute("reverse");
      };
    }
    state.areas = boot.areas || [];
    for (const a of state.areas) state.areaMap[a.area_id] = a;
    state.filterGroups = boot.filter_groups || [];
    for (const g of state.filterGroups) state.groupMeta[g.id] = g;
    state.filters = boot.filters;
    state.featureModules = boot.feature_modules;
    initModuleControls(boot.feature_modules);
    state.stats = boot.stats;
    state.detectRadiusM = boot.minimap_detect_radius_m;
    state.appVersion = boot.app_version || "";
    const displayMeta = localizedBootMeta(boot);
    state.appDisplayName = displayMeta.name;
    state.releaseNotes = displayMeta.releaseNotes;
    document.title = state.appDisplayName + " · 지도";
    byId("railTitle").textContent = state.appDisplayName;
    syncWebUpdateUi(boot.update_available || null);
    state.laneHalfWidthM = boot.lane_half_width_m;
    initDetectRange(boot);
    initKiboBrowser(boot.kibo_species_by_area || {});
    initCollectBrowser(boot.collect_items_by_area || {});

    buildAreaTabs();
    populateGpsPresetRoutes();
    syncModeButtons();
    renderFilterChips();
    renderAutoFeed();
    renderGpsPanel();
    await refreshLive();
    initWorkshop(boot.workshop_rules, boot);

    if (state.viewMode === "overlay") {
      focusRealisticBigMapZoom();
    } else {
      fitCurrentArea();
    }

    for (const g of state.filterGroups) getIconImage(g.icon);
    getIconImage("game/mapnode_boss_sjbg.png");
    getIconImage("game/mapnode_boss_02.png");
    getIconImage("game/mapnode_godboss_02.png");

    const searchInput = document.getElementById("searchInput");
    const searchClear = document.getElementById("searchClear");
    searchInput.value = state.filters.search_query || "";
    searchClear.style.display = searchInput.value ? "block" : "none";

    searchInput.addEventListener("input", () => {
      searchClear.style.display = searchInput.value ? "block" : "none";
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        pushFilterPatch({ search_query: searchInput.value.trim() });
      }, 180);
    });
    searchClear.onclick = () => {
      searchInput.value = "";
      searchClear.style.display = "none";
      pushFilterPatch({ search_query: "" });
    };

    document.getElementById("btnSelectCore").onclick = () => {
      pushFilterPatch({
        active_groups: state.filterGroups.filter((g) => g.default_on).map((g) => g.id),
      });
    };
    document.getElementById("btnClearAll").onclick = () => {
      pushFilterPatch({ active_groups: [], selected_kibo_species: [], selected_collect_items: [] });
    };

    for (const key of [
      "overlay_enabled",
      "overlay_bigmap_enabled",
      "overlay_minimap_gps_enabled",
      "minimap_lane_enabled",
      "star_compass_enabled",
      "special_kibo_radar_enabled",
    ]) {
      const el = document.getElementById(key);
      if (el) el.onchange = (event) => pushFilterPatch({ [key]: event.target.checked });
    }
    const laneOpacityEl = document.getElementById("minimap_lane_opacity");
    if (laneOpacityEl) {
      laneOpacityEl.oninput = () => {
        const out = document.getElementById("laneOpacityOut");
        if (out) out.value = `${Math.round(Number(laneOpacityEl.value) * 100)}%`;
      };
      laneOpacityEl.onchange = () => pushFilterPatch({ minimap_lane_opacity: Number(laneOpacityEl.value) });
    }
    const drawerEl = document.getElementById("overlaySettingsDrawer");
    const gearBtn = document.getElementById("btnOverlayDrawer");
    const closeDrawerBtn = document.getElementById("btnCloseOverlayDrawer");
    const setOverlayDrawer = (open) => {
      if (!drawerEl || !gearBtn) return;
      drawerEl.hidden = !open;
      gearBtn.setAttribute("aria-expanded", String(open));
      gearBtn.classList.toggle("active", open);
    };
    if (gearBtn) {
      gearBtn.onclick = () => setOverlayDrawer(Boolean(drawerEl?.hidden));
    }
    if (closeDrawerBtn) {
      closeDrawerBtn.onclick = () => setOverlayDrawer(false);
    }
    window.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        const updBackdrop = document.getElementById("webUpdateBackdrop");
        if (updBackdrop && !updBackdrop.hidden) {
          closeWebUpdateModal();
          return;
        }
      }
      if (ev.key === "Escape" && drawerEl && !drawerEl.hidden) {
        setOverlayDrawer(false);
      }
    });
    const verBadgeBtn = document.getElementById("webVerBadge");
    const webUpdateBannerBtn = document.getElementById("webUpdateBanner");
    const closeUpdateModalBtn = document.getElementById("btnCloseUpdateModal");
    const dismissUpdateModalBtn = document.getElementById("btnDismissUpdateModal");
    const manualCheckBtn = document.getElementById("btnManualCheckUpdate");
    const updBackdropEl = document.getElementById("webUpdateBackdrop");
    if (verBadgeBtn) {
      verBadgeBtn.onclick = () => openWebUpdateModal(state.updateAvailable ? "update" : "history");
    }
    if (webUpdateBannerBtn) {
      webUpdateBannerBtn.onclick = () => openWebUpdateModal("update");
    }
    if (closeUpdateModalBtn) closeUpdateModalBtn.onclick = closeWebUpdateModal;
    if (dismissUpdateModalBtn) dismissUpdateModalBtn.onclick = closeWebUpdateModal;
    if (updBackdropEl) {
      updBackdropEl.onclick = (ev) => {
        if (ev.target === updBackdropEl) closeWebUpdateModal();
      };
    }
    if (manualCheckBtn) {
      manualCheckBtn.onclick = async () => {
        const statusEl = document.getElementById("webCheckStatus");
        manualCheckBtn.disabled = true;
        if (statusEl) statusEl.textContent = "새 버전 확인 중…";
        try {
          const resp = await window.StarAtlasLocalFetch("/api/update/check", { method: "POST", cache: "no-store" });
          const res = await resp.json();
          syncWebUpdateUi(res.update_available || null);
          if (res.status === "available" && res.update_available) {
            openWebUpdateModal("update");
          } else if (res.status === "current") {
            if (statusEl) statusEl.textContent = `최신 버전입니다 (${res.current_version || state.appVersion})`;
          } else if (res.status === "disabled") {
            if (statusEl) statusEl.textContent = "설정에서 업데이트 확인이 꺼져 있습니다";
          } else {
            if (statusEl) statusEl.textContent = "확인 실패. 잠시 후 다시 시도하세요";
          }
        } catch {
          if (statusEl) statusEl.textContent = "확인 실패. 네트워크 연결을 확인하세요";
        } finally {
          manualCheckBtn.disabled = false;
        }
      };
    }
    const initParams = new URLSearchParams(window.location.search);
    if (initParams.get("update") === "1" && !state.updateAvailable) {
      openWebUpdateModal("history");
    }
    if (initParams.get("drawer") === "1" && initParams.get("tab") !== "workshop") {
      setOverlayDrawer(true);
    }
    const autoFeedToggle = document.getElementById("btnToggleAutoFeed");
    const autoFeedBox = document.getElementById("autoFeed");
    if (autoFeedToggle && autoFeedBox) {
      autoFeedToggle.onclick = () => {
        const nextOpen = autoFeedBox.hidden;
        autoFeedBox.hidden = !nextOpen;
        autoFeedToggle.setAttribute("aria-expanded", String(nextOpen));
      };
    }
    document.getElementById("chkRoutes").onchange = (e) => pushFilterPatch({ show_routes: e.target.checked });
    document.getElementById("chkHideDone").onchange = (e) => pushFilterPatch({ hide_done: e.target.checked });
    document.getElementById("chkAutoPuzzle").onchange = (e) => pushFilterPatch({ auto_verify_kibo_puzzle: e.target.checked });
    const chkCWInit = document.getElementById("chkAutoChestWumi");
    if (chkCWInit) chkCWInit.onchange = (e) => pushFilterPatch({ auto_verify_chest_wumi: e.target.checked });
    document.getElementById("chkAutoAstra").onchange = (e) => pushFilterPatch({ auto_verify_astraxiom: e.target.checked });

    document.getElementById("btnUndoAuto").onclick = async () => {
      await updateProfile("/api/auto/undo");
    };

    const btnGpsTop = document.getElementById("btnGpsDrawTop");
    const btnGpsSide = document.getElementById("btnGpsDrawSide");
    if (btnGpsTop) btnGpsTop.onclick = () => setGpsDrawMode(!state.gpsDrawMode);
    if (btnGpsSide) btnGpsSide.onclick = () => setGpsDrawMode(!state.gpsDrawMode);
    const btnGpsRestart = document.getElementById("btnGpsRestart");
    if (btnGpsRestart) btnGpsRestart.onclick = () => runGpsAction("restart");
    document.getElementById("btnGpsSkip").onclick = async e => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try { await runGpsAction("skip"); }
      catch { showToast({ title: "경유 지점 건너뛰기 실패", detail: "로컬 서비스를 확인하세요" }); }
      finally { btn.disabled = !state.gps?.active; }
    };
    const btnGpsNew = document.getElementById("btnGpsNew");
    if (btnGpsNew) btnGpsNew.onclick = () => createNewGpsRoute();
    const gpsRouteSel = document.getElementById("gpsRouteSelect");
    if (gpsRouteSel) {
      gpsRouteSel.onchange = (e) => {
        if (e.target.value) switchGpsRoute(e.target.value);
      };
    }
    const btnGpsUndo = document.getElementById("btnGpsUndo");
    if (btnGpsUndo) btnGpsUndo.onclick = () => undoGpsWaypoint();
    const btnGpsClear = document.getElementById("btnGpsClear");
    if (btnGpsClear) btnGpsClear.onclick = () => clearGpsRoute();
    document.getElementById("gpsPresetSelect").onchange = e => choosePreset(e.target.value);
    document.getElementById("btnCloseSegments").onclick = () => {
      closePresetSegments();
      document.getElementById("gpsPresetSelect").focus();
    };
    initGpsGuide();

    document.getElementById("btnModeAtlas").onclick = () => {
      state.viewMode = "atlas";
      syncModeButtons();
      fitCurrentArea();
    };
    document.getElementById("btnModeOverlay").onclick = () => {
      state.viewMode = "overlay";
      syncModeButtons();
      if (!(state.vision && state.vision.big_map_view)) {
        focusRealisticBigMapZoom();
      } else {
        requestRender();
      }
    };
    document.getElementById("btnFitMap").onclick = () => fitCurrentArea();
    const focusPlayer = () => {
      if (state.vision && state.vision.player_known) {
        if (state.vision.active_area_id !== state.currentAreaId) {
          switchArea(state.vision.active_area_id, false);
          refreshLive();
        }
        state.camZoom = 1.35;
        state.camLeft = state.vision.player_npx - (window.innerWidth + 316) * 0.5 / state.camZoom;
        state.camTop = state.vision.player_npy - window.innerHeight * 0.5 / state.camZoom;
        requestRender();
      } else {
        fitCurrentArea();
      }
    };
    document.getElementById("btnFocusPlayer").onclick = focusPlayer;
    document.getElementById("btnFocusPlayerRoute").onclick = focusPlayer;

    window.addEventListener("keydown", async (e) => {
      if (e.key === "Escape" && workshop.draft) { closeUpload(); return; }
      if (e.key === "Escape" && workshop.preview) { closeWorkshopPreview(); return; }
      if (e.key === "Escape" && state.gpsDrawMode) {
        setGpsDrawMode(false);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "z" &&
          !document.activeElement.matches("input, textarea, [contenteditable=true]")) {
        e.preventDefault();
        await updateProfile("/api/auto/undo");
      }
    });

    // Canvas text metrics may change after the local variable font finishes loading.
    if (document.fonts) document.fonts.ready.then(requestRender);
    setInterval(refreshLive, 650);
  }

  init();
})();
