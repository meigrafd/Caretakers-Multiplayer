"""boat.lua keeps JUMP_CM and jumpAt in placedCount (Lua's 200-local limit).
The follow log rebuilt placedCount every ten seconds without them: from then on
every frame failed on a nil jumpAt and the follower's boat was no longer placed
(guest report 2026-12-08, 17317 errors). Every rebuild must carry them over."""
import re

from conftest import SCRIPTS


def test_every_rebuild_of_placed_count_keeps_the_jump_fields():
    src = (SCRIPTS / "boat.lua").read_text(encoding="utf-8")
    rebuilds = re.findall(r"placedCount = \{(.*?)\}\n", src, re.S)
    assert len(rebuilds) >= 2
    for body in rebuilds:
        assert "JUMP_CM" in body and "jumpAt" in body, body


def test_the_follow_log_rebuild_takes_the_old_values():
    src = (SCRIPTS / "boat.lua").read_text(encoding="utf-8")
    assert "JUMP_CM = placedCount.JUMP_CM, jumpAt = placedCount.jumpAt" in src
