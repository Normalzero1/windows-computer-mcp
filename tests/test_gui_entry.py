import importlib.util
from pathlib import Path
import sys


def test_windowed_entry_provides_streams(monkeypatch, tmp_path):
    entry = Path(__file__).parents[1]/'scripts/gui_entry.py'
    spec = importlib.util.spec_from_file_location('gui_entry_test', entry)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with monkeypatch.context() as patch:
        patch.setenv('LOCALAPPDATA', str(tmp_path))
        patch.setattr(sys, 'stdout', None)
        patch.setattr(sys, 'stderr', None)
        module.prepare_streams()
        out, err = sys.stdout, sys.stderr
        try:
            from uvicorn.logging import DefaultFormatter
            assert isinstance(DefaultFormatter().use_colors, bool)
            print('startup diagnostic', file=sys.stderr)
            assert 'startup diagnostic' in (tmp_path/'WindowsComputerMCP/logs/gui.log').read_text('utf-8')
        finally:
            out.close()
            err.close()


def test_entry_creates_log_with_inherited_stderr_and_reports_actual_path(monkeypatch, tmp_path):
    entry = Path(__file__).parents[1]/'scripts/gui_entry.py'
    spec = importlib.util.spec_from_file_location('gui_entry_inherited', entry)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with monkeypatch.context() as patch:
        patch.setenv('LOCALAPPDATA', str(tmp_path))
        inherited = sys.stderr
        patch.setattr(sys, 'stderr', inherited)
        module.prepare_streams()
        try:
            assert sys.stderr is not inherited
            print('{"ok": false, "error": "RuntimeError", "message": "example failure"}', file=sys.stderr)
            message = module.failure_message()
            assert str(tmp_path) in message
            assert 'example failure' in message
            assert '%LOCALAPPDATA%' not in message
        finally:
            sys.stderr.close()
