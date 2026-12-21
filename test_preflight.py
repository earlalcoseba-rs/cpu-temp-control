import ctypes
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import Session, monitor, preflight
from sensors import latest, Unavailable
import system_checks
from test_conflicts import Plans, Windows
from windows import BOOST, Conflict, utility_names


class Logs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / 'LibreHardwareMonitorLog-2026-12-21.csv'
        self.now = datetime(2026, 12, 21, 13, 27, 2)

    def log(self, seconds=0, value='64.5', cpu='intelcpu', name='CPU Package', partial=''):
        stamp = self.now + timedelta(seconds=seconds)
        self.path.write_bytes((
            f',/{cpu}/0/temperature/2,/gpu/0/temperature/0,/intelcpu/0/power/1\r\n'
            f'Time,"{name}","GPU, Hot Spot","CPU Package"\r\n'
            f'{stamp:%m/%d/%Y %H:%M:%S},{value},96,110\r\n{partial}'
        ).encode('utf-8-sig'))

    def test_intel_excludes_gpu_and_power_and_partial_row(self):
        self.log(partial='12/21/2026 13:27:03,92')
        self.assertEqual(latest(self.folder, self.now), (self.now, 64.5))

    def test_amd_log_rotation(self):
        self.log(-100)
        self.path = self.folder / 'LibreHardwareMonitorLog-2026-12-21-1.csv'
        self.log(value='54', cpu='amdcpu', name='Core (Tctl/Tdie)')
        import os
        os.utime(self.path, (2000000000, 2000000000))
        self.assertEqual(latest(self.folder, self.now)[1], 54)

    def test_missing_truncated_and_corrupt(self):
        with self.assertRaises(Unavailable):
            latest(self.folder, self.now)
        for data in (b'', b',a\nTime,b\n', b'\xff', b',a\nTime,b\n1,2,3\n'):
            self.path.write_bytes(data)
            with self.assertRaises(Unavailable):
                latest(self.folder, self.now)

    def test_no_fallback_to_non_cpu_reading(self):
        for kwargs in ({'value': 'NaN'}, {'value': ''}, {'value': '127'},
                       {'name': 'Core Max'}, {'cpu': 'gpu'}, {'value': '0'}):
            self.log(**kwargs)
            with self.assertRaises(Unavailable):
                latest(self.folder, self.now)

    def test_stale_and_future(self):
        for offset in (-9, 10):
            self.log(offset)
            with self.assertRaises(Unavailable):
                latest(self.folder, self.now)

    def test_large_file(self):
        self.log()
        with self.path.open('ab') as f:
            f.write(b'12/21/2026 13:27:02,50,91,98\r\n' * 5000)
        self.assertEqual(latest(self.folder, self.now)[1], 50)


