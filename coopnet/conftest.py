import pytest

import session


@pytest.fixture(autouse=True)
def _no_pacing(request, monkeypatch):
    """Most tests check what goes where, not when, and pump the sessions
    faster than PACE: the host's pacing is off unless a test is marked
    `pacing` (those set the clock themselves)."""
    if request.node.get_closest_marker("pacing") is None:
        monkeypatch.setattr(session, "PACE", 0.0)


def pytest_configure(config):
    config.addinivalue_line("markers", "pacing: keep session.PACE as shipped")
