import sys
from types import SimpleNamespace

import pytest

from opspilot import demo


@pytest.mark.parametrize(("enabled", "database"), [
    ("false", "opspilot_demo"),
    ("true", "operations"),
])
def test_reset_is_rejected_outside_the_demo_database(monkeypatch, capsys, enabled, database):
    def unexpected_session(*args, **kwargs):
        pytest.fail("The reset command opened a database session outside the demo.")

    monkeypatch.setenv("OPSPILOT_DEMO", enabled)
    monkeypatch.setattr(sys, "argv", ["opspilot.demo", "reset"])
    monkeypatch.setattr(demo, "engine", SimpleNamespace(url=SimpleNamespace(database=database)))
    monkeypatch.setattr(demo, "Session", unexpected_session)

    with pytest.raises(SystemExit) as failure:
        demo.main()
    assert failure.value.code == 2
    assert "requires OPSPILOT_DEMO=true and a database named opspilot_demo" in capsys.readouterr().err
