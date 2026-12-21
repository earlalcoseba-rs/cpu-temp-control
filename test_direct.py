import queue
import unittest
from unittest.mock import Mock, patch

from direct import DirectReader, ERRORS
from sensors import Unavailable


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.reader = DirectReader(timeout=0.02)
        self.proc = self.reader.process = Mock()
        self.proc.poll.return_value = None
        self.reader.replies = queue.Queue()
        self.addCleanup(self.reader.close)

    def test_request_per_reading(self):
        for value in ('54.5', '82'):
            self.reader.replies.put(value)
            self.assertEqual(self.reader.read()[1], float(value))
        self.assertEqual(self.proc.stdin.write.call_count, 2)
        self.proc.stdin.write.assert_called_with('read\n')

    def test_timeout_never_reuses_last_temperature(self):
        self.reader.replies.put('65')
        self.reader.read()
        with self.assertRaisesRegex(Unavailable, 'timed out'):
            self.reader.read()
        self.assertIsNone(self.reader.process)
        self.proc.stdin.close.assert_called_once()
        self.reader.replies.put('55')
        with self.assertRaises(Unavailable):
            self.reader.read()

    def test_malformed_response(self):
        for response in ('nan', 'Infinity', '0', '-12', '200', 'foo', None, *ERRORS):
            reader = DirectReader()
            with patch.object(reader, 'request', return_value=response or ''):
                with self.assertRaises(Unavailable):
                    reader.read()

    def test_driver_retry(self):
        self.reader.replies.put('DRIVER')
        with self.assertRaisesRegex(Unavailable, 'PawnIO'):
            self.reader.read()
        with patch.object(self.reader, '_open') as start:
            with self.assertRaises(Unavailable):
                self.reader.read()
            start.assert_not_called()
        self.reader.close()
        self.assertIsNone(self.reader.failure)

    def test_pipe_closed(self):
        self.reader.replies.put(None)
        with self.assertRaisesRegex(Unavailable, 'stopped'):
            self.reader.read()

    def test_shutdown_closes_owned_process(self):
        self.reader.close()
        self.proc.wait.assert_called_once()
        self.proc.stdout.close.assert_called_once()
        self.proc.kill.assert_not_called()
