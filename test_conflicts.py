import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import Session, acquire_instance
from windows import BOOST, TITLE, Conflict, Plans as PowerPlans, snapshot


class FakeSystem:
    state = ("AC", 0)

    def console(self):
        pass

    def power_state(self):
        return self.state

    def check_access(self, boost):
        pass


def Plans(path, run, scan):
    return PowerPlans(path, run, scan, FakeSystem())


class Windows:
    """Simulate active scheme selection, setting writes and powercfg output."""

    def __init__(self):
        self.base = self.current = str(uuid.uuid4())
        self.schemes = {self.base: ['Balanced', 2, 3, 100]}
        self.running = []
        self.writes = []
        self.fail = None

    def scan(self):
        return self.running

    def run(self, op, *args):
        if op == self.fail:
            raise OSError('Access denied')
        if op == '/getactivescheme':
            return self.current
        if op == '/list':
            return '\n'.join(self.schemes)
        if op == '/qh':
            plan = args[0] if args else self.current
            name, ac, dc, maximum = self.schemes[plan]
            return (f'Power Scheme GUID: {plan}  ({name})\n'
                    f'  Power Setting GUID: {BOOST} (Processor performance boost mode)\n'
                    '    Possible Setting Index: 000\n'
                    f'    Current AC Power Setting Index: 0x{ac:08x}\n'
                    f'    Current DC Power Setting Index: 0x{dc:08x}\n'
                    '  Power Setting GUID: bc5038f7-23e0-4960-96da-33abaf5935ec\n'
                    f'    Current AC Power Setting Index: 0x{maximum:08x}\n')
        self.writes.append((op, *args))
        if op == '/duplicatescheme':
            self.schemes[args[1]] = self.schemes[args[0]].copy()
        elif op == '/changename':
            self.schemes[args[0]][0] = args[1]
        elif op in ('/setacvalueindex', '/setdcvalueindex'):
            assert args[1:3] == ('SUB_PROCESSOR', 'PERFBOOSTMODE')
            self.schemes[args[0]][1 if op == '/setacvalueindex' else 2] = int(args[3])
        elif op == '/setactive':
            assert args[0] in self.schemes
            self.current = args[0]
        elif op == '/delete':
            assert args[0] != self.current and args[0] != self.base
            del self.schemes[args[0]]
        else:
            raise AssertionError(op)


