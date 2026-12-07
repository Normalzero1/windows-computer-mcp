"""Small native tray host. All server mutations are marshalled to its loop."""
import threading
import time


class Tray:
    def __init__(self, dispatch):
        self.dispatch, self.hwnd = dispatch, None
        self.status = '시작 중'
        self.ready = threading.Event()
        self.error = None
        self.last_open = 0
        self.thread = threading.Thread(target=self._run, name='mcp-tray', daemon=True)

    def start(self):
        self.thread.start()
        if not self.ready.wait(5) or self.error:
            raise RuntimeError('시스템 트레이 초기화에 실패했습니다. Windows에 로그인한 계정으로 실행하세요.') from self.error

    def _run(self):
        try:
            self.run()
        except BaseException as error:
            self.error = error
            self.ready.set()
            import traceback
            traceback.print_exc()

    def run(self):
        import win32api
        import win32con
        import win32gui
        self.gui = win32gui
        taskbar_created = win32gui.RegisterWindowMessage('TaskbarCreated')
        callback = win32con.WM_USER + 20
        def add_icon():
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, (self.hwnd, 0,
                win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP,
                callback, win32gui.LoadIcon(0, win32con.IDI_APPLICATION), 'Windows Computer MCP · 설정 열기'))
        def handler(hwnd, message, wparam, lparam):
            if message == taskbar_created:
                add_icon()
            elif message == win32con.WM_USER + 21:
                self.dispatch('settings')
            elif message == win32con.WM_USER + 22:
                win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, (hwnd,0,win32gui.NIF_TIP,callback,0,
                    ('Windows Computer MCP · ' + self.status)[:120]))
            elif message == callback:
                if lparam == win32con.WM_LBUTTONUP:
                    now = time.monotonic()
                    if now - self.last_open > .6:
                        self.last_open = now
                        self.dispatch('settings')
                elif lparam == win32con.WM_RBUTTONUP:
                    menu = win32gui.CreatePopupMenu()
                    for ident, title in enumerate(('설정 열기', '접속 허용', '접속 차단', '현재 사용자 내보내기', '서버 중지'), 1):
                        win32gui.AppendMenu(menu, win32con.MF_STRING, ident, title)
                    win32gui.SetForegroundWindow(hwnd)
                    try:
                        cmd = win32gui.TrackPopupMenu(menu, win32con.TPM_RETURNCMD | win32con.TPM_RIGHTBUTTON,
                            *win32gui.GetCursorPos(), 0, hwnd, None)
                        if cmd:
                            self.dispatch(('settings', 'open', 'close', 'kick', 'stop')[cmd-1])
                    finally:
                        win32gui.DestroyMenu(menu)
                        win32gui.PostMessage(hwnd, win32con.WM_NULL, 0, 0)
            elif message == win32con.WM_CLOSE:
                win32gui.DestroyWindow(hwnd)
            elif message == win32con.WM_DESTROY:
                try:
                    win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (hwnd, 0))
                except Exception:
                    pass  # Explorer may not be running during shutdown/startup.
                win32gui.PostQuitMessage(0)
            else:
                return win32gui.DefWindowProc(hwnd, message, wparam, lparam)
            return 0
        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = 'WindowsComputerMCPTray'
        wc.lpfnWndProc = handler
        atom = win32gui.RegisterClass(wc)
        try:
            self.hwnd = win32gui.CreateWindow(atom, 'Windows Computer MCP', 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
            add_icon()
            self.ready.set()
            win32gui.PumpMessages()
        finally:
            if self.hwnd and win32gui.IsWindow(self.hwnd):
                win32gui.DestroyWindow(self.hwnd)
            self.hwnd = None
            win32gui.UnregisterClass(atom, wc.hInstance)

    def close(self):
        if self.hwnd:
            self.gui.PostMessage(self.hwnd, 0x0010, 0, 0)
        self.thread.join(timeout=3)

    def set_status(self, status):
        if status != self.status:
            self.status = status
            if self.hwnd:
                self.gui.PostMessage(self.hwnd, 0x0400 + 22, 0, 0)
