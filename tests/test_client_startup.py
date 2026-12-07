import pytest

from windows_computer_mcp.client_manager import serve


@pytest.mark.parametrize('sessions_only', [False, True])
async def test_client_startup_check_exercises_actual_local_server_without_browser(tmp_path, monkeypatch, sessions_only):
    def unexpected_browser(*args):
        pytest.fail('Startup check must not open the browser')
    monkeypatch.setattr('windows_computer_mcp.client_manager.webbrowser.open',unexpected_browser)
    await serve(tmp_path/'client',startup_check=True,sessions_only=sessions_only)
    assert (tmp_path/'client'/'sessions').is_dir()
