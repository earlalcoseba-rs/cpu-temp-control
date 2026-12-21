"""Read LibreHardwareMonitor 0.9.6's local, two-header sensor log."""
import csv
import re
import sys
from datetime import datetime
from pathlib import Path

MAX_AGE = 8
CPU_ID = re.compile(r'/(?:intelcpu|amdcpu)/\d+/temperature/\d+', re.I)
NAMES = {'cpu package', 'core (tctl/tdie)', 'cpu (tctl/tdie)', 'core (tdie)'}


class Unavailable(RuntimeError):
    pass


def local_path(path):
    if sys.platform == 'win32':
        from system_checks import library
        resolved = path.resolve()
        # DRIVE_FIXED. Reject UNC, redirected drives and unknown media.
        if (resolved.drive.startswith('\\\\') or
                library('kernel32').GetDriveTypeW(resolved.anchor) != 3):
            raise Unavailable('Use a local fixed drive for the sensor log on this computer.')
        return resolved
    return path


def latest(folder: Path, now=None):
    try:
        folder = local_path(folder)
        path = max(folder.glob('LibreHardwareMonitorLog-*.csv'),
                   key=lambda f: f.stat().st_mtime_ns, default=None)
        if path is None:
            raise Unavailable('Enable Options > Log Sensors in LibreHardwareMonitor '
                              'and point --log-dir at its folder.')
        with local_path(path).open('rb') as file:
            ids, names = [next(csv.reader([file.readline().decode('utf-8-sig')], strict=True))
                          for _ in range(2)]
            start = file.tell()
            end = file.seek(0, 2)
            # Read a bounded tail, ignoring a row still being written.
            offset = max(start, end - 65536)
            file.seek(offset)
            tail = file.read(65536).split(b'\n')
        if len(tail) < (3 if offset > start else 2):
            raise Unavailable('Waiting for a complete log entry.')
        row = next(csv.reader([tail[-2].decode().strip()], strict=True))
        if not row or names[0] != 'Time' or not len(ids) == len(names) == len(row):
            raise Unavailable('Log columns do not match. Check LibreHardwareMonitor logging.')
        stamp = datetime.strptime(row[0], '%m/%d/%Y %H:%M:%S')
        age = ((now or datetime.now()) - stamp).total_seconds()
        if not -1 <= age <= MAX_AGE:
            raise Unavailable('Log is stale or clock is incorrect. Use a 2-second logging interval.')
        values = [float(v) for i, n, v in zip(ids, names, row)
                  if CPU_ID.fullmatch(i) and n.casefold() in NAMES]
        if not values or not all(0 < v <= 125 for v in values):
            raise Unavailable('Missing or invalid CPU package/die temperature.')
        return stamp, max(values)
    except (OSError, ValueError, IndexError, csv.Error, StopIteration) as exc:
        raise Unavailable('Cannot read CPU log. Check the folder, permissions and sensor data.') from exc
