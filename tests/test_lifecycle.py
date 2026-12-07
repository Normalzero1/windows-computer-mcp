import uuid
import pytest
from windows_computer_mcp.lifecycle import SingleInstance


def test_session_mutex_blocks_duplicates_and_releases():
    name = 'Local\\WindowsComputerMCP-Test-' + uuid.uuid4().hex
    with SingleInstance(name):
        with pytest.raises(RuntimeError, match='already running'):
            with SingleInstance(name):
                pass
    with SingleInstance(name):
        pass
