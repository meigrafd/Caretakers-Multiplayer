"""props.lua: the game renames a piece when it gives it a save id, often while
it is held. Looked up by the old path at release it counted as gone, and the
first throw of a piece went out to nobody; from the second throw on it worked
(user 2026-12-08). The held path is taken again while the piece is in the hand."""
import re

from conftest import SCRIPTS


def test_the_held_path_is_refreshed_while_in_the_hand_before_the_release_check():
    src = (SCRIPTS / "props.lua").read_text(encoding="utf-8")
    tick = src[src.index("function M.tick()"):]
    refresh = re.search(r"comp:GetAddress\(\) == held:GetAddress\(\) then\s+heldPath = pathOf\(comp\) or heldPath", tick)
    check = tick.index("not stillHere(held, heldPath)")
    assert refresh and refresh.start() < check
