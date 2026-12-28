"""Offline local access policy, with all network paths mocked."""
import os
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock

from ap_map_overlay import workshop_client as ws
from ap_map_overlay.workshop_access import WorkshopAccess, OFFICIAL_ORIGIN, public_request_allowed

class PrivateWorkshopTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p=pathlib.Path(self.tmp.name)/"workshop_access.json"
        self.enterContext(patch.object(ws,"_private_access",None))
        self.enterContext(patch.dict(os.environ,{"AP_DISABLE_WORKSHOP":"0","AP_WORKSHOP_API_URL":"https://evil.invalid"}))
        self.pref=ws.configure_private_access(self.p)
    def test_default_invalid_off_no_request(self):
        for data in (None,"broken",'{"mode":"weird"}'):
            if data: self.p.write_text(data)
            ws.configure_private_access(self.p)
            with patch.object(ws,"build_opener") as op:
                with self.assertRaises(ws.WorkshopError): ws.base_url()
                with self.assertRaises(ws.WorkshopError): ws.request_json("GET",OFFICIAL_ORIGIN+"/v1/workshop/routes")
                op.assert_not_called()
    def test_persist_and_explicit_disable(self):
        self.pref.select("public")
        self.assertEqual(WorkshopAccess(self.p).mode,"public")
        self.assertEqual(ws.base_url(),OFFICIAL_ORIGIN)
        with patch.dict(os.environ,{"AP_DISABLE_WORKSHOP":"1"}):
            self.assertEqual(ws.access_mode(),"off")
            with self.assertRaises(ws.WorkshopError): ws.base_url()
    def test_allowlist(self):
        ok=OFFICIAL_ORIGIN+"/v1/workshop/routes?area=all&tag=all&q=&sort=popular&page=1&limit=3"
        self.assertTrue(public_request_allowed("GET",ok))
        self.assertTrue(public_request_allowed("GET",OFFICIAL_ORIGIN+"/v1/workshop/routes/abc"))
        bad=[("GET",ok+"&cid=foo"),("GET",ok+"&mine=1"),("POST",ok),
             ("GET",OFFICIAL_ORIGIN+"/v1/workshop/quota?cid=foo"),
             ("GET",OFFICIAL_ORIGIN+"/v1/workshop/routes?area=all&area=all"),
             ("GET","https://xingtu.lucidmaple.cc.evil/v1/workshop/routes"),
             ("GET","http://xingtu.lucidmaple.cc/v1/workshop/routes"),
             ("GET",OFFICIAL_ORIGIN+"/v1/workshop/routes/a?cid=foo")]
        self.pref.select("public")
        with patch.object(ws,"build_opener") as op:
            for method,url in bad:
                self.assertFalse(public_request_allowed(method,url))
                with self.assertRaises(ws.WorkshopError): ws.request_json(method,url)
            with self.assertRaises(ws.WorkshopError): ws.request_json("GET",ok,headers={"X-Xingtu-Cid":"private"})
            with self.assertRaises(ws.WorkshopError): ws.request_json("GET",ok,payload={"cid":"private"})
            op.assert_not_called()
    def test_public_load_uses_get_and_no_id(self):
        self.pref.select("public")
        data={"ok":True,"route":{"id":"abc","stop_count":2}}
        with patch.object(ws,"request_json",return_value=data) as request, patch.object(ws,"public_fields",return_value={"stops":[{},{}]}):
            ws.fetch_route(object(),"abc",download=True)
            request.assert_called_once_with("GET",OFFICIAL_ORIGIN+"/v1/workshop/routes/abc")
    def test_public_list_no_id(self):
        self.pref.select("public")
        payload={"ok":True,"items":[],"has_more":False,"page":1,"limit":3,"total":0}
        with patch.object(ws,"request_json",return_value=payload) as request:
            result=ws.list_routes(SimpleNamespace(areas={}),"all","all","","popular",1,3)
            self.assertEqual(result,payload)
            request.assert_called_once_with("GET",OFFICIAL_ORIGIN+"/v1/workshop/routes?area=all&tag=all&q=&sort=popular&page=1&limit=3")
    def test_public_blocks_quota_publish_author_before_accessing_id(self):
        self.pref.select("public")
        from ap_map_overlay.modules import workshop_author as author
        with patch.object(ws,"request_json") as request:
            for fn,args in ((ws.quota,(object(),)),(ws.publish,(object(),{})),
                            (author.list_my_routes,(object(),)),
                            (author.update_my_route,(object(),"abc",{})),
                            (author.delete_my_route,(object(),"abc"))):
                with self.assertRaises(ws.WorkshopError) as e: fn(*args)
                self.assertEqual(e.exception.code,"share_disabled")
            request.assert_not_called()
    def test_share_only_explicit_operations(self):
        self.pref.select("share")
        self.assertEqual(ws.access_mode(),"share")
        db=SimpleNamespace(install_id="a"*32)
        with patch.object(ws,"public_fields",return_value={"stops":[]}),patch.object(ws,"request_json") as request:
            request.assert_not_called()
            ws.publish(db,{})
            request.assert_called_once_with("POST",OFFICIAL_ORIGIN+"/v1/workshop/routes",payload={"stops":[],"cid":"a"*32})
        self.pref.select("off")
        self.assertEqual(ws.access_mode(),"off")
    def test_atomic_failure_preserves_previous(self):
        self.pref.select("public")
        with patch("ap_map_overlay.workshop_access.os.replace",side_effect=OSError):
            with self.assertRaises(OSError): self.pref.select("share")
        self.assertEqual(self.pref.mode,"public")
        self.assertEqual(WorkshopAccess(self.p).mode,"public")
