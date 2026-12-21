"""Run with Python 3.11+ on Windows."""
import argparse
import os
import sys
import time
from pathlib import Path
from thermal import Policy
from windows import Conflict, Plans, read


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

    def close(self):
        self.policy = None
        if self.plans.copy:
            try:
                self.plans.restore()
            except Exception as exc:
                self.notify(f'\nRecovery pending: {exc} Check Windows Power Options. '
                            'Run with --restore after review.')

    def sample(self, now, temp, retry=False):
        if temp is None or not 0 < temp <= 125:
            self.close()
            raise RuntimeError('No supported CPU temperature. Check LibreHardwareMonitor.')
        if self.pending or (retry and self.paused):
            self.pending = self.paused = False
            try:
                self.plans.prepare()
                self.policy = Policy(self.target)
                self.policy.update(now, temp)
                self.notify('\nAutomatic control enabled.')
            except Exception as exc:
                self.suspend(exc)
        elif self.policy:
            try:
                self.plans.select(self.policy.update(now, temp))
            except Exception as exc:
                self.suspend(exc)
        if self.policy:
            return 'Boost disabled in plan' if self.policy.reduced else 'Original plan'
        return 'Monitoring only (R to retry)' if self.paused else 'Monitoring only'

    def suspend(self, exc):
        self.paused = True
        self.notify(f'\nMonitoring only. {exc}\nResolve the conflict and press R to recheck.')
        self.close()


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--target', type=int, choices=range(50, 91), metavar='50-90')
    mode.add_argument('--restore', action='store_true')
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('This build requires Windows.')
    import msvcrt
    handles = acquire_instance()  # Retain ownership until after shutdown cleanup.
    plans = Plans(Path(os.environ['LOCALAPPDATA']) / 'CpuTempControl.recovery')
    if args.restore:
        plans.restore()
        print('Recovery check complete. Verify your active plan.')
        return
    if not args.target and plans.path.exists():
        print('Recovery pending. Review Windows Power Options and run with --restore.')
    session = Session(plans, args.target)
    print('Monitoring only' if not args.target else f'Checking control for {args.target} °C target')
    print('Press Ctrl+C to exit. Keep LibreHardwareMonitor running.')
    peak = count = total = 0
    try:
        while True:
            retry = False
            while sys.stdin.isatty() and msvcrt.kbhit():
                if msvcrt.getwch().lower() == 'r':
                    retry = True
            temp = read()
            label = session.sample(time.monotonic(), temp, retry)
            count += 1
            total += temp
            peak = max(temp, peak)
            print(f'\rCPU {temp:.1f} °C   Mean {total/count:.1f} °C   Peak {peak:.1f} °C   {label:<32}',
                  end='', flush=True)
            time.sleep(3)
    except KeyboardInterrupt:
        print()
    finally:
        session.close()
        handles.clear()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.exit(f'\nStopped. {error}')
