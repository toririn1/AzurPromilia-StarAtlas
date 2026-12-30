import unittest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QLabel,
                             QComboBox, QScrollArea, QStackedWidget, QPushButton)
from ap_map_overlay.contextual_help import (
    ContextualHelp, ENTRIES, HelpEntry, help_target, open_help_target, search_entries,
)


class SearchTests(unittest.TestCase):
    def test_synonyms_and_spacing(self):
        for query, title in (
            ("OBS", "방송·원격 화면에 표시"), ("노란테두리", "방송·원격 화면에 표시"),
            ("노란 테두리", "방송·원격 화면에 표시"),
            ("미니 맵", "미니맵 화살표"), ("화면밖", "화면 밖으로 나간 제어판"),
            ("단축키", "단축키 변경"), ("click", None),
            ("경로 일시정지", "경로 안내만 잠깐 쉬기"),
        ):
            matches = search_entries(query)
            if title is None:
                self.assertEqual(matches, ())
            else:
                self.assertIn(title, [entry.title for entry in matches], query)
        self.assertEqual(search_entries(" "), ())
        self.assertEqual(search_entries("xyz"), ())


class Hub(QWidget):
    def __init__(self):
        super().__init__()
        self.switches = {}
        self._advanced_mode = False
        self.changes = 0
        self.pages = QStackedWidget()
        col = QVBoxLayout(self)
        self.mode_select = QComboBox()
        self.mode_select.addItems(["basic", "advanced"])
        self.mode_select.currentIndexChanged.connect(self._mode)
        col.addWidget(self.mode_select)
        col.addWidget(self.pages)
        self.page_by_id = {}
        for name in ("connection", "display", "hotkeys", "routes", "layers"):
            page = QScrollArea()
            pane = QWidget()
            pane.setLayout(QVBoxLayout())
            page.setWidget(pane)
            page.setWidgetResizable(True)
            self.pages.addWidget(page)
            self.page_by_id[name] = page
        self.capture_visibility_select = QComboBox()
        self.capture_visibility_select.addItems(["normal", "broadcast"])
        self.capture_visibility_select.activated.connect(self._change)
        self.page_by_id["connection"].widget().layout().addWidget(self.capture_visibility_select)
        self.switches["overlay_minimap_gps_enabled"] = btn = QPushButton("Arrow")
        btn.setCheckable(True)
        btn.clicked.connect(self._change)
        self.page_by_id["display"].widget().layout().addWidget(btn)
        self.key_hint = QLabel("Keys")
        self.page_by_id["hotkeys"].widget().layout().addWidget(self.key_hint)

    def _change(self, *_):
        self.changes += 1

    def _mode(self, index):
        self._advanced_mode = bool(index)

    def select_page(self, page):
        self.pages.setCurrentWidget(self.page_by_id[page])


class WidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.hub = Hub()
        self.help = ContextualHelp(self.hub, lambda e: open_help_target(self.hub, e),
                                   lambda e: help_target(self.hub, e) is not None)
        self.hub.page_by_id["connection"].widget().layout().addWidget(self.help)
        self.hub.show()
        self.app.processEvents()

    def tearDown(self):
        self.hub.close()
        self.app.processEvents()

    def test_collapsed_search_jumps_without_activating_settings(self):
        self.assertTrue(self.help.panel.isHidden())
        self.help.toggle.click()
        self.assertFalse(self.help.panel.isHidden())
        self.help.query.setText("노란 테두리")
        self.assertTrue(self.help.jump.isEnabled())
        self.assertEqual(self.hub.capture_visibility_select.currentIndex(), 0)
        self.help.jump.click()
        self.assertEqual(self.hub.capture_visibility_select.currentIndex(), 0)
        self.assertEqual(self.hub.changes, 0)
        self.help.query.setText("미니맵 화살표")
        self.assertTrue(self.help.jump.isEnabled())
        self.help.jump.click()
        self.assertTrue(self.hub._advanced_mode)
        self.assertIs(self.hub.pages.currentWidget(), self.hub.page_by_id["display"])
        self.assertFalse(self.hub.switches["overlay_minimap_gps_enabled"].isChecked())
        self.assertEqual(self.hub.changes, 0)

    def test_unavailable_and_guidance_only(self):
        del self.hub.capture_visibility_select
        self.help.query.setText("방송")
        self.assertFalse(self.help.jump.isEnabled())
        self.help.query.setText("화면 밖")
        self.assertFalse(self.help.jump.isEnabled())
        self.help.query.setText("not found")
        self.assertEqual(self.help.results.count(), 0)
        self.assertFalse(self.help.jump.isEnabled())
        self.assertEqual(self.hub.changes, 0)

    def test_forged_target_rejected(self):
        fake = HelpEntry("bad", "bad", "bad", "bad", "display", "close", True)
        self.assertIsNone(help_target(self.hub, fake))
        self.assertFalse(open_help_target(self.hub, fake))
        self.assertFalse(self.hub._advanced_mode)


if __name__ == "__main__":
    unittest.main()
