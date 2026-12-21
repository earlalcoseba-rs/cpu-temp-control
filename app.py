"""Run with Python 3.11+ on Windows."""
import argparse
import os
import socket
import sys
import time
from pathlib import Path
from thermal import Policy
from sensors import latest, Unavailable
from direct import DirectReader
from system_checks import same_state
from windows import Conflict, Plans


def acquire_instance():
    import win32api
    import win32event
    import winerror
    # Keep both handles alive. The local name also detects the original prototype.
    handles = []
    for scope in ('Local', 'Global'):
        handle = win32event.CreateMutex(None, False, scope + r'\CpuTempControlSession')
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            raise Conflict('Another CPU Temp Control instance is already running.')
        handles.append(handle)
    return handles


class Session:
    def __init__(self, plans, target, notify=print):
        self.plans, self.target, self.notify = plans, target, notify
        self.policy = None
        self.pending = target is not None
        self.paused = False
        self.last_poll = None

    def close(self):
        self.policy = None
        if self.plans.copy:
            try:
                self.plans.restore()
            except Exception as exc:
                self.notify(f'\nRecovery pending: {exc} Check Windows Power Options. '
                            'Run with --restore after review.')

    def unavailable(self, reason):
        if self.pending:
            try:
                self.plans.prepare()
            except Exception as exc:
                self.notify(f'\nControl blocked. {exc}')
        self.close()
        self.paused = self.target is not None
        self.pending = False
        hint = ' Press R once readings recover to recheck.' if self.paused else ''
        self.notify(f'\nUnavailable. {reason}{hint}')

    def sample(self, now, temp, retry=False, fresh=True):
        gap = self.last_poll is not None and not 0 < now - self.last_poll <= 8
        self.last_poll = now
        if temp is None or not 0 < temp <= 125:
            self.close()
            raise RuntimeError('No supported CPU temperature. Check LibreHardwareMonitor.')
        if self.pending or (retry and self.paused):
            self.pending = self.paused = False
            try:
                self.plans.prepare()
                self.policy = Policy(self.target)
                self.policy.update(now, temp)
                self.notify(f'\nActive. Preflight passed on {self.plans.state[0]} power.')
            except Exception as exc:
                self.suspend(exc)
        elif self.policy:
            try:
                if gap or not same_state(self.plans.state, self.plans.system.power_state()):
                    self.plans.revalidate()
                    self.policy = Policy(self.target, reduced=self.policy.reduced)
                    self.notify(f'\nRechecked after power change or interruption. {self.plans.state[0]}.')
                if fresh:
                    self.policy.update(now, temp)
                self.plans.select(self.policy.reduced)
            except Unavailable as exc:
                self.unavailable(exc)
                return 'Unavailable'
            except Exception as exc:
                self.suspend(exc)
        if self.policy:
            return 'Active | Boost disabled in plan' if self.policy.reduced else 'Active | Original plan'
        return 'Monitoring only (R to retry)' if self.paused else 'Monitoring only'

    def suspend(self, exc):
        self.paused = True
        self.notify(f'\nMonitoring only. {exc}\nPress R to recheck, M to stay in monitor mode or Ctrl+C to exit.')
        self.close()


def preflight(plans, read, report=print):
    """Check control eligibility independently of the sensor so both failures are visible."""
    passed = True
    try:
        plans.prepare()
        report(f'PASS  Power plan, policy and controller checks ({plans.state[0]})')
    except Exception as exc:
        report(f'BLOCK Control: {exc}')
        passed = False
    try:
        stamp, temp = read()
        report(f'PASS  CPU {temp:.1f} °C at {stamp:%H:%M:%S}')
    except Unavailable as exc:
        report(f'BLOCK Sensor: {exc}')
        passed = False
    return passed


def monitor(session, read, key, sleep=time.sleep, reset=None):
    peak = count = total = 0
    previous = problem = None
    print('Ctrl+C exits. Press R to retry an unavailable sensor.')
    try:
        while True:
            choice = key()
            if choice == 'r' and problem and reset:
                reset()
                choice = ''  # A sensor retry alone must not enable automatic control.
            if choice == 'm' and session.paused:
                session.paused = False
                session.target = None
                print('\nMonitoring only until restart.')
            try:
                stamp, temp = read()
            except Unavailable as exc:
                if problem != str(exc):
                    session.unavailable(exc)
                problem = str(exc)
            else:
                problem = None
                fresh = stamp != previous
                label = session.sample(time.monotonic(), temp, choice == 'r', fresh)
                if label == 'Unavailable':
                    sleep(3)
                    continue
                if fresh:
                    previous = stamp
                    count += 1
                    total += temp
                    peak = max(temp, peak)
                print(f'\r{stamp:%H:%M:%S}  CPU {temp:.1f} °C   Mean {total/count:.1f} °C   '
                      f'Peak {peak:.1f} °C   {label:<36}', end='', flush=True)
            sleep(3)
    except KeyboardInterrupt:
        print()
    finally:
        session.close()


def console_key():
    import msvcrt
    choice = ''
    while sys.stdin.isatty() and msvcrt.kbhit():
        choice = msvcrt.getwch().lower()
    return choice


def main():
    parser = argparse.ArgumentParser(description='CPU Temp Control (monitor only by default)')
    parser.add_argument('--log-dir', type=Path,
                        help='Optional legacy CSV source instead of the bundled reader')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--target', type=int, choices=range(50, 91), metavar='50-90',
                      help='Request automatic control after preflight')
    mode.add_argument('--check', action='store_true', help='Read-only preflight, then exit')
    mode.add_argument('--restore', action='store_true', help='Recover a previous session locally')
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('This build requires Windows.')
    handles = acquire_instance()
    plans = Plans(Path(os.environ['LOCALAPPDATA']) / 'CpuTempControl.recovery')
    print(f'Windows host: {socket.gethostname()}')
    try:
        plans.system.console()
    except Exception as exc:
        print(f'Local console unverified. {exc} Readings are from this host.')
        if args.restore:
            raise Conflict('Restore from the local console.') from exc
    if args.restore:
        plans.restore()
        print('Recovery check complete. Verify your active plan.')
        return

    sensor = DirectReader()
    read = sensor.read if args.log_dir is None else lambda: latest(args.log_dir)
    try:
        if args.check:
            return 0 if preflight(plans, read) else 1
        if not args.target and plans.path.exists():
            print('Recovery pending. Review Windows Power Options and run locally with --restore.')
        plans.sensor_check = read
        session = Session(plans, args.target)
        print('Monitoring only' if not args.target else f'Checking control for {args.target} °C target')
        monitor(session, read, console_key, reset=sensor.close)
    finally:
        sensor.close()
        handles.clear()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        sys.exit(f'\nStopped. {error}')
