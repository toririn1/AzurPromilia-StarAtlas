"""Category marker sizing in the existing collection display settings."""
from PyQt6.QtCore import Qt, QSignalBlocker
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                            QSlider, QSpinBox, QPushButton, QDialogButtonBox)
from .marker_sizes import MIN_SIZE, MAX_SIZE, PRESETS


class MarkerSizeDialog(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        from .database import FILTER_GROUPS
        from .localization_ko import filter_display_label
        self.db=db;self.revision=db.profile_revision
        self.setWindowTitle("지도 아이콘 크기")
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel("종류별 크기 · 50~250% · 기본 100%"))
        self.group=QComboBox()
        for g in FILTER_GROUPS:
            self.group.addItem(filter_display_label(g),g["id"])
        self.group.setAccessibleName("크기를 바꿀 지도 종류")
        layout.addWidget(self.group)
        self.slider=QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(MIN_SIZE,MAX_SIZE);self.slider.setSingleStep(1)
        self.slider.setAccessibleName("아이콘 크기 백분율")
        self.spin=QSpinBox();self.spin.setRange(MIN_SIZE,MAX_SIZE);self.spin.setSuffix("%")
        self.spin.setAccessibleName("아이콘 크기 백분율 입력")
        row=QHBoxLayout();row.addWidget(self.slider,1);row.addWidget(self.spin);layout.addLayout(row)
        presets=QHBoxLayout()
        for value in PRESETS:
            b=QPushButton(f"{value}%");b.clicked.connect(lambda checked=False,v=value:self.set_value(v,True))
            presets.addWidget(b)
        layout.addLayout(presets)
        reset=QHBoxLayout()
        one=QPushButton("이 종류 초기화");one.clicked.connect(lambda:self.set_value(100,True))
        all_=QPushButton("모든 종류 초기화");all_.clicked.connect(self.reset_all)
        reset.addWidget(one);reset.addWidget(all_);layout.addLayout(reset)
        close=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.close);layout.addWidget(close)
        self.group.currentIndexChanged.connect(self.load_value)
        self.slider.valueChanged.connect(self.slide)
        self.slider.sliderReleased.connect(self.save)
        self.spin.valueChanged.connect(lambda v:self.set_value(v,True))
        self.load_value()

    def load_value(self, *_):
        value=self.db.marker_sizes.get(self.group.currentData(),100)
        with QSignalBlocker(self.slider), QSignalBlocker(self.spin):
            self.slider.setValue(value);self.spin.setValue(value)

    def slide(self, value):
        self.set_value(value,not self.slider.isSliderDown())

    def set_value(self, value, save):
        key=self.group.currentData()
        sizes=dict(self.db.marker_sizes)
        if value==100:sizes.pop(key,None)
        else:sizes[key]=value
        if not self.db.set_marker_sizes(sizes,revision=self.revision,save=save):
            self.close();return
        with QSignalBlocker(self.slider), QSignalBlocker(self.spin):
            self.slider.setValue(value);self.spin.setValue(value)

    def save(self):
        self.db.set_marker_sizes(self.db.marker_sizes,revision=self.revision,save=True)

    def reset_all(self):
        self.db.set_marker_sizes({},revision=self.revision,save=True);self.load_value()

    def closeEvent(self,event):
        self.save()
        super().closeEvent(event)

    def reject(self):
        self.save()
        super().reject()
