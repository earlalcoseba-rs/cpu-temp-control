"""A private, persistent CPU reader with one bounded request per sample."""
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from sensors import Unavailable


def executable():
    base = Path(__file__).resolve().parent
    if getattr(sys, 'frozen', False):
        return base / 'probe' / 'CpuReader.exe'
    return base / 'probe' / 'bin' / 'Release' / 'net48' / 'CpuReader.exe'


ERRORS = {
    'DRIVER': 'CPU sensor unavailable. PawnIO was not detected. See Sensor help for driver setup.',
    'ACCESS': 'No CPU reading. Check sensor permissions and PawnIO in Sensor help.',
    'UNAVAILABLE': 'No supported CPU package or die reading. Check hardware and driver support.',
    'UNSUPPORTED': 'No recognized Intel or AMD processor. Automatic cooling is unavailable.',
    'ERROR': 'CPU reader failed. Check device support and permissions.',
    'INVALID': 'The CPU reported an invalid temperature. Cooling control is unavailable.',
}


def receive(stream, replies):
    try:
        for line in stream:
            replies.put(line.strip())
    except (OSError, ValueError):
        pass
    finally:
        replies.put(None)


class DirectReader:
    def __init__(self, timeout=6):
        self.process = None
        self.timeout = timeout
        self.failure = None
        self.driver_missing = False

    def _open(self):
        path = executable()
        if not path.is_file():
            raise Unavailable('CPU reader missing. Use the complete desktop build.')
        self.process = subprocess.Popen(
            [str(path)], cwd=path.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding='ascii',
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.replies = queue.Queue()
        threading.Thread(target=receive, args=(self.process.stdout, self.replies), daemon=True).start()

    def request(self, command):
        try:
            if self.process is None:
                self._open()
            if self.process.poll() is not None:
                raise Unavailable('CPU reader stopped. Retry the sensor.')
            start = time.monotonic()
            self.process.stdin.write(command + '\n')
            self.process.stdin.flush()
            response = self.replies.get(timeout=self.timeout)
            if time.monotonic() - start > self.timeout:
                raise queue.Empty
            if not response:
                raise Unavailable('CPU reader stopped. Check .NET Framework 4.8 and driver support.')
            return response
        except queue.Empty as exc:
            raise Unavailable('CPU sensor timed out. Retry the sensor.') from exc
        except (OSError, ValueError) as exc:
            raise Unavailable('Cannot start or communicate with the CPU reader.') from exc

    def read(self):
        # Do not repeatedly spawn failed readers or replay old readings.
        if self.failure:
            raise Unavailable(self.failure)
        response = None
        try:
            response = self.request('read')
            if response in ERRORS:
                raise Unavailable(ERRORS[response])
            try:
                temp = float(response)
            except ValueError:
                temp = None
            if temp is None or not 0 < temp <= 125:
                raise Unavailable(ERRORS['INVALID'])
            return datetime.now(), temp
        except Unavailable as exc:
            self.close()
            self.failure = str(exc)
            self.driver_missing = response == 'DRIVER'
            raise

    def close(self):
        proc, self.process = self.process, None
        self.failure = None
        self.driver_missing = False
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        finally:
            proc.stdout.close()
