"""Native map manual draft. Save exact POIs, never alter or activate existing GPS."""
from pathlib import Path
import os
from PyQt6.QtCore import Qt,QPointF
from PyQt6.QtWidgets import (QHBoxLayout,QVBoxLayout,QLabel,QLineEdit,QListWidget,
    QPushButton,QMessageBox,QWidget,QDialog)
from .native_map_dialog import NativeMapDialog,_known_position
from .easy_route_core import MAX_TARGETS,local_route,selected_points
from .gps_router import native_point_in_bounds
from . import route_catalog as rc
from .shared_route_snapshot import preview_changes,save_snapshot
from .route_save_location import choose_snapshot_parent
from .public_route_catalog_dialog import _catalog_preference,_saved_index,_save_index,PublicRouteCatalogDialog

class NativeRouteEditorDialog(NativeMapDialog):
    def __init__(self,parent,db,gps,engine=None):
        self.draft_ids=[];self.draft_region=None;self.saved_index=None;self.saved_key=None;self.saved_route_id=None
        self.dirty=False;self._ready=False
        super().__init__(parent,db,gps,engine,nearby_enabled=False,destination_enabled=False)
        self.setWindowTitle("직접 경로 만들기")
        self.fit_btn.setText("경로 보기");self.fit_btn.clicked.disconnect();self.fit_btn.clicked.connect(self._fit_draft)
        self.mark_btn.hide()
        self.note.setText("지도에서 지점 선택 → 선택 지점 추가. 2곳 이상을 순서대로 저장하세요. 직선 연결이며 실제 통행은 미확인 · 기존 안내 유지")
        # Keep the canvas in the parent's dedicated body layout. The nearby
        # panel stays hidden/disabled; only the manual draft panel is added.
        middle=self.body_layout
        panel=QWidget();panel.setMinimumWidth(160)
        side=QVBoxLayout(panel);side.setContentsMargins(0,0,0,0);side.setSpacing(5)
        side.addWidget(QLabel("경로 이름"))
        self.title=QLineEdit("직접 만든 경로");self.title.setMaxLength(120);side.addWidget(self.title)
        self.draft_list=QListWidget();self.draft_list.setAccessibleName("이동 순서");side.addWidget(self.draft_list,1)
        self.add_btn=QPushButton("선택 지점 추가");self.add_btn.setEnabled(False);side.addWidget(self.add_btn)
        self.undo_btn=QPushButton("마지막 지점 빼기");self.remove_btn=QPushButton("선택 지점 빼기")
        self.clear_btn=QPushButton("모두 비우기");self.save_btn=QPushButton("경로 저장")
        self.saved_btn=QPushButton("저장한 경로 보기")
        for b in (self.undo_btn,self.remove_btn,self.clear_btn,self.save_btn,self.saved_btn):side.addWidget(b)
        self.saved_btn.setVisible(False);middle.addWidget(panel);middle.setStretchFactor(2,0);middle.setSizes([600,0,220])
        self.add_btn.clicked.connect(self._add)
        self.undo_btn.clicked.connect(self._undo)
        self.remove_btn.clicked.connect(self._remove)
        self.clear_btn.clicked.connect(self._clear)
        self.save_btn.clicked.connect(self._save)
        self.saved_btn.clicked.connect(self._open_saved)
        self.draft_list.currentRowChanged.connect(self._buttons)
        self.title.textChanged.connect(self._title_changed)
        self._ready=True;self._buttons()
    def _confirm(self,title,text):
        return QMessageBox.question(self,title,text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes
    def _title_changed(self,*_):
        if self.draft_ids:self._changed()
    def _changed(self):
        self.dirty=bool(self.draft_ids);self.saved_key=None;self.saved_route_id=None;self.saved_btn.hide()
        self._buttons()
    def _draft_points(self):
        return [self.db.poi_by_id[i] for i in self.draft_ids]
    def _update_draft(self):
        if not self.draft_ids:self.draft_region=None
        self.draft_list.clear()
        for i,p in enumerate(self._draft_points(),1):
            self.draft_list.addItem(f"{i}. {p.name_ko or p.name}")
        self.canvas.set_draft(self._draft_points());self._changed()
    def _buttons(self,*_):
        if not self._ready:return
        p=self.db.poi_by_id.get(self._selected)
        can=bool(p and p.id in self.canvas.markers and p.area_id==self.region.currentData()
                 and p.category!="teleport" and p.id not in self.draft_ids and len(self.draft_ids)<MAX_TARGETS
                 and native_point_in_bounds(self.db.areas[p.area_id],p.native_px,p.native_py))
        self.add_btn.setEnabled(can)
        self.undo_btn.setEnabled(bool(self.draft_ids));self.clear_btn.setEnabled(bool(self.draft_ids))
        self.remove_btn.setEnabled(0<=self.draft_list.currentRow()<len(self.draft_ids))
        self.save_btn.setEnabled(len(self.draft_ids)>=2 and self.dirty and bool(self.title.text().strip()))
    def _set_detail(self):
        super()._set_detail();self.mark_btn.hide()
        if self._ready:
            p=self.db.poi_by_id.get(self._selected)
            if p and p.category=="teleport":self.detail.setText("순간이동은 추천 경로에서만 구성할 수 있습니다.")
            self._buttons()
    def _add(self):
        if not self.add_btn.isEnabled():return
        p=self.db.poi_by_id.get(self._selected);aid=self.region.currentData()
        if p is None or p.id not in self.canvas.markers or p.category=="teleport" or p.id in self.draft_ids:return
        try:selected_points([*self.draft_ids,p.id],aid,self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds)
        except ValueError as err:self.status.setText(str(err));return
        if self.draft_region is not None and self.draft_region!=aid:return
        self.draft_region=aid;self.draft_ids.append(p.id);self._update_draft()
    def _undo(self):
        if self.draft_ids and self._confirm("지점 빼기","마지막 지점을 초안에서 뺄까요?"):
            self.draft_ids.pop();self._update_draft()
    def _remove(self):
        idx=self.draft_list.currentRow()
        if 0<=idx<len(self.draft_ids) and self._confirm("지점 빼기","선택한 지점을 초안에서 뺄까요?"):
            del self.draft_ids[idx];self._update_draft()
    def _clear(self):
        if self.draft_ids and self._confirm("초안 비우기","직접 만든 초안의 지점을 모두 지울까요? 저장된 경로는 그대로입니다."):
            self.draft_ids=[];self.draft_region=None;self._update_draft()
    def _change_region(self,*_):
        aid=self.region.currentData()
        if self.draft_ids and aid!=self.draft_region:
            if not self._confirm("다른 지역 지도","지역을 바꾸면 현재 초안이 비워집니다. 바꿀까요?"):
                self.region.blockSignals(True);self.region.setCurrentIndex(self.region.findData(self.draft_region));self.region.blockSignals(False);return
            self.draft_ids=[];self.draft_region=None
        self._cache_token=None;self._selected=None;self._reload_points()
        if self._ready:self._update_draft()
    def _fit_draft(self):
        if not self.draft_ids:self.canvas.fit();return
        points=self._draft_points();xs=[p.native_px for p in points];ys=[p.native_py for p in points]
        ratio=max(1.,(self.canvas.width()-12)/max(1,self.canvas.height()-12))
        self.canvas.span=min(self.canvas.extent,max(self.canvas.extent/12,max(max(ys)-min(ys),(max(xs)-min(xs))/ratio)*1.25))
        self.canvas.center=QPointF((min(xs)+max(xs))/2,(min(ys)+max(ys))/2)
        self.canvas._clamp();self.canvas.update()
    def showEvent(self,e):
        # Never change regions when restoring an existing unsaved draft.
        if self.draft_ids:
            QDialog.showEvent(self,e)
            self.refresh_existing(self.engine.get_snapshot() if self.engine else None)
        else:super().showEvent(e)
        self.canvas.route_paths=[];self.canvas.warp_lines=[];self.canvas.target=None
        self.canvas.set_draft(self._draft_points())
    def refresh_existing(self,snap,gps_state=None):
        if not self.isVisible():return
        self._reload_points()
        pos=_known_position(snap,self.db.overlay_enabled,self.db.areas)
        self._last_pos=pos;self.recenter_btn.setEnabled(pos is not None and (not self.draft_ids or pos[0]==self.region.currentData()))
        self.canvas.set_player(pos[1:] if pos and pos[0]==self.canvas.aid else None)
        # Save feedback must survive ordinary hub refresh.
        if not self.status.text():self.status.setText("지도 속 표시 지점을 눌러 순서대로 추가하세요.")
    def _recenter(self):
        if self.draft_ids:
            snap=self.engine.get_snapshot() if self.engine else None
            pos=_known_position(snap,self.db.overlay_enabled,self.db.areas) if self.engine else self._last_pos
            if not pos or pos[0]!=self.region.currentData():return
        super()._recenter()
    def _save(self):
        if not self.save_btn.isEnabled():return
        try:
            aid=self.draft_region
            route=local_route(self.draft_ids,aid,self.title.text(),self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds,method="직접 선택 순서")
            revision=getattr(self.db,"profile_revision",None)
            current_root=current_index=None
            remembered=_saved_index(_catalog_preference())
            from .portable_catalog import default_catalog_index
            base=remembered or default_catalog_index()
            if base:
                current_root=Path(base).parent;current_index=rc.read_index(current_root)
            changes=preview_changes(current_index,[route])
            if not(changes["add"] or changes["revised"]):
                raise ValueError("같은 경로가 이미 저장되어 있습니다.")
            folder=choose_snapshot_parent(self,current_root)
            if not folder:return
            # Nested picker may permit a profile or draft update. Revalidate exact draft before save.
            verified=local_route(self.draft_ids,aid,self.title.text(),self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds,method="직접 선택 순서",now=route["provenance"]["retrieved_at"])
            if (verified!=route or _saved_index(_catalog_preference())!=remembered
                    or getattr(self.db,"profile_revision",None)!=revision):raise ValueError("경로 목록 또는 프로필이 변경되었습니다. 다시 저장하세요.")
            self.saved_index=save_snapshot(folder,current_root,current_index,[route],expected=changes)
            self.saved_key=rc.validate(route)["key"];self.saved_route_id=route["route_id"]
            _save_index(_catalog_preference(),str(self.saved_index))
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:self.status.setText(str(err));return
        self.dirty=False;self.saved_btn.show();self._buttons()
        self.status.setText("경로를 저장했습니다. 안내는 시작하지 않았습니다." if _saved_index(_catalog_preference())==str(self.saved_index) else f"경로 저장 완료 · 목록 기억 실패: {self.saved_index}")
    def _open_saved(self):
        if self.saved_index is None or self.saved_key is None:return
        dialog=PublicRouteCatalogDialog(self,gps=self.gps,db=self.db)
        try:
            dialog.open_index(self.saved_index)
            dialog.focus_saved_key(self.saved_key)
        except (OSError,ValueError,TypeError,KeyError) as err:self.status.setText(str(err));return
        # This is the explicit existing catalog, not direct activation by editor.
        dialog.exec()
    def closeEvent(self,e):
        if self.dirty and not self._confirm("저장하지 않은 경로","저장하지 않은 초안을 버리고 닫을까요?"):
            e.ignore();return
        self.draft_ids=[];self.draft_region=None;self.dirty=False;self.saved_key=None;self.saved_route_id=None
        self.draft_list.clear();self.saved_btn.hide();self.status.clear()
        super().closeEvent(e)
