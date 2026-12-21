import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from desktop import Controller, degrees
from sensors import Unavailable
from test_conflicts import Windows, Plans


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.os = Windows()
        self.plans = Plans(self.home / 'record', self.os.run, self.os.scan)
        self.now = datetime.now()
        self.reader = Mock(return_value=(self.now, 57))
        self.app = Controller(self.plans, self.reader)

    def test_missing_driver(self):
        app = Controller(self.plans, Mock(side_effect=Unavailable("No driver")))
        self.assertEqual(app.step().mode, 'Unavailable')
        self.assertIsNone(app.step().temp)
        self.assertEqual(degrees(None), '—')

    def test_start_and_check_never_write(self):
        self.assertEqual(self.app.step().mode, 'Monitoring only')
        self.assertTrue(self.app.step('check').checked)
        self.app.stop()
        self.assertFalse(self.os.writes)

    def test_recheck_after_green(self):
        self.assertTrue(self.app.step('check').checked)
        self.os.running = ['Camomile.exe']
        view = self.app.step('start', 70)
        self.assertIn('Camomile', view.detail)
        self.os.running.clear()
        self.assertFalse(self.app.step().active)
        self.assertTrue(self.app.step('start', 70).active)

    def test_explicit_stop(self):
        self.assertTrue(self.app.step('start',70).active)
        self.plans.select(True)
        view = self.app.step('stop')
        self.assertFalse(view.active)
        self.assertEqual(self.os.current,self.os.base)
        self.assertFalse(self.plans.path.exists())

    def test_loss_ends_control(self):
        self.app.step('start',70)
        self.plans.select(True)
        self.reader.side_effect = Unavailable('stale')
        view = self.app.step()
        self.assertEqual(view.mode, 'Unavailable')
        self.assertIsNone(view.temp)
        self.assertEqual(self.os.current,self.os.base)
        self.reader.side_effect = None
        self.assertFalse(self.app.step().active)

    def test_summary(self):
        self.app.step()
        self.app.step()
        self.reader.return_value = (self.now+timedelta(seconds=3), 63)
        view = self.app.step()
        self.assertEqual((view.mean,view.peak,len(view.history)),(60,63,2))
        view = self.app.step('retry')
        self.assertEqual(view.mean, 60)
        self.assertFalse(self.os.writes)

    def test_crash_recovery_requires_action(self):
        self.plans.prepare()
        self.plans.select(True)
        other = Plans(self.plans.path, self.os.run, self.os.scan)
        app = Controller(other, self.reader)
        before = self.os.writes.copy()
        self.assertTrue(app.step().pending)
        self.assertFalse(app.step('start',70).active)
        self.assertEqual(before,self.os.writes)
        self.assertFalse(app.step('restore').pending)
        self.assertEqual(self.os.current,self.os.base)
