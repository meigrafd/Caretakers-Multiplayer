"""log.lua, errorLine: what of an error's text goes into a log line. main.lua
logged the first line of a failed pcall's error; UE4SS's property errors have
their reason on the second, so the host's log of 2026-12-20 said
"[push_weakobjectproperty] Error:" and not why."""
import pytest


@pytest.fixture
def line(game):
    game.run('L = require("log")')
    return lambda text: game.eval("L.errorLine(%s)" % text)


def test_a_plain_error_keeps_its_first_line(line):
    assert line('"boat.lua:192: attempt to index a nil value (local \'m\')\\nstack traceback:\\n\\t[C]: in ?"') == \
        "boat.lua:192: attempt to index a nil value (local 'm')"


def test_a_property_error_takes_its_reason_along(line):
    text = '"machines.lua:233: [push_weakobjectproperty] Error:\\n Operation::GetParam is not supported\\n    Operation: GetParam\\n    Base: 0x1"'
    assert line(text) == "machines.lua:233: [push_weakobjectproperty] Error: Operation::GetParam is not supported"


def test_one_line_only(line):
    assert line('"x.lua:1: [push_objectproperty] Error:"') == "x.lua:1: [push_objectproperty] Error:"
    assert line('"x.lua:1: [push_objectproperty] Error:\\n Value must be UObject or nil"') == \
        "x.lua:1: [push_objectproperty] Error: Value must be UObject or nil"


def test_what_is_no_text(line):
    assert line("nil") == "nil"
    assert line("42") == "42"
    assert line('""') == ""
