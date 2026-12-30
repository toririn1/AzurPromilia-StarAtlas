"""Offline update-privacy tests; request opener always mocked, no network socket."""
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock
from urllib.parse import parse_qs,urlsplit
from ap_map_overlay import app_meta, update_checker as u

class PublicUpdateSafetyTest(unittest.TestCase):
    def setUp(self):
        self.db=SimpleNamespace(auto_check_update=True,install_id="fixture-never-send")
        self.enterContext(patch.dict(os.environ,{"AP_UPDATE_CHECK_URL":"https://untrusted.invalid/check",
               "AP_ENABLE_DEV_UPDATE_CHECK":"0","AP_DISABLE_UPDATE_CHECK":"0"}))
        self.enterContext(patch.object(u,"UPDATE_CHECK_URL",""))
        self.enterContext(patch.object(u,"RELEASE_DOWNLOAD_URL",""))
        self.mock=self.enterContext(patch.object(u,"build_opener"))

    def response(self,latest,link="https://verified.invalid/fork/releases"):
        response=MagicMock(status=200)
        response.read.return_value=json.dumps({"latest_version":latest,"download_url":link}).encode()
        self.mock.return_value.open.return_value.__enter__.return_value=response

    def test_existing_true_preference_no_default_request(self):
        self.assertEqual(u.check_for_update(self.db).status,"disabled")
        self.assertIsNone(u.schedule_headless_check(self.db))
        self.assertTrue(self.db.auto_check_update)
        self.mock.assert_not_called()
        self.assertEqual(app_meta.RELEASE_URL,"")
        self.assertTrue(app_meta.UPSTREAM_AUTHOR_URL.startswith("https://"))

    def test_frozen_ignores_dev_override(self):
        os.environ["AP_ENABLE_DEV_UPDATE_CHECK"]="1"
        with patch.object(u.sys,"frozen",True,create=True):
            self.assertIsNone(u.configured_endpoint())
            self.assertEqual(u.check_for_update(self.db).status,"disabled")
        self.mock.assert_not_called()

    def test_dev_optin_and_https_or_loopback_only(self):
        os.environ["AP_ENABLE_DEV_UPDATE_CHECK"]="1"
        for endpoint in ("http://untrusted.invalid/check","https://user:pw@untrusted.invalid/check",
                         "https://example.invalid/check?cid=leak","https://example.invalid:99999/check"):
            os.environ["AP_UPDATE_CHECK_URL"]=endpoint
            self.assertIsNone(u.configured_endpoint())
            self.assertEqual(u.check_for_update(self.db).status,"disabled")
        self.mock.assert_not_called()
        os.environ["AP_UPDATE_CHECK_URL"]="http://127.0.0.1:18080/check"
        self.response(u.APP_VERSION)
        self.assertEqual(u.check_for_update(self.db).status,"current")
        request=self.mock.return_value.open.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(request.full_url).query),{"v":[u.APP_VERSION]})
        self.assertNotIn("fixture-never-send",request.full_url)
        self.assertFalse(any(h.lower() in {"cookie","authorization","referer"} for h in request.headers))

    def test_release_link_must_match_exact_verified_https(self):
        os.environ["AP_ENABLE_DEV_UPDATE_CHECK"]="1"
        self.response("99.0.0")
        self.assertEqual(u.check_for_update(self.db).status,"failed")
        approved="https://verified.invalid/fork/releases"
        with patch.object(u,"RELEASE_DOWNLOAD_URL",approved):
            for link in ("https://other.invalid/fork/releases",approved+"?token=1",
                         approved+"/other","http://verified.invalid/fork/releases"):
                self.response("99.0.0",link)
                self.assertEqual(u.check_for_update(self.db).status,"failed")
            self.response("99.0.0",approved)
            result=u.check_for_update(self.db)
            self.assertEqual(result.status,"available")
            self.assertEqual(result.download_url,approved)
            self.assertEqual(u.get_cached_update(self.db)["download_url"],approved)
            os.environ["AP_ENABLE_DEV_UPDATE_CHECK"]="0"
            self.assertIsNone(u.get_cached_update(self.db))

    def test_verified_public_endpoint_and_preference_gate(self):
        with patch.object(u,"UPDATE_CHECK_URL","https://verified.invalid/check"):
            self.db.auto_check_update=False
            self.assertEqual(u.check_for_update(self.db).status,"disabled")
            self.mock.assert_not_called()
            self.db.auto_check_update=True
            self.response(u.APP_VERSION)
            self.assertEqual(u.check_for_update(self.db).status,"current")
            request=self.mock.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url.split("?")[0],"https://verified.invalid/check")
            self.assertEqual(parse_qs(urlsplit(request.full_url).query),{"v":[u.APP_VERSION]})

if __name__=="__main__":unittest.main()
