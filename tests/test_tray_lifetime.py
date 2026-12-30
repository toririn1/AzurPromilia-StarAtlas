import os,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication,QDialog,QWidget
from run_overlay import _configure_qt_lifetime

class Lifetime(unittest.TestCase):
    def test_accepting_only_visible_workspace_does_not_quit(self):
        app=QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(True)
        _configure_qt_lifetime(app)
        self.assertFalse(app.quitOnLastWindowClosed())
        hub=QWidget();hub.hide()
        catalog=QDialog();catalog.show()
        reached=[]
        def open_confirm():
            confirm=QDialog(catalog)
            QTimer.singleShot(0,confirm.accept)
            self.assertEqual(confirm.exec(),QDialog.DialogCode.Accepted)
            catalog.accept()
        def still_running():
            reached.append(True);app.quit()
        QTimer.singleShot(0,open_confirm)
        QTimer.singleShot(80,still_running)
        app.exec()
        self.assertEqual(reached,[True])
        self.assertFalse(catalog.isVisible())
        hub.close()
if __name__=="__main__":unittest.main()
