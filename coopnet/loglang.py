"""coopnet's log in Swedish, as the code writes it, or in English, like the
mod's own lines (Lua loglang.lua). The choice is "logLanguage" in the io
folder's state.json (the mod's store.lua; until 0.3.27 loggsprak.txt), read
again every CHECK_EVERY seconds, so a switch reaches coopnet.log while
coopnet runs.

Each line written to stdout/stderr is matched against logtext_en.LINES; the
values in it are kept (a WORDS one is translated), a line without an entry
stays as it is, and tracebacks pass through unchanged.
"""
import json
import os
import re
import time

import logtext_en

CHECK_EVERY = 2.0


def _compile(sv):
    parts = sv.replace("{{", "{").replace("}}", "}").split("{}")
    return re.compile("(.*?)".join(re.escape(p) for p in parts) + r"\Z", re.S)


def _fill(en, values):
    parts = en.split("{}")
    out = [parts[0]]
    for v, p in zip(values, parts[1:]):
        out.append(v)
        out.append(p)
    return "".join(out).replace("{{", "{").replace("}}", "}")


class Translator:
    def __init__(self, io_dir=None, english=False):
        self.path = os.path.join(io_dir, "state.json") if io_dir else None
        self.old_path = os.path.join(io_dir, "loggsprak.txt") if io_dir else None
        self.english = english
        self.checked = float("-inf")
        self.rules = None

    def _check(self):
        now = time.monotonic()
        if now - self.checked < CHECK_EVERY:
            return
        self.checked = now
        # The mod writes state.json whole, through a .tmp file: missing or
        # half written for a moment, the last choice stays.
        try:
            with open(self.path, encoding="utf-8-sig") as f:
                state = json.load(f)
            if isinstance(state, dict):
                self.english = state.get("logLanguage") == "en"
            return
        except (OSError, ValueError):
            pass
        try:
            with open(self.old_path, encoding="utf-8") as f:
                self.english = f.read().strip() == "en"
        except OSError:
            pass

    def line(self, text):
        if self.path:
            self._check()
        if not self.english or not text.startswith("coopnet: "):
            return text
        if self.rules is None:
            # Longer first: a general one ("{} ({})") never takes a line a
            # more particular one fits.
            self.rules = sorted(((_compile(k), v) for k, v in logtext_en.LINES.items()),
                                key=lambda r: -len(r[0].pattern))
        for rx, en in self.rules:
            m = rx.match(text)
            if m:
                return _fill(en, [logtext_en.WORDS.get(g, g) for g in m.groups()])
        return text


class Stream:
    """stdout/stderr with each whole line through the translator."""

    def __init__(self, raw, translator):
        self.raw, self.tr, self.buf = raw, translator, ""

    def write(self, s):
        self.buf += s
        if "\n" in self.buf:
            *lines, self.buf = self.buf.split("\n")
            self.raw.write("".join(self.tr.line(line) + "\n" for line in lines))
        return len(s)

    def flush(self):
        self.raw.flush()

    def __getattr__(self, name):
        return getattr(self.raw, name)
