"""Windows-specific sensor and power adapters."""
import os
import re
import subprocess
import uuid
from pathlib import Path


def package(rows):
    values = []
    for row in rows:
        if not row.Identifier.lower().startswith(('/intelcpu/', '/amdcpu/')):
            continue
        if row.Name.lower() not in ('cpu package', 'core (tctl/tdie)', 'cpu (tctl/tdie)', 'core (tdie)'):
            continue
        if row.Value is not None and 0 < float(row.Value) <= 125:
            values.append(float(row.Value))
    return max(values, default=None)


def read():
    import win32com.client
    service = win32com.client.GetObject(r'winmgmts:\\.\root\LibreHardwareMonitor')
    return package(service.ExecQuery("SELECT * FROM Sensor WHERE SensorType='Temperature'"))


def power(*args):
    exe = Path(os.environ['SystemRoot']) / 'System32' / 'powercfg.exe'
    result = subprocess.run([str(exe), *args], capture_output=True, timeout=5,
                            check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return result.stdout.decode(errors='replace')


def active(run):
    output = run('/getactivescheme')
    return str(uuid.UUID(re.search(r'[0-9a-fA-F-]{36}', output)[0]))


class Plans:
    def __init__(self, path, run=power):
        self.path, self.run = path, run
        self.original = self.copy = None

    def prepare(self):
        original, copy = active(self.run), str(uuid.uuid4())
        # Exclusive journal also prevents two automatic controllers.
        with self.path.open('x') as file:
            file.write(f'{original}\n{copy}\n')
        self.original, self.copy = original, copy
        self.run('/duplicatescheme', original, copy)
        self.run('/changename', copy, 'CPU Temp Control - Reduced boost')
        for mode in ('/setacvalueindex', '/setdcvalueindex'):
            self.run(mode, copy, 'SUB_PROCESSOR', 'PERFBOOSTMODE', '0')

    def select(self, reduced):
        current = active(self.run)
        if current not in (self.original, self.copy):
            raise RuntimeError('Another plan was selected. Automation stopped.')
        desired = self.copy if reduced else self.original
        if current != desired:
            self.run('/setactive', desired)
            if active(self.run) != desired:
                raise RuntimeError('Windows did not activate the requested plan.')

    def restore(self):
        if not self.path.exists():
            return
        original, copy = [str(uuid.UUID(v)) for v in self.path.read_text().splitlines()]
        if original == copy:
            raise ValueError('Invalid recovery record')
        if active(self.run) == copy:
            self.run('/setactive', original)
            if active(self.run) != original:
                raise RuntimeError('Check your Windows power plan.')
        if any(copy in line.lower() and 'CPU Temp Control - Reduced boost' in line
               for line in self.run('/list').splitlines()):
            self.run('/delete', copy)
        self.path.unlink()
