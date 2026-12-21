"""Run with Python 3.11+ on Windows."""
import argparse
import os
import sys
import time
from pathlib import Path
from thermal import Policy
from windows import Plans, read


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', type=int, choices=range(50, 91), metavar='50-90')
    parser.add_argument('--restore', action='store_true')
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('This build requires Windows.')
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, 'Local\\CpuTempControlSession')
    if not mutex or ctypes.get_last_error() == 183:
        parser.error('Close any other instance first.')
    plans = Plans(Path(os.environ['LOCALAPPDATA']) / 'CpuTempControl.recovery')
    if args.restore or plans.path.exists():
        plans.restore()
        print('Recovery complete. Check your active plan.')
        return
    policy = Policy(args.target) if args.target else None
    print('Monitoring only' if not policy else f'Automatic • {args.target} °C target')
    print('Press Ctrl+C to stop and restore. Keep LibreHardwareMonitor running.')
    peak = count = total = 0
    try:
        while True:
            temp = read()
            if temp is None:
                raise RuntimeError('No supported CPU package temperature.')
            label = 'Monitoring'
            if policy:
                if plans.copy is None:
                    plans.prepare()
                reduced = policy.update(time.monotonic(), temp)
                plans.select(reduced)
                label = 'Boost disabled in plan' if reduced else 'Original plan'
            count += 1
            total += temp
            peak = max(temp, peak)
            print(f'\rCPU {temp:.1f} °C   Mean {total/count:.1f} °C   Peak {peak:.1f} °C   {label:<24}',
                  end='', flush=True)
            time.sleep(3)
    except KeyboardInterrupt:
        print()
    finally:
        if plans.copy:
            plans.restore()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.exit(f'\nStopped. Check LibreHardwareMonitor and Windows power settings. '
                 f'If needed run python app.py --restore.\n{error}')
