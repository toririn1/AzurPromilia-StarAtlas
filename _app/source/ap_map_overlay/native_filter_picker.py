"""Native local map filter picker, using the existing static browser vocabulary."""
from __future__ import annotations

from dataclasses import dataclass
from collections import defaultdict
import re

from PyQt6.QtCore import Qt, QSignalBlocker
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                             QPushButton, QVBoxLayout)

from .ai_dialog_theme import apply_ai_theme
from .app_meta import STATIC_DIR
from .localization_ko import area_label

FILTERS = {
    "kibo": ("selected_kibo_species", "kibo_species_by_area", "키보 종류 선택"),
    "collect": ("selected_collect_items", "collect_items_by_area", "채집물 종류 선택"),
}


@dataclass(frozen=True)
class FilterRow:
    raw: str
    label: str
    detail: str
    counts: tuple[tuple[int, int], ...]
    words: str

    def count(self, area_id):
        return sum(n for aid, n in self.counts if area_id is None or aid == area_id)


def filter_rows(db, kind):
    """Aggregate the existing per-area species/item counts; never infer families."""
    _, attr, _ = FILTERS[kind]
    by_raw = defaultdict(dict)
    metadata = {}
    for aid, records in getattr(db, attr).items():
        for row in records:
            raw = row.get("name")
            count = row.get("count")
            if not isinstance(raw, str) or not raw or type(count) is not int or count <= 0:
                continue
            by_raw[raw][aid] = count
            metadata.setdefault(raw, row)
    rows = []
    for raw, counts in by_raw.items():
        row = metadata[raw]
        name = row.get("name_ko") or raw
        if re.search(r"[\u3400-\u9fff]", name) and not re.search(r"[\uac00-\ud7af]", name):
            name = name + " (한국어명 미확인)"
        if kind == "kibo":
            detail = " · ".join(str(row[k]) for k in ("no", "e1_ko", "e2_ko") if row.get(k))
        else:
            detail = str(row.get("cat_ko") or "")
        words = " ".join((raw, name, detail, str(row.get("pet_id") or ""))).casefold()
        rows.append(FilterRow(raw, name, detail, tuple(sorted(counts.items())), words))
    return tuple(sorted(rows, key=lambda row: (row.label.casefold(), row.raw)))


