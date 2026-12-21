"""Read-only Windows checks. No changes to local or remote policies."""
import ctypes
import uuid
from functools import cache


class Conflict(RuntimeError):
    """Suspend control until the user explicitly retries."""


@cache
def library(name):
    return ctypes.WinDLL(name, use_last_error=True)


def console():
    # WTS_CURRENT_SESSION, WTSClientProtocolType. Only protocol zero is local.
    wts = library('wtsapi32')
    data = ctypes.c_void_p()
    size = ctypes.c_uint32()
    if not wts.WTSQuerySessionInformationW(None, -1, 16, ctypes.byref(data), ctypes.byref(size)):
        raise Conflict('Cannot verify the Windows session. Control is blocked.')
    try:
        if not data.value or size.value < 2 or ctypes.c_ushort.from_address(data.value).value != 0:
            raise Conflict('Remote or unknown session. Run locally on the laptop.')
    finally:
        wts.WTSFreeMemory(data)


def power_state():
    kernel = library('kernel32')
    status = (ctypes.c_uint32 * 3)()  # SYSTEM_POWER_STATUS, first byte is ACLineStatus.
    if not kernel.GetSystemPowerStatus(ctypes.byref(status)) or status[0] & 255 not in (0, 1):
        raise Conflict('Cannot verify AC or battery power.')
    awake = ctypes.c_uint64()
    kernel.GetTickCount64.restype = ctypes.c_uint64
    if not kernel.QueryUnbiasedInterruptTime(ctypes.byref(awake)):
        raise Conflict('Cannot check sleep history.')
    # Uptime includes sleep. Unbiased time counts only active intervals.
    return ('AC' if status[0] & 255 else 'Battery',
            kernel.GetTickCount64() / 1000 - awake.value / 10_000_000)


def check_access(boost):
    check = library('powrprof').PowerSettingAccessCheck
    guid = ctypes.create_string_buffer(uuid.UUID(boost).bytes_le, 16)
    for flag, operation in ((0, 'AC boost'), (1, 'battery boost'),
                            (19, 'plan activation'), (20, 'plan creation')):
        code = check(flag, ctypes.byref(guid) if flag <= 1 else None)
        if code:
            raise Conflict(f'Windows policy check failed for {operation} (code {code}).')


def same_state(before, after):
    return before[0] == after[0] and abs(before[1] - after[1]) < 0.5
