"""Windows-specific sensor and power adapters."""
import hashlib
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
    return result.stdout.decode('oem').strip()


GUID = re.compile(r'\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b', re.I)
BOOST = 'be337238-0d82-4146-a960-4f3749d470c7'
TITLE = 'CPU Temp Control - Reduced boost'
# Presence is a conservative warning, not proof of active control.
UTILITIES = {
    'camomile.exe': 'Camomile',
    'camomileservice.exe': 'Camomile',
    'throttlestop.exe': 'ThrottleStop',
    'xtuservice.exe': 'Intel XTU',
    'ryzenmaster.exe': 'Ryzen Master',
    'amd ryzen master.exe': 'Ryzen Master',
}


class Conflict(RuntimeError):
    """Suspend control until the user explicitly retries."""


def processes():
    import win32com.client
    service = win32com.client.GetObject(r'winmgmts:\\.\root\cimv2')
    filters = ' OR '.join(f"Name='{name}'" for name in UTILITIES)
    return [row.Name for row in service.ExecQuery(
        'SELECT Name FROM Win32_Process WHERE ' + filters)]


def check_processes(scan):
    try:
        found = {UTILITIES[name.casefold()] for name in scan()
                 if name.casefold() in UTILITIES}
    except Exception as exc:
        raise Conflict('Cannot check running CPU utilities.') from exc
    if found:
        raise Conflict('Possible power manager running: ' + ', '.join(sorted(found)) + '.')


def scheme(output):
    match = GUID.search(output)
    if not match:
        raise Conflict('Cannot identify the power plan.')
    return match[0].lower()


def snapshot(output, plan):
    """Fingerprint the full dump. Check the two hidden boost values without localized labels."""
    if scheme(output) != plan:
        raise Conflict('Unexpected power plan during inspection.')
    section = output.lower().partition(BOOST)[2]
    values = re.findall(r'\b0x[0-9a-f]+\b', GUID.split(section, 1)[0])
    if len(values) != 2:
        raise Conflict('Cannot verify AC and battery boost settings.')
    digest = hashlib.sha256(output.encode()).hexdigest()
    return digest, tuple(int(v, 16) for v in values)


class Plans:
    def __init__(self, path, run=power, scan=processes):
        self.path, self.run, self.scan = path, run, scan
        self.original = self.copy = self.expected = None
        self.baseline = self.saved = None

    def prepare(self):
        if self.path.exists():
            raise Conflict('Recovery pending. Review the active plan and use --restore.')
        check_processes(self.scan)
        output = self.run('/qh')
        original = scheme(output)
        header = output.strip().splitlines()[0].casefold()
        if any(name.casefold() in header for name in (*UTILITIES.values(), TITLE)):
            raise Conflict('Select your normal Windows plan before enabling control.')
        baseline, boost = snapshot(output, original)
        if boost == (0, 0):
            raise Conflict('Boost already disabled on AC and battery.')
        self.original = self.expected = original
        self.baseline = baseline

    def _verify(self):
        check_processes(self.scan)
        current = self.run('/qh')
        if scheme(current) != self.expected:
            raise Conflict('Another power plan was selected.')
        for plan, digest in ((self.original, self.baseline), (self.copy, self.saved)):
            if plan:
                output = current if plan == self.expected else self.run('/qh', plan)
                if snapshot(output, plan)[0] != digest:
                    raise Conflict('Power plan settings changed outside this app.')

    def _duplicate(self):
        # An incomplete setup never activates a plan. Keep its ID for manual review.
        copy = str(uuid.uuid4())
        with self.path.open('x') as file:
            file.write(f'{self.original}\n{copy}\n')
        self.copy = copy
        self.run('/duplicatescheme', self.original, copy)
        self.run('/changename', copy, TITLE)
        for mode in ('/setacvalueindex', '/setdcvalueindex'):
            self.run(mode, copy, 'SUB_PROCESSOR', 'PERFBOOSTMODE', '0')
        output = self.run('/qh', copy)
        digest, boost = snapshot(output, copy)
        if TITLE not in output.splitlines()[0] or boost != (0, 0):
            raise Conflict('Windows did not confirm both boost settings.')
        self.saved = digest
        # Complete the journal before ever switching plans.
        with self.path.open('a') as file:
            file.write(digest + '\n')
            file.flush()
            os.fsync(file.fileno())
        self._verify()

    def select(self, reduced):
        self._verify()
        if reduced and not self.copy:
            self._duplicate()
        desired = self.copy if reduced else self.original
        if desired != self.expected:
            if scheme(self.run('/getactivescheme')) != self.expected:
                raise Conflict('Active plan changed before switching.')
            self.run('/setactive', desired)
            self.expected = desired
            self._verify()

    def restore(self):
        """Only switch away from and delete a verified, unmodified temporary plan."""
        if not self.path.exists():
            return
        lines = self.path.read_text().splitlines()
        if len(lines) not in (2, 3):
            raise Conflict('Invalid recovery record. Check Windows Power Options.')
        original, copy = (str(uuid.UUID(v)) for v in lines[:2])
        if original == copy or (self.copy and (original, copy) != (self.original, self.copy)):
            raise Conflict('Recovery plan IDs cannot be verified.')
        listing = {m[0].lower() for m in GUID.finditer(self.run('/list'))}
        if not listing:
            raise Conflict('Cannot list Windows power plans.')
        if copy in listing:
            if len(lines) == 2:
                raise Conflict(f'Unverified temporary plan {copy}. Review it manually.')

            def unchanged():
                output = self.run('/qh', copy)
                if (TITLE not in output.splitlines()[0] or
                        snapshot(output, copy)[0] != lines[2] or
                        (self.saved and self.saved != lines[2])):
                    raise Conflict('Temporary plan changed. Left it intact for review.')

            unchanged()
            if scheme(self.run('/getactivescheme')) == copy:
                if self.expected and self.expected != copy:
                    raise Conflict('Temporary plan selected externally. Review before restoring.')
                if original not in listing:
                    raise Conflict('Original plan missing. Select another plan manually.')
                self.run('/setactive', original)
                if scheme(self.run('/getactivescheme')) != original:
                    raise Conflict('Check your Windows power plan.')
            unchanged()
            if scheme(self.run('/getactivescheme')) == copy:
                raise Conflict('Temporary plan is still active.')
            self.run('/delete', copy)
        self.path.unlink()
        self.copy = self.saved = None
