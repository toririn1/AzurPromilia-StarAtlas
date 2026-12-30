import os,tempfile,time,unittest
from pathlib import Path
from ap_map_overlay import diagnostics as d

class Retention(unittest.TestCase):
    def setUp(self):self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
    def test_crash_retention_preserves_user_exports(self):
        for i in range(9):
            p=self.root/f"crash_20261201_00000{i}.log";p.write_bytes(b"auto");os.utime(p,(100+i,100+i))
        own=self.root/"StarAtlas_진단로그_20261201_000000.zip";own.write_bytes(b"user-selected output")
        other=self.root/"crash_manual.log";other.write_bytes(b"manual")
        d._trim_crash_history(self.root)
        self.assertEqual(len(d._crash_history(self.root)),5);self.assertTrue((self.root/"crash_20261201_000008.log").exists());self.assertTrue(own.exists());self.assertTrue(other.exists())
    def test_native_trim_keeps_latest_tail_and_bounded_export_read(self):
        p=self.root/"fatal_native.log";p.write_bytes(b"x"*(d.NATIVE_BYTES+128)+b"LAST_CRASH")
        d._trim_native_history(self.root);self.assertEqual(p.stat().st_size,d.NATIVE_BYTES);self.assertTrue(p.read_bytes().endswith(b"LAST_CRASH"));self.assertEqual(d._read_log_tail(p,10),b"LAST_CRASH")
        self.assertTrue(len(d._bounded_text("한"*10000,1024).encode())<=1024)

if __name__=="__main__":unittest.main()