class Preflight(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.os = Windows()
        self.plans = Plans(Path(tmp.name) / 'journal', self.os.run, self.os.scan)
        self.system = self.plans.system
        self.messages = []
        self.session = Session(self.plans, 70, self.messages.append)

    def test_diagnostic_is_read_only(self):
        self.assertTrue(preflight(self.plans, lambda: (datetime.now(), 89), self.messages.append))
        self.assertFalse(self.os.writes)
        self.assertFalse(self.plans.path.exists())

    def test_combined_service_and_sensor_failure(self):
        def query(sql):
            if 'Win32_Service' in sql:
                self.assertIn("State='Running'", sql)
                return [SimpleNamespace(Name='unrelated', DisplayName='Camomile Service')]
            return []
        self.plans.scan = lambda: utility_names(SimpleNamespace(ExecQuery=query))
        self.assertFalse(preflight(self.plans, Mock(side_effect=Unavailable('stale')), self.messages.append))
        self.assertIn('Camomile', self.messages[0])
        self.assertIn('stale', self.messages[1])
        self.assertFalse(self.os.writes)

    def test_remote_blocks_control_and_restore(self):
        self.system.console = Mock(side_effect=Conflict('Remote Desktop'))
        self.assertIn('Monitoring only', self.session.sample(1, 80))
        self.plans.path.write_text('pending')
        with self.assertRaisesRegex(Conflict, 'Remote Desktop'):
            self.plans.restore()
        self.assertFalse(self.os.writes)

    def test_remote_mid_session_defers_cleanup(self):
        for t in range(0, 21, 5):
            self.session.sample(t, 82)
        self.assertEqual(self.os.current, self.plans.copy)
        before = self.os.writes.copy()
        self.system.console = Mock(side_effect=Conflict('Remote Desktop'))
        self.session.sample(23, 82)
        self.assertTrue(self.session.paused)
        self.assertEqual(self.os.writes, before)
        self.assertTrue(self.plans.path.exists())

    def test_policy_denied(self):
        self.system.check_access = Mock(side_effect=Conflict('policy'))
        self.assertIn('Monitoring only', self.session.sample(0, 85))
        self.assertFalse(self.os.writes)

    def test_sleep_and_charger_reset_hot_timer(self):
        for t in range(0, 20, 5):
            self.session.sample(t, 82)
        self.system.state = ('AC', 1)
        self.session.sample(20, 82)
        self.assertEqual(self.session.policy.since, 20)
        self.system.state = ('Battery', 1)
        self.session.sample(25, 82)
        self.assertEqual(self.session.policy.since, 25)
        self.assertFalse(self.os.writes)

    def test_wake_detects_external_edit(self):
        self.session.sample(0, 80)
        self.os.schemes[self.os.base][2] = 1
        self.assertIn('Monitoring only', self.session.sample(180, 80))
        self.assertFalse(self.os.writes)

    def test_battery_already_limited(self):
        self.os.schemes[self.os.base][2] = 0
        self.session.sample(0, 80)
        self.system.state = ('Battery', 0)
        self.assertIn('Monitoring only', self.session.sample(2, 80))
        self.assertFalse(self.os.writes)

    def test_sensor_failure_during_setup(self):
        self.plans.sensor_check = Mock(side_effect=Unavailable('stale'))
        for t in range(0, 21, 5):
            self.session.sample(t, 80)
        self.assertTrue(self.session.paused)
        self.assertFalse(any(op == '/setactive' for op, *_ in self.os.writes))
        self.assertFalse(self.plans.path.exists())

    def test_loss_restores_and_requires_recheck(self):
        for t in range(0, 21, 5):
            self.session.sample(t, 80)
        self.session.unavailable('stale')
        self.assertEqual(self.os.current, self.os.base)
        self.assertIn('Monitoring only', self.session.sample(30, 82))
        self.assertIn('Active', self.session.sample(33, 82, retry=True))
        self.assertEqual(self.session.policy.since, 33)

    def test_explicit_monitor_choice(self):
        self.os.running = ['Camomile.exe']
        keys = iter(['', 'm', 'r'])
        def sleep(_):
            if self.session.target is None:
                self.os.running.clear()
        with patch('builtins.print'), self.assertRaises(StopIteration):
            monitor(self.session, lambda: (datetime.now(), 82), lambda: next(keys), sleep)
        self.assertIsNone(self.session.policy)
        self.assertFalse(self.os.writes)


class NativeAdapters(unittest.TestCase):
    def test_windows_protocol_detection_and_free(self):
        for protocol in (0, 1, 2, 99):
            result = ctypes.c_ushort(protocol)
            def query(server, session, info, data, size):
                self.assertEqual((session, info), (-1, 16))
                data._obj.value = ctypes.addressof(result)
                size._obj.value = 2
                return True
            api = SimpleNamespace(WTSQuerySessionInformationW=query, WTSFreeMemory=Mock())
            with patch.object(system_checks, 'library', return_value=api):
                if protocol == 0:
                    system_checks.console()
                else:
                    with self.assertRaises(Conflict):
                        system_checks.console()
                api.WTSFreeMemory.assert_called_once()

    def test_group_policy_flags(self):
        api = SimpleNamespace(PowerSettingAccessCheck=Mock(side_effect=[0, 0, 0, 1260]))
        with patch.object(system_checks, 'library', return_value=api):
            with self.assertRaisesRegex(Conflict, 'creation'):
                system_checks.check_access(BOOST)
            self.assertEqual([args[0] for args, _ in api.PowerSettingAccessCheck.call_args_list],
                             [0, 1, 19, 20])

    def test_power_source_and_sleep_time(self):
        for value in (0, 1, 255):
            def status(ptr):
                ptr._obj[0] = 0x100 | value
                return True
            api = SimpleNamespace(GetSystemPowerStatus=status,
                                  QueryUnbiasedInterruptTime=Mock(return_value=True),
                                  GetTickCount64=Mock(return_value=9000))
            with patch.object(system_checks, 'library', return_value=api):
                if value == 255:
                    with self.assertRaises(Conflict):
                        system_checks.power_state()
                else:
                    self.assertEqual(system_checks.power_state(), ('AC' if value else 'Battery', 9))


class LocalSafety(unittest.TestCase):
    def test_drive_policy(self):
        from pathlib import PureWindowsPath
        from sensors import local_path
        for drive, kind in ((r'\\tsclient\C\log', 3), (r'Z:\log', 4), (r'C:\log', 3)):
            path = Mock()
            path.resolve.return_value = PureWindowsPath(drive)
            api = SimpleNamespace(GetDriveTypeW=Mock(return_value=kind))
            with patch('sensors.sys.platform', 'win32'), patch.object(system_checks, 'library', return_value=api):
                if drive.startswith('C:'):
                    self.assertEqual(local_path(path), path.resolve.return_value)
                else:
                    with self.assertRaises(Unavailable):
                        local_path(path)

    def test_startup_without_log_still_checks_camomile(self):
        os = Windows()
        os.running = ['Camomile.exe']
        messages = []
        with tempfile.TemporaryDirectory() as tmp:
            session = Session(Plans(Path(tmp) / 'journal', os.run, os.scan), 70, messages.append)
            session.unavailable('missing log')
            self.assertIn('Camomile', messages[0])
            self.assertIn('Unavailable', messages[1])
            self.assertIn('Monitoring only', session.sample(0, 85))
            self.assertFalse(os.writes)

    def test_resume_denied_on_policy_change(self):
        os = Windows()
        with tempfile.TemporaryDirectory() as tmp:
            plans = Plans(Path(tmp) / 'journal', os.run, os.scan)
            session = Session(plans, 70, Mock())
            session.sample(0, 80)
            plans.system.check_access = Mock(side_effect=Conflict('policy'))
            self.assertIn('Monitoring only', session.sample(90, 80))
            self.assertFalse(os.writes)
