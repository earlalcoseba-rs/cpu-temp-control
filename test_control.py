import unittest
from types import SimpleNamespace
from thermal import Policy
from windows import package


class Tests(unittest.TestCase):
    def test_spike(self):
        p = Policy(70)
        for t in range(40):
            self.assertFalse(p.update(t, 80 if t % 10 else 60))

    def test_sustained(self):
        p = Policy(70)
        for t in range(20):
            self.assertFalse(p.update(t, 70))
        self.assertTrue(p.update(20, 71))
        for t in range(21, 81):
            self.assertTrue(p.update(t, 65))
        self.assertFalse(p.update(81, 65))

    def test_gap(self):
        p = Policy(70)
        p.update(0, 78)
        self.assertFalse(p.update(90, 78))

    def test_invalid(self):
        for v in (None, 0, float('nan'), 200):
            self.assertFalse(Policy(70, True).update(1, v))

    def test_source(self):
        cpu = SimpleNamespace(Identifier='/intelcpu/0/temperature/0', Name='CPU Package', Value=63)
        gpu = SimpleNamespace(Identifier='/gpu/0', Name='CPU Package', Value=90)
        self.assertEqual(package([cpu, gpu]), 63)
        self.assertIsNone(package([gpu]))
