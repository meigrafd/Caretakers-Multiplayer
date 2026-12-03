-- The most players one session can hold, the host and its guests: the one
-- place this number is set. Slots run from 1 (the host) to this; every Lua
-- module takes it from here, and coopnet reads this file too (coopnet/
-- limits.py), so the mod and its helper cannot disagree.
--
-- At most 9: the wire names a slot with a single digit ("3>pos|...",
-- "*2pos|..."). The host can lower the limit per session (hostset.lua, "max").
-- Every player of a session must have the same value; it ships with the
-- release, and a change also needs a new protocol VERSION (lobby.lua).
return 8
