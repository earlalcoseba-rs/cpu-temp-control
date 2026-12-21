import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from thermal import Policy
from windows import package, Plans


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

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'record'
        self.current = self.base = str(uuid.uuid4())
        self.calls = []
        self.plans = Plans(self.path, self.run_power)

    def run_power(self, op, *args):
        self.calls.append((op, *args))
        if op == '/getactivescheme':
            return self.current
        if op == '/setactive':
            self.current = args[0]
        if op == '/list':
            return self.plans.copy + ' (CPU Temp Control - Reduced boost)'

    def test_recovery(self):
        self.plans.prepare()
        for flag in ('/setacvalueindex', '/setdcvalueindex'):
            self.assertIn((flag, self.plans.copy, 'SUB_PROCESSOR', 'PERFBOOSTMODE', '0'), self.calls)
        self.plans.select(True)
        self.assertEqual(self.current, self.plans.copy)
        Plans(self.path, self.run_power).restore()
        self.assertEqual(self.current, self.base)
        self.assertEqual(self.calls[-1], ('/delete', self.plans.copy))
        self.assertFalse(self.path.exists())

    def test_manual_change(self):
        self.plans.prepare()
        self.current = other = str(uuid.uuid4())
        with self.assertRaises(RuntimeError):
            self.plans.select(True)
        self.plans.restore()
        self.assertEqual(self.current, other)

    def test_recovery_failure(self):
        self.plans.prepare()
        self.plans.select(True)
        self.plans.run = lambda *args: self.current
        with self.assertRaises(RuntimeError):
            self.plans.restore()
        self.assertTrue(self.path.exists())
