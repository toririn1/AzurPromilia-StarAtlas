"""Pure geometry matching; no monitor enumeration or desktop changes."""
import unittest
from types import SimpleNamespace as NS
from ap_map_overlay.alert_drag_editor import match_qt_screen
def screen(name,x,y,w,h,dpr):
    return NS(name=lambda:name,devicePixelRatio=lambda:dpr,geometry=lambda:NS(x=lambda:x,y=lambda:y,width=lambda:w,height=lambda:h))
class ViewportScreenMatchTests(unittest.TestCase):
    def test_unique_actual_geometry_and_exact_name(self):
        a=screen("PHL27M1N5500Z",0,0,2560,1440,1.)
        b=screen("other",2560,0,1920,1080,1.)
        self.assertIs(match_qt_screen([a,b],r"\\.\DISPLAY2",(0,0,2560,1440)),a)
        named=screen("DISPLAY2",0,0,2560,1440,1.)
        self.assertIs(match_qt_screen([a,named,b],r"\\.\DISPLAY2",(0,0,2560,1440)),named)
        self.assertIsNone(match_qt_screen([named,named],r"\\.\DISPLAY2",(0,0,2560,1440)))
    def test_mixed_dpi_unambiguous_and_wrong_origin(self):
        a=screen("left",-1920,0,1280,720,1.5)
        b=screen("right",0,0,1280,720,1.5)
        self.assertIs(match_qt_screen([a,b],"DISPLAY7",(-1920,0,0,1080)),a)
        self.assertIsNone(match_qt_screen([a,b],"DISPLAY7",(-1900,0,20,1080)))
        self.assertIsNone(match_qt_screen([a,a,b],"DISPLAY7",(-1920,0,0,1080)))
        self.assertIsNone(match_qt_screen([a,b],"DISPLAY7",(-1920,0,0,1000)))