class NativeFilterPicker(QDialog):
    def __init__(self, db, kind, selected, *, initial_area=None, parent=None):
        super().__init__(parent)
        self.rows = filter_rows(db, kind)
        self.selected = set(selected)
        self.kind = kind
        _, _, title = FILTERS[kind]
        self.setWindowTitle(title)
        apply_ai_theme(self)
        avail = self.screen().availableGeometry()
        self.setMinimumSize(400, 370)
        self.resize(min(620, avail.width()-20), min(560, avail.height()-30))

        outer = QVBoxLayout(self)
        outer.setSpacing(8)
        heading = QLabel(title); heading.setObjectName("aiHeading")
        outer.addWidget(heading)
        note = QLabel("표시할 종류를 선택한 뒤 적용하세요. 검색이나 지역 변경으로 기존 선택이 지워지지 않습니다.")
        note.setObjectName("aiMuted"); note.setWordWrap(True)
        outer.addWidget(note)

        controls = QHBoxLayout()
        self.area = QComboBox()
        self.area.addItem("모든 지역", None)
        ids = sorted({aid for row in self.rows for aid, _ in row.counts})
        for aid in ids:
            a = db.areas.get(aid)
            self.area.addItem(area_label(aid, a.name) if a is not None else str(aid), aid)
        index = self.area.findData(initial_area)
        self.area.setCurrentIndex(index if index >= 0 else 0)
        self.area.setToolTip("지금 찾아볼 지역만 변경합니다. 선택은 전체 지역에 유지됩니다.")
        self.search = QLineEdit()
        self.area.setAccessibleName("찾아볼 지역")
        self.search.setAccessibleName("지도에 표시할 종류 검색")
        self.search.setPlaceholderText("키보 이름 검색" if kind == "kibo" else "채집물 이름·분류 검색")
        controls.addWidget(self.area, 1); controls.addWidget(self.search, 2)
        outer.addLayout(controls)

        self.selected_only = QCheckBox("선택한 종류만 보기")
        outer.addWidget(self.selected_only)
        bulk = QHBoxLayout()
        self.select_visible_button = QPushButton()
        self.select_visible_button.setObjectName("aiPrimary")
        self.clear_visible_button = QPushButton("현재 목록 해제")
        self.clear_visible_button.setToolTip("현재 목록의 선택만 해제하고, 다른 지역·검색 결과의 선택은 유지합니다.")
        bulk.addWidget(self.select_visible_button, 1)
        bulk.addWidget(self.clear_visible_button)
        outer.addLayout(bulk)
        self.list = QListWidget()
        self.list.setAccessibleName("지도에 표시할 종류 목록")
        self.list.setAlternatingRowColors(False)
        # Explicit list palette/indicator styling; Windows light system palette
        # otherwise supplies white alternate rows to the dark dialog.
        check = (STATIC_DIR / "assets" / "ai_check.svg").as_posix()
        self.list.setStyleSheet("""
            QListWidget { background: #192630; color: #EDF3F6; }
            QListWidget::item { min-height: 25px; padding: 3px 5px; }
            QListWidget::item:selected { background: #397D72; color: #FFFFFF; }
            QListWidget::indicator { width: 15px; height: 15px; border: 1px solid #7F929B;
                                     border-radius: 3px; background: #111D26; }
            QListWidget::indicator:checked { background: #83C1B4; border: 1px solid #D1F0E9;
                                             image: url("@CHECK@"); }
        """.replace("@CHECK@", check))
        outer.addWidget(self.list, 1)
        self.count = QLabel(); self.count.setObjectName("aiCount"); self.count.setWordWrap(True)
        outer.addWidget(self.count)
        info = QLabel("지점 수는 정적 지도 마커 기준입니다. 실제 출현·채집량 또는 진화 계열을 뜻하지 않습니다." if kind == "kibo" else
                      "지점 수는 정적 지도 마커 기준이며 실제 채집 가능 여부는 게임에서 확인하세요.")
        info.setObjectName("aiMuted"); info.setWordWrap(True); outer.addWidget(info)

        buttons = QHBoxLayout()
        self.clear_button = QPushButton("전체 선택 해제")
        self.clear_button.setToolTip("현재 선택한 모든 종류를 임시 해제합니다. 적용 전에는 저장하지 않습니다.")
        self.apply_button = QPushButton("선택 적용"); self.apply_button.setObjectName("aiPrimary")
        self.cancel_button = QPushButton("취소")
        buttons.addWidget(self.clear_button); buttons.addStretch()
        buttons.addWidget(self.cancel_button); buttons.addWidget(self.apply_button)
        outer.addLayout(buttons)

        self.area.currentIndexChanged.connect(self._refresh)
        self.search.textChanged.connect(self._refresh)
        self.selected_only.toggled.connect(self._refresh)
        self.list.itemChanged.connect(self._changed)
        self.select_visible_button.clicked.connect(self._select_visible)
        self.clear_visible_button.clicked.connect(self._clear_visible)
        self.clear_button.clicked.connect(self._clear)
        self.apply_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        self._refresh()

    def selected_values(self):
        return sorted(self.selected)

    def _refresh(self, *_):
        area_id = self.area.currentData()
        terms = self.search.text().strip().casefold().split()
        with QSignalBlocker(self.list):
            self.list.clear()
            for row in self.rows:
                count = row.count(area_id)
                if count <= 0 or not all(t in row.words for t in terms):
                    continue
                if self.selected_only.isChecked() and row.raw not in self.selected:
                    continue
                suffix = f" · {row.detail}" if row.detail else ""
                item = QListWidgetItem(f"{row.label} · {count:,}곳{suffix}")
                item.setData(Qt.ItemDataRole.UserRole, row.raw)
                item.setToolTip(f"{row.label}\n원본 이름: {row.raw}\n지도 지점 {count:,}곳")
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if row.raw in self.selected else Qt.CheckState.Unchecked)
                self.list.addItem(item)
            if self.list.count() == 0:
                empty = QListWidgetItem("이 조건에 일치하는 종류가 없습니다.")
                empty.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(empty)
        self._update_count()

    def _visible_values(self):
        return {raw for i in range(self.list.count())
                if isinstance(raw := self.list.item(i).data(Qt.ItemDataRole.UserRole), str)}

    def _update_count(self):
        visible = self._visible_values()
        hidden = len(self.selected - visible)
        showing_selected = self.selected_only.isChecked()
        self.count.setText(f"현재 목록 {len(visible)}종 · 전체 선택 {len(self.selected)}종" +
                           (f" (현재 목록에 없는 선택 {hidden}종)" if hidden else "") +
                           (" · 추가 선택은 위 체크를 해제하세요." if showing_selected else ""))
        all_regions = self.area.currentData() is None
        unfiltered = all_regions and not self.search.text().strip() and not showing_selected
        self.select_visible_button.setText("선택한 종류만 보는 중" if showing_selected else
                                           f"전체 {len(visible)}종 선택" if unfiltered else
                                           f"현재 목록 {len(visible)}종 모두 선택")
        self.select_visible_button.setToolTip("선택한 종류만 보기 상태에서는 추가 선택할 수 없습니다. 위 체크를 풀어 주세요." if showing_selected else
                                               "현재 검색·지역 목록의 모든 종류를 임시 선택합니다. 다른 선택도 유지됩니다.")
        self.select_visible_button.setEnabled(not showing_selected and bool(visible - self.selected))
        self.clear_visible_button.setEnabled(bool(visible & self.selected))
        self.clear_button.setEnabled(bool(self.selected))
        self.apply_button.setText("선택 적용" if self.selected else "선택 없이 적용")

    def _changed(self, item):
        raw = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(raw, str): return
        if item.checkState() == Qt.CheckState.Checked:
            self.selected.add(raw)
        else:
            self.selected.discard(raw)
        if self.selected_only.isChecked():
            self._refresh()
        else:
            self._update_count()

    def _select_visible(self):
        # Bulk actions change the draft once and never touch the database until Apply.
        if self.selected_only.isChecked():
            return
        self.selected.update(self._visible_values())
        self._refresh()

    def _clear_visible(self):
        self.selected.difference_update(self._visible_values())
        self._refresh()

    def _clear(self):
        self.selected.clear()
        self._refresh()


def edit_native_map_filter(parent, db, kind, initial_area=None):
    """Commit only accepted raw selections through existing profile-safe filter setter."""
    key, _, _ = FILTERS[kind]
    with db.profile_access():
        revision = db.profile_revision
        initial = tuple(db.get_filter_state()[key])
    dialog = NativeFilterPicker(db, kind, initial, initial_area=initial_area, parent=parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    # Do not overwrite a profile or filter changed concurrently via the web UI.
    changed = False
    try:
        with db.profile_access():
            changed = (revision != db.profile_revision or tuple(db.get_filter_state()[key]) != initial)
            if not changed:
                db.update_filters(**{key: dialog.selected_values()})
    except (OSError, ValueError):
        QMessageBox.warning(parent, "지도 표시 설정", "선택을 저장하지 못했습니다. 기존 설정을 확인한 뒤 다시 시도하세요.")
        return False
    if changed:
        QMessageBox.information(parent, "지도 표시 설정", "설정을 다른 곳에서 변경했습니다. 최신 선택으로 다시 열어 주세요.")
        return False
    return True
