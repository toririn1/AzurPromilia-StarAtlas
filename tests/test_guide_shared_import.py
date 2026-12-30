"""Tests against the previously authorized public fixture; environment paths required."""
import copy,json,os,unittest
from pathlib import Path
from ap_map_overlay.guide_shared_import import convert_guide_shared_list,sha
BASE=os.environ.get('GUIDE_SHARED_FIXTURE_ROOT')
@unittest.skipUnless(BASE,'Set GUIDE_SHARED_FIXTURE_ROOT to the user-provided reference fixture directory')
class TestGuideShared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p=Path(BASE);cls.raw=(p/'public-routes-guide/guide-public-list.json').read_bytes();cls.g=(p/'interop-guide-preview/guide-map-data.json').read_bytes();cls.a=(p/'interop-guide-preview/atlas-static-catalog.json').read_bytes();cls.source=json.loads(cls.raw)
    def run_convert(self,doc):return convert_guide_shared_list(json.dumps(doc,ensure_ascii=False).encode(),self.g,self.a,imported_at='2026-12-28T12:00:00+00:00')
    def small(self):
        d=copy.deepcopy(self.source);d['items']=d['items'][:1];return d
    def test_full_fixture(self):
        d=convert_guide_shared_list(self.raw,self.g,self.a,imported_at='2026-12-28T12:00:00+00:00');self.assertEqual(d['counts']['routes'],125);self.assertEqual(d['counts']['points'],3544);self.assertEqual(d['counts']['segment_breaks'],79);self.assertEqual(d['counts']['geometry_checked'],109);self.assertEqual(d['counts']['review_required'],16);self.assertEqual(d['counts']['known_guide_coordinate_only'],1303);self.assertFalse(d['provenance']['network_enabled']);self.assertFalse(d['provenance']['automatic_apply']);self.assertEqual(d['rejected'],[])
        rows={x['id']:x for x in self.source['items']};self.assertTrue(all(r['provenance']['raw_source_points']==rows[int(r['route_id'])]['pts'] for r in d['routes']))
    def test_raw_api_shape(self):
        d=self.small();d.pop('source');d.pop('response_sha256');d.pop('retrieved_at');r=self.run_convert(d)['routes'][0];self.assertTrue(r['provenance']['retrieved_at_is_file_import_time'])
    def test_private(self):
        d=self.small();d['items'][0]['priv']=True;self.assertRaises(ValueError,self.run_convert,d)
    def test_duplicate(self):
        d=self.small();d['items'].append(d['items'][0]);self.assertRaises(ValueError,self.run_convert,d)
    def test_source_not_expected(self):
        d=self.small();d['source']='https://example.com';self.assertRaises(ValueError,self.run_convert,d)
    def test_reference_hash(self):
        self.assertRaises(ValueError,convert_guide_shared_list,self.raw,self.g+b' ',self.a)
    def test_unresolved_marker_preview(self):
        d=self.small();d['items'][0]['pts'][0][2]=99999999999;r=self.run_convert(d)['routes'][0];self.assertEqual(r['provenance']['geometry_status'],'review_required');self.assertTrue(any('unresolved Guide marker' in issue['reason'] for issue in r['provenance']['source_issues']))
    def test_unknown_map_rejected(self):
        d=self.small();d['items'][0]['m']='999';r=self.run_convert(d);self.assertEqual(r['routes'],[]);self.assertEqual(len(r['rejected']),1)
    def test_invalid_break(self):
        d=self.small();d['items'][0]['pts'][0]=[5000,5000,None,True];r=self.run_convert(d);self.assertEqual(r['routes'],[]);self.assertEqual(len(r['rejected']),1)
    def test_bad_json(self):
        self.assertRaises(ValueError,convert_guide_shared_list,b'{"items":[],"items":[]}',self.g,self.a)
if __name__=='__main__':unittest.main()
