"""One GUI controller per Windows logon session, regardless of port."""
import ctypes
from ctypes import wintypes


class SingleInstance:
    def __init__(self, name='Local\\WindowsComputerMCP-UI'):
        self.name = name
        self.handle = None

    def __enter__(self):
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel = kernel
        handle = kernel.CreateMutexW(None, False, self.name)
        if not handle:
            raise RuntimeError('Cannot create session mutex')
        if ctypes.get_last_error() == 183:
            kernel.CloseHandle(handle)
            raise RuntimeError('A Windows Computer MCP server is already running in this session')
        self.handle = handle
        return self

    def __exit__(self, *_):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None
