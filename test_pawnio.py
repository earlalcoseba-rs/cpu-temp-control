import sys
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock, patch

import pawnio
from direct import DirectReader, ERRORS
from desktop import View, Window, setup_available, setup_and_recheck
from sensors import Unavailable


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.view = View('Unavailable', 'No sensor', False, False, None, None, None, ())
        self.reader = DirectReader()

    def test_only_explicit_missing_driver_response(self):
        with patch('pawnio.eligible', return_value=True):
            for response in (*ERRORS, 'broken'):
                self.reader.close()
                with patch.object(self.reader, 'request', return_value=response):
                    with self.assertRaises(Unavailable):
                        self.reader.read()
                self.assertEqual(setup_available(self.view, self.reader), response == 'DRIVER')

    def test_no_setup_with_reading_active_or_pending(self):
        self.reader.driver_missing = True
        with patch('pawnio.eligible', return_value=True):
            for changes in ({'temp': 55}, {'active': True}, {'pending': True}):
                self.assertFalse(setup_available(replace(self.view, **changes), self.reader))

    def test_local_only(self):
        with patch('pawnio.console', side_effect=RuntimeError('remote')), patch('pawnio.missing') as check:
            self.assertFalse(pawnio.eligible())
            check.assert_not_called()

    def test_registered_driver_in_either_registry_view_or_service(self):
        for index in range(3):
            reg = MagicMock()
            reg.OpenKey.side_effect = [FileNotFoundError()] * index + [MagicMock()]
            with patch.dict(sys.modules, winreg=reg):
                self.assertFalse(pawnio.missing())
        reg.OpenKey.side_effect = FileNotFoundError()
        with patch.dict(sys.modules, winreg=reg):
            self.assertTrue(pawnio.missing())

    def test_uncertain_registry_access_blocks_setup(self):
        with patch('pawnio.console'), patch.object(sys, 'getwindowsversion', create=True,
                return_value=SimpleNamespace(build=22621)), patch('pawnio.missing', side_effect=PermissionError):
            self.assertFalse(pawnio.eligible())

    def test_decline_does_not_launch(self):
        ui = Mock()
        with patch('desktop.messagebox.askyesno', return_value=False) as question:
            Window.offer_setup(ui)
            self.assertTrue(ui.prompted)
            self.assertEqual(question.call_args.kwargs['default'], 'no')
            ui.send.assert_not_called()

    def test_accept_requests_setup(self):
        ui = Mock()
        with patch('desktop.messagebox.askyesno', return_value=True):
            Window.offer_setup(ui)
            ui.send.assert_called_once_with('install')

    def test_sensor_rechecked_before_prompted_launch(self):
        with patch('pawnio.eligible', return_value=True), patch('pawnio.launch') as launch:
            for response in ('54', 'ACCESS', 'UNSUPPORTED', 'ERROR'):
                with patch.object(self.reader, 'request', return_value=response):
                    pawnio.install_if_needed(self.reader)
            launch.assert_not_called()
            with patch.object(self.reader, 'request', return_value='DRIVER'):
                pawnio.install_if_needed(self.reader)
                launch.assert_called_once()

    def test_driver_installed_while_prompt_open(self):
        with patch('pawnio.eligible', return_value=False), patch('pawnio.launch') as launch:
            pawnio.install_if_needed(self.reader)
            launch.assert_not_called()

    def test_uac_cancelled_rechecks_in_monitor_mode(self):
        controller = Mock()
        controller.step.return_value = self.view
        denied = OSError()
        denied.winerror = 1223
        with patch('pawnio.eligible', return_value=True), patch('pawnio.launch', side_effect=denied), \
                patch.object(self.reader, 'request', return_value='DRIVER'):
            view = setup_and_recheck(controller, self.reader)
        self.assertIn('cancelled', view.detail)
        controller.step.assert_called_once_with('retry')
        self.assertFalse(self.reader.driver_missing)
        self.assertFalse(view.active)

    def test_corruption_rejected(self):
        path = Mock()
        path.read_bytes.return_value = b'wrong executable'
        with self.assertRaisesRegex(ValueError, 'blocked'):
            pawnio.verified(path)
