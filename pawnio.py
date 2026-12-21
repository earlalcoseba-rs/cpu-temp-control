"""Optional interactive setup of the unmodified PawnIO 2.2.0 installer."""
import hashlib
import sys
from pathlib import Path

from system_checks import console

SHA256 = '1f519a22e47187f70a1379a48ca604981c4fcf694f4e65b734aaa74a9fba3032'
INSTALLER = Path(__file__).resolve().parent / 'driver' / 'PawnIO_setup.exe'


def missing():
    """Treat any registration (including a stopped service) as existing."""
    import winreg
    uninstall = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO'
    for key, view in ((uninstall, winreg.KEY_WOW64_64KEY),
                      (uninstall, winreg.KEY_WOW64_32KEY),
                      (r'SYSTEM\CurrentControlSet\Services\PawnIO', 0)):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | view):
                return False
        except FileNotFoundError:
            continue
    return True


def eligible():
    try:
        console()
        return sys.getwindowsversion().build >= 17763 and missing() and INSTALLER.is_file()
    except Exception:
        # Missing access or unknown session is not evidence of a missing driver.
        return False


def verified(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ValueError('PawnIO installer verification failed. Setup was blocked.')


def launch():
    """Called on the worker only after interactive approval. Never pass silent flags."""
    import win32api
    import win32con
    import win32event
    import win32file
    from win32com.shell import shell, shellcon

    # Deny writes and deletion from verification until the installer exits.
    handle = win32file.CreateFile(str(INSTALLER), win32con.GENERIC_READ,
                                  win32con.FILE_SHARE_READ, None, win32con.OPEN_EXISTING, 0, None)
    try:
        verified(INSTALLER)
        if not eligible():
            return 'Setup skipped. Recheck the local session and driver status.'
        result = shell.ShellExecuteEx(
            fMask=shellcon.SEE_MASK_NOCLOSEPROCESS | shellcon.SEE_MASK_FLAG_DDEWAIT,
            lpVerb='runas', lpFile=str(INSTALLER), lpDirectory=str(INSTALLER.parent),
            nShow=win32con.SW_SHOWNORMAL)
        process = result['hProcess']
        try:
            win32event.WaitForSingleObject(process, win32event.INFINITE)
            code = win32api.GetExitCodeProcess(process)
        finally:
            process.Close()
    finally:
        handle.Close()
    if code == 3010:
        return 'Windows reports that setup needs a restart. Save your work before restarting.'
    if code == 1223:
        return 'Setup cancelled.'
    if code:
        return f'PawnIO setup exited with code {code}.'
    if missing():
        return 'Setup closed without a detected installation.'
    return 'PawnIO registration detected.'


def install_if_needed(sensor):
    """Re-open the reader to rule out a stale failure while the dialog was open."""
    from sensors import Unavailable
    if not eligible():
        return 'Setup skipped. Recheck the local session and driver status.'
    sensor.close()
    try:
        sensor.read()
        return 'CPU readings are available. Setup skipped.'
    except Unavailable:
        if not sensor.driver_missing:
            return 'No confirmed missing driver. Setup skipped.'
    try:
        return launch()
    except Exception as exc:
        if getattr(exc, 'winerror', None) == 1223:
            return 'Setup cancelled.'
        return f'Cannot run PawnIO setup. {exc}'