class Conflicts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'record'
        self.os = Windows()
        self.plans = Plans(self.path, self.os.run, self.os.scan)
        self.messages = []
        self.session = Session(self.plans, 70, self.messages.append)

    def heat(self):
        for t in range(0, 26, 5):
            self.session.sample(t, 80)
        self.assertEqual(self.os.current, self.plans.copy)
        self.assertEqual(self.os.schemes[self.os.current], [TITLE, 0, 0, 100])

    def test_default_monitor_never_writes_or_recovers(self):
        self.path.write_text('old record')
        s = Session(self.plans, None)
        self.assertEqual(s.sample(0, 90, True), 'Monitoring only')
        s.close()
        self.assertEqual(self.path.read_text(), 'old record')
        self.assertFalse(self.os.writes)

    def test_utility_then_explicit_retry(self):
        self.os.running = ['CaMoMiLe.EXE', 'LibreHardwareMonitor.exe']
        self.session.sample(0, 90)
        self.assertIn('Camomile', self.messages[0])
        self.os.running.pop(0)
        for t in range(1, 65):
            self.assertIn('Monitoring only', self.session.sample(t, 90))
        self.assertEqual(len(self.messages), 1)
        self.assertEqual(self.session.sample(65, 90, True), 'Active | Original plan')
        self.assertFalse(self.os.writes)

    def test_foreign_baseline(self):
        for name in ('Camomile Power Plan', TITLE, 'ThrottleStop'):
            self.os.schemes[self.os.base][0] = name
            with self.assertRaises(Conflict):
                self.plans.prepare()
        self.assertFalse(self.os.writes)

    def test_scan_failure(self):
        self.plans.scan = lambda: None
        self.assertIn('Monitoring only', self.session.sample(0, 85))
        self.assertFalse(self.os.writes)

    def test_power_query_failure(self):
        self.os.fail = '/qh'
        self.assertIn('Monitoring only', self.session.sample(0, 85))
        self.assertFalse(self.os.writes)

    def test_unreadable_boost(self):
        with self.assertRaises(Conflict):
            snapshot(self.os.base, self.os.base)

    def test_existing_low_power(self):
        self.os.schemes[self.os.base][1:3] = [0, 0]
        self.assertIn('Monitoring only', self.session.sample(0, 85))
        self.assertFalse(self.os.writes)

    def test_plans_are_lazy(self):
        for t in range(30):
            self.session.sample(t, 57)
        self.assertIsNotNone(self.session.policy)
        self.assertFalse(self.os.writes)

    def test_known_utility_midrun(self):
        self.heat()
        self.os.running.append('ThrottleStop.exe')
        self.assertIn('Monitoring only', self.session.sample(30, 80))
        self.assertEqual(list(self.os.schemes), [self.os.base])
        self.assertFalse(self.path.exists())
        self.assertIn('ThrottleStop', self.messages[-1])

    def test_original_edit_preserved_while_reduced(self):
        self.heat()
        self.os.schemes[self.os.base][1] = 4
        self.assertIn('Monitoring only', self.session.sample(30, 80))
        self.assertEqual(self.os.current, self.os.base)
        self.assertEqual(self.os.schemes[self.os.base][1], 4)

    def test_edit_active_copy_preserved(self):
        self.heat()
        self.os.schemes[self.os.current][2] = 1
        before = self.os.writes.copy()
        self.assertIn('Monitoring only', self.session.sample(30, 80))
        self.assertEqual(self.os.writes, before)
        self.assertTrue(self.path.exists())
        self.assertIn('Recovery pending', self.messages[-1])

    def test_inactive_copy_changed(self):
        self.heat()
        for t in range(30, 91, 5):
            self.session.sample(t, 50)
        self.assertEqual(self.os.current, self.os.base)
        self.os.schemes[self.plans.copy][3] = 90
        self.assertIn('Monitoring only', self.session.sample(95, 55))
        self.assertIn(self.plans.copy, self.os.schemes)

    def test_manual_return_to_original(self):
        self.heat()
        self.os.current = self.os.base
        self.assertIn('Monitoring only', self.session.sample(30, 90))
        self.assertEqual(self.os.current, self.os.base)

    def test_manual_change(self):
        self.heat()
        other = str(uuid.uuid4())
        self.os.schemes[other] = ['User', 1, 1, 99]
        self.os.current = other
        self.assertIn('Monitoring only', self.session.sample(30, 90))
        self.assertEqual(self.os.current, other)
        self.assertFalse(self.path.exists())

    def test_recovery(self):
        self.heat()
        restarted = Plans(self.path, self.os.run, self.os.scan)
        with self.assertRaises(Conflict):
            restarted.prepare()
        restarted.restore()
        self.assertEqual(self.os.current, self.os.base)
        self.assertFalse(self.path.exists())
        self.assertEqual(len(self.os.schemes), 1)

    def test_recovery_failure(self):
        self.heat()
        self.os.fail = '/setactive'
        self.session.close()
        self.assertTrue(self.path.exists())
        self.assertEqual(len(self.os.schemes), 2)
        self.assertIn('Recovery pending', self.messages[-1])

    def test_incomplete_setup(self):
        self.os.fail = '/setdcvalueindex'
        for t in range(0, 31, 5):
            self.session.sample(t, 80)
        self.assertTrue(self.session.paused)
        self.assertEqual(self.os.current, self.os.base)
        self.assertTrue(self.path.exists())
        self.assertFalse(any(op == '/setactive' for op, *_ in self.os.writes))

    def test_sensor_loss(self):
        self.heat()
        with self.assertRaises(RuntimeError):
            self.session.sample(30, None)
        self.assertEqual(self.os.current, self.os.base)
        self.assertFalse(self.path.exists())

    def test_duplicate_process(self):
        for errors in ([183], [0, 183]):
            system = SimpleNamespace(CreateMutex=lambda *args: object(),
                                     GetLastError=iter(errors).__next__,
                                     ERROR_ALREADY_EXISTS=183)
            with patch.dict(sys.modules, win32event=system, win32api=system, winerror=system):
                with self.assertRaises(Conflict):
                    acquire_instance()

    def test_new_controller_during_setup(self):
        def scan():
            return ['camomile.exe'] if self.plans.copy else []
        self.plans.scan = scan
        for t in range(0, 26, 5):
            self.session.sample(t, 80)
        self.assertTrue(self.session.paused)
        self.assertFalse(any(op == '/setactive' for op, *_ in self.os.writes))
        self.assertEqual(list(self.os.schemes), [self.os.base])

    def test_external_selection_of_copy(self):
        self.heat()
        for t in range(30, 91, 5):
            self.session.sample(t, 50)
        self.assertEqual(self.os.current, self.os.base)
        self.os.current = self.plans.copy
        before = self.os.writes.copy()
        self.assertIn('Monitoring only', self.session.sample(95, 50))
        self.assertEqual(self.os.writes, before)
        self.assertTrue(self.path.exists())

    def test_recovery_preserves_renamed_copy(self):
        self.heat()
        self.os.schemes[self.os.current][0] = 'Custom'
        before = self.os.writes.copy()
        with self.assertRaises(Conflict):
            Plans(self.path, self.os.run, self.os.scan).restore()
        self.assertEqual(self.os.writes, before)

    def test_old_record_cannot_delete_unverified_plan(self):
        self.heat()
        self.path.write_text(f'{self.os.base}\n{self.os.current}\n')
        before = self.os.writes.copy()
        with self.assertRaises(Conflict):
            Plans(self.path, self.os.run, self.os.scan).restore()
        self.assertEqual(self.os.writes, before)

    def test_clean_retry_restarts_timer(self):
        self.heat()
        self.os.running = ['XTUService.exe']
        self.session.sample(30, 90)
        self.os.running.clear()
        for t in range(35, 55, 5):
            self.assertEqual(self.session.sample(t, 90, retry=t == 35), 'Active | Original plan')
        self.assertEqual(self.session.sample(55, 90), 'Active | Boost disabled in plan')
        self.session.close()
        self.assertEqual(list(self.os.schemes), [self.os.base])
