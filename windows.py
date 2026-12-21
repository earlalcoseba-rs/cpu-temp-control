"""Windows-specific sensor and power adapters."""
import hashlib
import os
import re
import subprocess
import uuid
from pathlib import Path

import system_checks
from system_checks import Conflict, same_state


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


SERVICE_NAMES = {
    'camomile': 'Camomile', 'camomileservice': 'Camomile',
    'xtuservice': 'Intel XTU', 'intel(r) extreme tuning utility service': 'Intel XTU',
    'amd ryzen master': 'Ryzen Master', 'ryzenmaster': 'Ryzen Master',
}


def utility_names(service):
    filters = ' OR '.join(f"Name='{name}'" for name in UTILITIES)
    for row in service.ExecQuery('SELECT Name FROM Win32_Process WHERE ' + filters):
        yield row.Name
    for row in service.ExecQuery("SELECT Name, DisplayName FROM Win32_Service WHERE State='Running'"):
        for name in (row.Name, row.DisplayName):
            if name and (name.casefold() in SERVICE_NAMES or 'camomile' in name.casefold()):
                yield name


def processes():
    import win32com.client
    return utility_names(win32com.client.GetObject(r'winmgmts:\\.\root\cimv2'))


def check_processes(scan):
    try:
        found = set()
        for name in scan():
            key = name.casefold()
            label = UTILITIES.get(key) or SERVICE_NAMES.get(key)
            if label or 'camomile' in key:
                found.add(label or 'Camomile')
    except Exception as exc:
        raise Conflict('Cannot verify running processes and services.') from exc
    if found:
        raise Conflict('Possible power manager running: ' + ', '.join(sorted(found)) +
                       '. Disable its cooling mode, exit the utility and select your usual plan. '
                       'Leave Windows and manufacturer protections enabled.')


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
    def __init__(self, path, run=power, scan=processes, system=system_checks):
        self.system = system
        self.state = None
        self.sensor_check = None
        self.path, self.run, self.scan = path, run, scan
        self.original = self.copy = self.expected = None
        self.baseline = self.saved = None

    def _write(self, *args):
        self.system.console()
        self.run(*args)

    def prepare(self):
        self.system.console()
        if self.path.exists():
            raise Conflict('Recovery pending. Review the active plan and use --restore.')
        check_processes(self.scan)
        output = self.run('/qh')
        original = scheme(output)
        header = output.strip().splitlines()[0].casefold()
        if any(name.casefold() in header for name in (*UTILITIES.values(), TITLE)):
            raise Conflict('Select your normal Windows plan before enabling control.')
        baseline, boost = snapshot(output, original)
        self._check_power(boost)
        self.original = self.expected = original
        self.baseline = baseline

    def _check_power(self, boost):
        state = self.system.power_state()
        self.system.check_access(BOOST)
        if not boost[0 if state[0] == 'AC' else 1]:
            raise Conflict(f'Boost is already off on {state[0]} power.')
        self.state = state

    def revalidate(self):
        # Never adopt an external plan change as our new baseline after resume.
        self._verify(recheck=True)

    def _verify(self, recheck=False):
        self.system.console()
        check_processes(self.scan)
        current = self.run('/qh')
        if scheme(current) != self.expected:
            raise Conflict('Another power plan was selected.')
        for plan, digest in ((self.original, self.baseline), (self.copy, self.saved)):
            if plan:
                output = current if plan == self.expected else self.run('/qh', plan)
                actual, boost = snapshot(output, plan)
                if actual != digest:
                    raise Conflict('Power plan settings changed outside this app.')
                if plan == self.original and recheck:
                    self._check_power(boost)
        if not same_state(self.state, self.system.power_state()):
            raise Conflict('Power source or sleep state changed during verification.')

    def _duplicate(self):
        # An incomplete setup never activates a plan. Keep its ID for manual review.
        copy = str(uuid.uuid4())
        with self.path.open('x') as file:
            file.write(f'{self.original}\n{copy}\n')
        self.copy = copy
        self._write('/duplicatescheme', self.original, copy)
        self._write('/changename', copy, TITLE)
        for mode in ('/setacvalueindex', '/setdcvalueindex'):
            self._write(mode, copy, 'SUB_PROCESSOR', 'PERFBOOSTMODE', '0')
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
            if self.sensor_check:
                self.sensor_check()  # Setup may have outlasted a live sensor reading.
            self._write('/setactive', desired)
            self.expected = desired
            self._verify()

    def restore(self):
        """Only switch away from and delete a verified, unmodified temporary plan."""
        if not self.path.exists():
            return
        self.system.console()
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
                self._write('/setactive', original)
                if scheme(self.run('/getactivescheme')) != original:
                    raise Conflict('Check your Windows power plan.')
            unchanged()
            if scheme(self.run('/getactivescheme')) == copy:
                raise Conflict('Temporary plan is still active.')
            self._write('/delete', copy)
        self.path.unlink()
        self.copy = self.saved = None
