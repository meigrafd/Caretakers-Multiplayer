"""coopnet's one log: every module writes its lines through this file, so
what a line looks like is decided here and nowhere else (the mod's log.lua
does the same for the Lua side, with the same levels and tags).

    import log
    log.error(text)   something failed
    log.warn(text)    unexpected, coopnet carries on
    log.info(text)    what always matters: the session, players, files, saves

A line: "HH:MM:SS [ERROR] text". It goes to stdout, which coopnet.py points
at coopnet.log.
"""
import time

TAG = {"error": "[ERROR] ", "warn": "[WARN] ", "info": "[INFO] "}


def line(level, text):
    """The line for a level, as it is written, without the time."""
    return TAG[level] + text


def _write(level, text):
    print(time.strftime("%H:%M:%S ") + line(level, text), flush=True)


def error(text):
    _write("error", text)


def warn(text):
    _write("warn", text)


def info(text):
    _write("info", text)
