"""Update discoverability: no device capture, no real keyboard input."""
import os,unittest
from types import SimpleNamespace as S
from unittest.mock import Mock
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from ap_map_overlay.update_hud import UpdateShortcutPoll, choose_chord, notice_text, badge_position

class UpdateHud(unittest.TestCase):
    def setUp(self):
        self.keys=set();self.focus=True;self.enabled=True;self.bindings=()
        self.view=S(phase="current",offer_id="")
        self.ctl=S(snapshot=lambda:self.view,request_update=Mock(),request_check=Mock())
        self.publish=Mock()
        self.poll=UpdateShortcutPoll(lambda k:0x8000 if k in self.keys else 0,
            lambda:self.focus,lambda:self.ctl,lambda:self.enabled,
            lambda:self.bindings,self.publish)
    def test_hidden_current_visible_available_and_one_press(self):
        self.poll.poll();self.publish.assert_called_once_with("")
        self.view=S(phase="available",offer_id="verified")
        self.poll.poll();self.publish.assert_called_with("! 업데이트 있음 · Ctrl+Alt+U")
        self.keys={0x11,0x12,ord("U")}
        self.poll.poll();self.poll.poll()
        self.ctl.request_update.assert_called_once_with("verified")
        self.view=S(phase="downloading",offer_id="verified")
        self.poll.poll();self.publish.assert_called_with("업데이트 중…")
        self.ctl.request_update.assert_called_once()
        self.view=S(phase="current",offer_id="")
        self.poll.poll();self.publish.assert_called_with("")
    def test_focus_return_and_already_held_do_not_activate(self):
        self.view=S(phase="available",offer_id="v")
        self.keys={0x11,0x12,ord("U")}
        self.focus=False;self.poll.poll()
        self.focus=True;self.poll.poll();self.poll.poll()
        self.ctl.request_update.assert_not_called()
        self.keys.clear();self.poll.poll()
        self.keys={0x11,0x12,ord("U")};self.poll.poll()
        self.ctl.request_update.assert_called_once_with("v")
        self.enabled=False;self.poll.poll();self.publish.assert_called_with("")
    def test_conflict_uses_alternative_and_exact_modifiers(self):
        self.bindings=("Ctrl+Alt+U","Ctrl+Alt+F11","Ctrl+Alt+F12")
        self.assertEqual(choose_chord(self.bindings)[0],"Ctrl+Shift+F11")
        self.view=S(phase="available",offer_id="v")
        self.poll.poll()
        self.keys={0x11,0x10,0x12,0x7A};self.poll.poll()
        self.ctl.request_update.assert_not_called()
        self.keys={0x11,0x10,0x7A};self.poll.poll()
        self.ctl.request_update.assert_not_called()
        self.keys.clear();self.poll.poll()
        self.keys={0x11,0x10,0x7A};self.poll.poll()
        self.ctl.request_update.assert_called_once_with("v")
    def test_retry_is_explicit_and_unknown_never_installs(self):
        self.view=S(phase="failed",offer_id="v");self.poll.poll()
        self.keys={0x11,0x12,ord("U")};self.poll.poll()
        self.ctl.request_check.assert_called_once()
        self.ctl.request_update.assert_not_called()
        self.keys.clear();self.view=S(phase="unknown",offer_id="v");self.poll.poll()
        self.keys={0x11,0x12,ord("U")};self.poll.poll()
        self.ctl.request_update.assert_not_called()
    def test_actual_renderer_gold_badge_bounded(self):
        from ap_map_overlay.gpu_overlay_controller import D3D11FrameLockedOverlay as R
        bake=S(get_label=Mock(return_value=(0.,0.,1.,1.,245,22)))
        ctrl=S(db=S(overlay_enabled=True),_update_hud_text="! 업데이트 있음 · Ctrl+Alt+U")
        for w,h in ((1280,720),(2560,1440),(3440,1440)):
            snap=S(minimap_cx=150,minimap_cy=120,minimap_ui_scale=1.)
            rows=[];R._append_update_hud(ctrl,bake,snap,w,h,1.,rows)
            self.assertEqual(len(rows),1)
            x,y,bw,bh=rows[0][:4]
            self.assertTrue(0<=x<=w-bw and 0<=y<=h-bh)
            self.assertGreaterEqual(y,54)
            self.assertEqual(bake.get_label.call_args.args[1],"gold")
        ctrl._update_hud_text="";rows=[]
        R._append_update_hud(ctrl,bake,snap,1920,1080,1.,rows)
        self.assertEqual(rows,[])
        self.assertIsNone(badge_position(snap,100,80,200,22,1.))

if __name__=="__main__":unittest.main()
