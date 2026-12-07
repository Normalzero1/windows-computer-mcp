import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import traceback

LOG_PATH = None


def prepare_streams():
    # Windowed PyInstaller applications have no stdout/stderr. Uvicorn checks
    # isatty during setup, so supply real streams before importing the app.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    global LOG_PATH
    # Always create the advertised log, including launches with inherited stderr.
    roots = [Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()), Path(tempfile.gettempdir())]
    for root in roots:
        try:
            logs = root/'WindowsComputerMCP'/'logs'
            logs.mkdir(parents=True, exist_ok=True)
            sys.stderr = (logs/'gui.log').open('a', encoding='utf-8', buffering=1)
            LOG_PATH = logs/'gui.log'
            return
        except OSError:
            continue
    raise OSError('Cannot create the GUI diagnostic log in LocalAppData or TEMP')


def failure_message():
    detail = ''
    if LOG_PATH:
        try:
            lines = LOG_PATH.read_text('utf-8', errors='replace').splitlines()
            recent = []
            for line in reversed(lines):
                if '] GUI start:' in line:
                    break
                recent.append(line)
            detail = next((line for line in recent if '"ok": false' in line), '')
            if detail:
                import json
                data = json.loads(detail)
                detail = data.get('error', '') + ': ' + data.get('message', '')
            elif recent:
                detail = recent[0]
            if 'already running in this session' in detail:
                detail = '이 Windows 세션에 MCP 서버가 이미 실행 중입니다. 기존 서버의 트레이에서 설정을 열어주세요. 작업 표시줄 우측 하단의 MCP 트레이 아이콘에서 설정을 열어주세요.'
        except (OSError, ValueError):
            pass
    return '시작하지 못했습니다.\n\n' + detail[:800] + '\n\n로그: ' + (str(LOG_PATH) if LOG_PATH else '로그 파일을 만들 수 없습니다.')


if __name__ == '__main__':
    multiprocessing.freeze_support()
    try:
        prepare_streams()
        if len(sys.argv) == 1:
            config = Path(sys.executable).parent.parent.parent/'shared'/'config'/'server.json'
            sys.argv.extend(['manager', '--config', str(config)] if config.is_file() else ['sessions'])
        from datetime import datetime
        print(f'[{datetime.now().isoformat()}] GUI start: mode={sys.argv[1]} executable={sys.executable}', file=sys.stderr)
        from windows_computer_mcp.__main__ import main
        result = main()
    except Exception:
        result = 1
        if sys.stderr:
            traceback.print_exc(file=sys.stderr)
    if result:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,
            failure_message(),
            'Windows Computer MCP', 0x10)
    raise SystemExit(result)
