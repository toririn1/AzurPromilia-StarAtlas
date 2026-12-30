"""Off-hostile-browser regression for the actual dashboard ASGI middleware."""
import asyncio
import json
from types import SimpleNamespace
import unittest

from ap_map_overlay.web_server import create_web_app
from ap_map_overlay.web_security import rejection

class DummyGps:
    def __init__(self): self.deletes=0
    def delete_current_route(self): self.deletes+=1
    def to_api_dict(self): return {"deletes":self.deletes}

BASE=[(b"host",b"127.0.0.1:18765")]
HEADER=(b"x-staratlas-local",b"1")
ORIGIN=(b"origin",b"http://127.0.0.1:18765")
SITE=(b"sec-fetch-site",b"same-origin")

class WebSecurityTest(unittest.TestCase):
    def setUp(self):
        self.gps=DummyGps()
        db=SimpleNamespace(state_version=0,get_filter_state=lambda:{})
        self.app=create_web_app(db,SimpleNamespace(),gps=self.gps)

    async def _request(self,path,method,headers,body):
        sent=[]
        received=False
        async def receive():
            nonlocal received
            if not received:
                received=True
                return {"type":"http.request","body":body,"more_body":False}
            await asyncio.Event().wait()
        async def send(message): sent.append(message)
        scope={"type":"http","asgi":{"version":"3.0","spec_version":"2.4"},"http_version":"1.1",
               "method":method,"scheme":"http","path":path,"raw_path":path.encode(),"query_string":b"",
               "root_path":"","headers":headers,"server":("127.0.0.1",18765),"client":("127.0.0.1",41321)}
        await asyncio.wait_for(self.app(scope,receive,send),3)
        start=next(x for x in sent if x["type"]=="http.response.start")
        return start["status"],dict(start["headers"]),b"".join(x.get("body",b"") for x in sent if x["type"]=="http.response.body")
    def request(self,path="/api/gps/delete",method="POST",headers=None,body=b""):
        return asyncio.run(self._request(path,method,BASE if headers is None else headers,body))

    def test_cross_origin_bodyless_form_and_no_marker(self):
        for hdr,body in (
            (BASE+[(b"origin",b"https://evil.invalid")],b""),
            (BASE+[(b"sec-fetch-site",b"cross-site"),(b"content-type",b"application/x-www-form-urlencoded")],b"a=1"),
            (BASE+[(b"origin",b"null")],b""),
            (BASE, b""),
            (BASE+[ORIGIN,SITE], b""),
            (BASE+[HEADER,(b"origin",b"http://127.0.0.1:18766")],b""),
            (BASE+[HEADER,(b"sec-fetch-site",b"same-site")],b""),
        ):
            with self.subTest(hdr=hdr):
                self.assertEqual(self.request(headers=hdr,body=body)[0],403)
        self.assertEqual(self.gps.deletes,0)

    def test_same_origin_and_explicit_cli(self):
        for hdr in (BASE+[HEADER,ORIGIN,SITE], BASE+[HEADER],
                    [(b"host",b"localhost:18765"),HEADER,(b"origin",b"http://localhost:18765"),SITE]):
            status,headers,body=self.request(headers=hdr)
            self.assertEqual(status,200)
            self.assertEqual(headers[b"x-frame-options"],b"SAMEORIGIN")
            self.assertEqual(json.loads(body)["gps"]["deletes"],self.gps.deletes)
        self.assertEqual(self.gps.deletes,3)

    def test_rebinding_bad_host_duplicate_and_proxy(self):
        for hdr in ([(b"host",b"evil.invalid:18765")],[(b"host",b"localhost.evil.invalid:18765")],
                    [(b"host",b"127.0.0.1:18766")],[(b"host",b"127.0.0.1@evil.invalid:18765")],
                    BASE+[(b"host",b"evil.invalid")],[],BASE+[(b"x-forwarded-host",b"evil.invalid")]):
            self.assertEqual(self.request("/api/filters","GET",hdr)[0],403)
        self.assertEqual(self.request("/api/filters","GET",BASE+[SITE])[0],200)
        self.assertEqual(self.request("/api/filters","GET",BASE+[(b"origin",b"https://evil.invalid")])[0],403)
        self.assertEqual(self.request("/","GET",[(b"host",b"evil.invalid")])[0],403)

    def test_preflight_denied_and_no_cors(self):
        status,headers,_=self.request("/api/gps/delete","OPTIONS",BASE+[(b"origin",b"https://evil.invalid"),(b"access-control-request-method",b"POST"),(b"access-control-request-headers",b"x-staratlas-local")])
        self.assertEqual(status,403)
        self.assertNotIn(b"access-control-allow-origin",headers)
        self.assertEqual(self.gps.deletes,0)
        self.assertEqual(self.request("/api/gps/delete","POST",BASE+[HEADER,HEADER,ORIGIN])[0],403)

    def test_guard_fails_closed_for_websocket_scope(self):
        self.assertIsNotNone(rejection({"type":"websocket","path":"/api/future","headers":BASE,"server":("127.0.0.1",18765)}))

if __name__=="__main__":unittest.main()
