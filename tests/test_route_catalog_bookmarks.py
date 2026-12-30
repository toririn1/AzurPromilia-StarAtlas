"""Pure local bookmark tests. No account, navigation or network."""
import json,tempfile,unittest
from pathlib import Path
from ap_map_overlay.route_catalog_bookmarks import load,change,filter_rows,identity,MAX_FAVORITES,MAX_RECENT,MAX_BYTES
def entry(i,payload=1):
    return {"key":f"{i:064x}","payload_sha256":f"{payload:064x}"}
class BookmarkTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.path=Path(self.temp.name)/"prefs.json"
    def test_exact_copy_and_replaced_deleted_ids(self):
        a=entry(1);b=entry(2)
        self.assertEqual(load(self.path),{"favorites":[],"recent":[]});self.assertFalse(self.path.exists())
        state=change(a,"toggle",path=self.path)
        rows=[{"entry":entry(1)},{"entry":b}]
        self.assertEqual(filter_rows(rows,state,"favorites"),rows[:1])
        self.assertEqual(filter_rows([{"entry":entry(1,2)}],state,"favorites"),[])
        self.assertEqual(filter_rows([{"entry":b}],state,"favorites"),[])
        self.assertEqual(load(self.path)["favorites"],[identity(a)])
        self.assertEqual(change(a,"toggle",path=self.path)["favorites"],[])
    def test_recent_after_explicit_started_and_remove(self):
        a,b=entry(1),entry(2)
        change(a,"toggle",path=self.path)
        self.assertEqual(load(self.path)["recent"],[])
        change(a,"started",path=self.path);change(b,"started",path=self.path);state=change(a,"started",path=self.path)
        self.assertEqual(state["recent"],[identity(a),identity(b)])
        self.assertEqual(filter_rows([{"entry":b},{"entry":a}],state,"recent"),[{"entry":a},{"entry":b}])
        self.assertEqual(change(a,"remove_recent",path=self.path)["recent"],[identity(b)])
        self.assertEqual(load(self.path)["favorites"],[identity(a)])
    def test_malformed_and_size_limit(self):
        for raw in (b'not json',b'{"version":true,"favorites":[]}',b'{"version":1,"version":1}',b' '* (MAX_BYTES+1)):
            self.path.write_bytes(raw);self.assertEqual(load(self.path),{"favorites":[],"recent":[]})
        self.path.write_text(json.dumps({"version":1,"favorites":[["bad","x"],list(identity(entry(1))),list(identity(entry(1)))],"recent":[42]}))
        self.assertEqual(load(self.path)["favorites"],[identity(entry(1))]);self.assertEqual(load(self.path)["recent"],[])
    def test_bounds(self):
        for i in range(MAX_FAVORITES):change(entry(i),"toggle",path=self.path)
        with self.assertRaises(ValueError):change(entry(1234),"toggle",path=self.path)
        self.assertEqual(len(load(self.path)["favorites"]),MAX_FAVORITES)
        for i in range(MAX_RECENT+2):change(entry(i),"started",path=self.path)
        self.assertEqual(len(load(self.path)["recent"]),MAX_RECENT)
        self.assertEqual(load(self.path)["recent"][0],identity(entry(MAX_RECENT+1)))
        text=self.path.read_text();self.assertNotIn("route",text);self.assertNotIn("points",text)
if __name__=="__main__":unittest.main()
