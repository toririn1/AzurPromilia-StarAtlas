"""CPU-only tests of the actual cold acceptance suffix, with injected CV candidates."""
from __future__ import annotations
import ast
import math
from pathlib import Path
import types
import unittest


class ColdGateClockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "ap_map_overlay" / "vision_engine.py").read_text(encoding="utf-8"))
        cold = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_cold_start_minimap_search")
        index = next(i for i, s in enumerate(cold.body) if isinstance(s, ast.If) and ast.unparse(s.test) == "not candidates_ranked")
        gate = ast.FunctionDef(name="gate", args=ast.parse("def f(self,candidates_ranked,t_mono): pass").body[0].args,
                              body=cold.body[index:], decorator_list=[])
        cls.clock = types.SimpleNamespace(time=lambda: 0., perf_counter=lambda: 0.)
        ns = {"time": cls.clock, "math": math}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[gate], type_ignores=[])), str(__file__), "exec"), ns)
        cls.gate = staticmethod(ns["gate"])

    def setUp(self):
        self.h = types.SimpleNamespace(_cold_candidate=None)
        def commit(a, x, z, scale, score, mono):
            self.h._cold_candidate = None
            return a, x, z, score
        self.h._commit_minimap_fix = commit

    def hit(self, mono, wall, area=100000, x=10., score=.50):
        self.clock.time = lambda: wall
        self.clock.perf_counter = lambda: mono
        return self.gate(self.h, [(score, area, 1., x, 10.)], mono-.05)

    def test_normal_pair(self):
        self.assertIsNone(self.hit(100, 1000))
        self.assertIsNotNone(self.hit(100.2, 1000.2))
        self.assertIsNone(self.h._cold_candidate)

    def test_wall_forward_does_not_expire(self):
        self.assertIsNone(self.hit(100, 1000))
        self.assertIsNotNone(self.hit(100.2, 4600.2))

    def test_wall_backward_does_not_revive(self):
        self.assertIsNone(self.hit(100, 1000))
        self.assertIsNone(self.hit(200, 900))

    def test_negative_monotonic_interval_rejected(self):
        self.assertIsNone(self.hit(100, 1000))
        self.assertIsNone(self.hit(99.9, 1000.1))

    def test_original_3_5_second_limit_unchanged(self):
        self.assertIsNone(self.hit(100, 1000))
        self.assertIsNotNone(self.hit(103.5, 1003.5))
        self.assertIsNone(self.hit(110, 1010))
        self.assertIsNone(self.hit(114, 1014))

    def test_area_distance_and_high_score_unchanged(self):
        self.assertIsNone(self.hit(100, 1000))
        self.assertIsNone(self.hit(100.1, 1000.1, area=101000))
        self.assertIsNone(self.hit(100.2, 1000.2, area=101000, x=50.))
        self.assertIsNotNone(self.hit(100.3, 1000.3, area=101000, x=50.))
        self.assertIsNotNone(self.hit(100.4, 1000.4, area=100000, score=.54))


if __name__ == "__main__":
    unittest.main()
