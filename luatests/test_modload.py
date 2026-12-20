"""modload.lua: the mod loads its own modules, so a line number in an error is
the line in the file.

UE4SS 4 loads a required file as "return function()\\n" .. text .. "\\nend"
(LuaMod.cpp): one line more at the top. Every line number of a required
module was one too high, in an error's text and in the place of a "pcall
error" line (host's log 2026-12-20: boat.lua:193 for line 192). Asked of the
running game, log.line (line 31 of log.lua) was "linedefined 32".

UE4SS's searcher is rebuilt here in Lua, word for word what it loads."""
import re

import pytest
from conftest import SCRIPTS

PROBE = '''local M = {}

function M.fail()
    local t = nil
    return t.x
end

return M
'''

SETUP = '''
function slurp(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local s = f:read("a")
    f:close()
    return s
end
-- UE4SS's searcher, in front of Lua's own as UE4SS puts it.
ue4ssLoaded = 0
table.insert(package.searchers, 1, function(name)
    local path = UE4SS_DIR .. name .. ".lua"
    local src = slurp(path)
    if not src then return "\\n\\tno file '" .. path .. "'" end
    ue4ssLoaded = ue4ssLoaded + 1
    return assert(load("return function()\\n" .. src .. "\\nend", "@" .. path))()
end)
function where(f) return debug.getinfo(f, "S").linedefined end
function errorOf(f) local ok, err = pcall(f) return tostring(err) end
'''


@pytest.fixture
def g(game, tmp_path):
    d = tmp_path / "Scripts"
    d.mkdir()
    (d / "probe.lua").write_text(PROBE, encoding="utf-8", newline="\r\n")
    (d / "broken.lua").write_text("local M = {}\n\nfunction M.f(\nreturn M\n", encoding="utf-8")
    other = tmp_path / "shared"
    other.mkdir()
    (other / "helper.lua").write_text("return { here = true }\n", encoding="utf-8")
    game.lua.globals().UE4SS_DIR = str(d).replace("\\", "/") + "/"
    game.run(SETUP)
    game.own = str(d).replace("\\", "/") + "/"
    game.other = str(other).replace("\\", "/") + "/"
    return game


def _install(g):
    g.run('modload = dofile("%s") modload.DIR = "%s" modload.install()' % ((SCRIPTS / "modload.lua").as_posix(), g.own))


def test_with_ue4ss_alone_every_line_is_one_too_high(g):
    g.run('probe = require("probe")')
    assert g.eval("where(probe.fail)") == 4                     # it is defined in line 3
    assert ":6: attempt to index a nil value" in g.eval("errorOf(probe.fail)")   # and fails in line 5


def test_the_mods_own_loader_gives_the_lines_of_the_file(g):
    _install(g)
    g.run('probe = require("probe")')
    assert g.eval("where(probe.fail)") == 3
    assert "probe.lua:5: attempt to index a nil value" in g.eval("errorOf(probe.fail)")
    assert g.eval("modload.own") == 1 and g.eval("ue4ssLoaded") == 0
    assert g.eval('debug.getinfo(probe.fail, "S").short_src').endswith("Scripts/probe.lua")


def test_it_is_put_in_front_once(g):
    n = g.eval("#package.searchers")
    _install(g)
    g.run("modload.install() modload.install()")
    assert g.eval("#package.searchers") == n + 1
    assert g.eval("package.searchers[1] == modload.searcher") is True


def test_a_module_from_elsewhere_is_left_to_the_next_searcher(g):
    _install(g)
    g.run('UE4SS_DIR = "%s" helper = require("helper")' % g.other)     # UEHelpers: in UE4SS's shared folder
    assert g.eval("helper.here") is True
    assert g.eval("modload.own") == 0 and g.eval("ue4ssLoaded") == 1


def test_a_module_that_does_not_compile_is_named_with_its_true_line(g):
    _install(g)
    err = g.eval('errorOf(function() return require("broken") end)')
    assert "error loading module 'broken'" in err
    assert "broken.lua:4:" in err                               # "return" where a name was expected
    assert g.eval("ue4ssLoaded") == 0                           # not tried again by the next one


# --- the mod's files under this loader -------------------------------------

def test_main_installs_it_before_its_first_require():
    src = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    code = "\n".join(ln for ln in src.split("\n") if not ln.lstrip().startswith("--"))
    at = code.index('loadfile("ue4ss/Mods/CoopSync/Scripts/modload.lua")')
    assert at < code.index("m.install()") < re.search(r"\brequire\(", code).start()


def test_main_says_when_the_loader_loaded_nothing():
    src = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    m = re.search(r"\nif not \(package\.loaded\.modload and package\.loaded\.modload\.own > 0\) then\n    log\.warn\(", src)
    assert m and src.index("\nfunction pcall(f, ...)") < m.start()


def test_every_script_compiles_as_a_file_of_its_own(game):
    # Lua's loadfile, as the loader uses it. A file opened as text ends at a
    # Ctrl-Z on Windows, and outside UE4SS's function "..." means something.
    names = sorted(p.name for p in SCRIPTS.glob("*.lua"))
    assert len(names) > 100
    for name in names:
        data = (SCRIPTS / name).read_bytes()
        assert b"\x1a" not in data and not data.startswith((b"#", b"\xef\xbb\xbf")), name
        assert game.eval('(loadfile("%s")) ~= nil' % (SCRIPTS / name).as_posix()) is True, name
        # The same text in UE4SS's function compiles as well: no "..." at the top.
        assert game.eval('(load("return function()\\n" .. io.open("%s", "rb"):read("a") .. "\\nend")) ~= nil'
                         % (SCRIPTS / name).as_posix()) is True, name
