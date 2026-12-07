import ctypes
from ctypes import wintypes
import getpass
import os


def enable_dpi_awareness():
    if os.name == 'nt':
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()


def desktop_status():
    if os.name != 'nt':
        return {'input_desktop_available': False, 'reason': 'Windows required'}
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    desktop = user32.OpenInputDesktop(0, False, 1)
    name = ctypes.create_unicode_buffer(256)
    needed = wintypes.DWORD()
    available = False
    error = ctypes.get_last_error()
    if desktop:
        try:
            available = bool(user32.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), ctypes.byref(needed))) and name.value.lower() == 'default'
        finally:
            user32.CloseDesktop(desktop)
    session_id = wintypes.DWORD()
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session_id))
    bounds = tuple(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    cursor = wintypes.POINT()
    cursor_available = bool(user32.GetCursorPos(ctypes.byref(cursor)))
    connection_state = None
    protocol = None
    try:
        import win32ts
        connection_state = win32ts.WTSQuerySessionInformation(None, session_id.value, win32ts.WTSConnectState)
        protocol = win32ts.WTSQuerySessionInformation(None, session_id.value, win32ts.WTSClientProtocolType)
        available = available and connection_state == win32ts.WTSActive
    except Exception:
        # Failure to establish active session is not evidence that input is safe.
        available = False
    return {'session_id': session_id.value, 'username': getpass.getuser(),
            'input_desktop_available': bool(available and cursor_available and bounds[2] > 0 and bounds[3] > 0),
            'cursor_available': cursor_available,
            'desktop_name': name.value, 'win32_error': error if not desktop else 0,
            'connection_state': connection_state, 'screen_bounds': bounds,
            'session_transport': {0: 'console', 2: 'rdp'}.get(protocol, 'unknown'),
            'fhd_ready': bool(available and cursor_available and bounds[2:] == (1920, 1080)),
            'coordinate_space': 'physical virtual-desktop pixels'}
