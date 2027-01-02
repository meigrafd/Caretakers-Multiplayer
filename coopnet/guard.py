"""Keeps spam, swindle and bots out of what the player sees in the world chat.
Every copy judges for itself what comes in: nothing a sender's copy does can be
relied on, and nobody is in charge of the room. Not for the crew chat: those
are people the player chose.

No Steam, no files, no clock of its own: all times are seconds on one clock of
the caller's that never goes back. Nothing here is random, nothing is logged.

A port of guard.cpp of our Crimson Desert world chat; the two are to judge a
message alike. What is different underneath:
- A text is a str here, not UTF-8 bytes. Broken bytes never get this far
  (worldchat.py drops such a message).
- A text made plain is four strings of one length (Text) instead of one list
  of letters, and regular expressions find the places worth a look: a loop over
  every letter is what takes long in Python.
- Which characters are marks comes from Python's own Unicode tables.
- "Nearly the same" is counted by another method (Myers) with the same result.

The words it knows are in guard_words.py.
"""
import collections
import operator
import re
import unicodedata

import guard_words as words

# The filter for likely scams. Links and floods are stopped whatever it is.
OFF, NORMAL, STRICT = "off", "normal", "strict"
# What becomes of a message. FOLDED: "Possible scam, click to show".
SHOW, FOLDED, HIDE = "show", "folded", "hide"
# Why: "" or one of these.
MUTED, RATE, LINK, WAVE, REPEAT, SCAM = "muted", "rate", "link", "wave", "repeat", "scam"

MOST = 5                        # messages of one sender in RATE_SECONDS
RATE_SECONDS = 10.0
OWN_SECONDS = 11.0              # the player's own: the others get them a little closer together
STRIKES_MOST = 4
FADE = 300.0                    # one strike less
MUTE = 600.0                    # the second one lasts until the game ends
REPEATS = 120.0
WAVES = 60.0
SPLIT = 20.0                    # a link in pieces
SENDERS_MOST = 400              # more than a room holds
MUTES_MOST = 2000
GROUPS_MOST = 200               # texts looked at for waves

MARK_NORMAL, MARK_STRICT = 4, 3
TEXT_MOST = 200                 # looked at; the room lets 160 in
SHORT = 40                      # a piece of a link
WAVE_LETTERS = 12               # Han, kana and Hangul count twice
NEAR_LETTERS = 20               # from here on "nearly the same" is the same
WAVE_OF, SHORT_WAVE_OF = 3, 6   # senders of one text; of one below NEAR_LETTERS
SHORT_AGAIN = 3                 # a short text may be said this often in REPEATS
SAID_MOST = 24
TELL_MOST = 3                   # grey lines about mutes in a minute
LOOSE, SURE, WORD, VERB, LAND, PATH = range(6)      # endings, by guard_words.py


# Characters -----------------------------------------------------------------

# Looks like a blank, whatever its width.
BLANKS = ((0, 32), (127, 160), (0x1680, 0x1680), (0x2000, 0x200A), (0x202F, 0x202F), (0x205F, 0x205F), (0x2800, 0x2800),
          (0x3000, 0x3000))
# Characters nobody sees: Unicode's Default_Ignorable_Code_Point, the line separators and FFF9-FFFB.
UNSEEN = ((0xAD, 0xAD), (0x34F, 0x34F), (0x61C, 0x61C), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F),
          (0x2028, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0),
          (0xFFF0, 0xFFFB), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
PICTURES = ((0xA9, 0xA9), (0xAE, 0xAE), (0x2190, 0x2BFF), (0x3030, 0x3030), (0x303D, 0x303D), (0x3297, 0x3297), (0x3299, 0x3299),
            (0x1F000, 0x1FAFF))
SKINS = (0x1F3FB, 0x1F3FF)      # the tones of a hand: part of the picture before
EASTERN = ((0x3400, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x323AF), (0x3041, 0x30FF), (0xAC00, 0xD7A3), (0x3131, 0x318E))
# No letter and no digit. Capitals of ASCII too: a text made plain has none.
SIGNS = ((0x21, 0x2F), (0x3A, 0x60), (0x7B, 0x7E), (0xA0, 0xBF), (0xD7, 0xD7), (0xF7, 0xF7), (0x60C, 0x60C), (0x61B, 0x61B),
         (0x61F, 0x61F), (0x6D4, 0x6D4), (0x66A, 0x66A), (0x589, 0x589), (0x2000, 0x2BFF), (0x2E00, 0x2E7F), (0x3001, 0x3004),
         (0x3008, 0x3020), (0x30FB, 0x30FB), (0xFE10, 0xFE6F), (0xFF5F, 0xFF65), (0xFFE0, 0xFFFD)) + BLANKS + PICTURES
REGIONAL = (0x1F1E6, 0x1F1FF)
JOINER = "\u200d"


def _class(ranges):
    return "".join(f"\\U{a:08x}-\\U{b:08x}" for a, b in ranges)


_L = f"[^{_class(SIGNS)}]"                          # a letter or digit
_LETTER = f"[^0-9{_class(SIGNS)}]"                  # no digit
_is_letter = re.compile(_L).match
_is_blank = re.compile(f"[{_class(BLANKS)}]").match
_is_unseen = re.compile(f"[{_class(UNSEEN)}]").match
_is_picture = re.compile(f"[{_class(PICTURES)}]").match
_pictures = re.compile(f"[{_class(PICTURES)}]")
_eastern = re.compile(f"[{_class(EASTERN)}]")
_letters = re.compile(f"{_LETTER}+")
_any_letters = re.compile(f"{_L}+")
_blanks_end = re.compile(" *").match
_word_end = re.compile(f"{_L}*").match
_ascii_end = re.compile("[a-z0-9]*").match
_own_end = re.compile(f"[^{_class(SIGNS + EASTERN)}]*").match
_twice = re.compile(r"(.)\1+", re.S)


def _ascii(c):
    return "a" <= c <= "z" or "0" <= c <= "9"


def _digit(c):
    return "0" <= c <= "9"


def _regional(c):
    return REGIONAL[0] <= ord(c) <= REGIONAL[1]


def _lower(c):
    """Lower case of the scripts that have one, as guard.cpp has it: Python's
    own knows more of them, and makes two letters of some."""
    if c < 0x80:
        return c + 32 if 65 <= c <= 90 else c
    even = not c & 1
    if 0xC0 <= c <= 0xDE:
        return c if c == 0xD7 else c + 32
    if c == 0x130:
        return 0x69
    if (0x100 <= c <= 0x137 or 0x14A <= c <= 0x177 or 0x1DE <= c <= 0x1EF or 0x1F8 <= c <= 0x21F or 0x222 <= c <= 0x233
            or 0x460 <= c <= 0x481 or 0x48A <= c <= 0x4BF or 0x4D0 <= c <= 0x52F or 0x1E00 <= c <= 0x1E95 or 0x1EA0 <= c <= 0x1EFF):
        return c + 1 if even else c
    if 0x139 <= c <= 0x148 or 0x179 <= c <= 0x17E or 0x1CD <= c <= 0x1DC or 0x4C1 <= c <= 0x4CE:
        return c if even else c + 1
    if c == 0x178:
        return 0xFF
    if 0x391 <= c <= 0x3A9 or 0x410 <= c <= 0x42F:
        return c + 32
    if 0x400 <= c <= 0x40F:
        return c + 80
    if c == 0x386:
        return 0x3AC
    if 0x388 <= c <= 0x38A:
        return c + 37
    if c == 0x38C:
        return 0x3CC
    if 0x38E <= c <= 0x38F:
        return c + 63
    if 0x531 <= c <= 0x556:
        return c + 48
    if 0x2C80 <= c <= 0x2CE3:
        return c + 1 if even else c
    return c


# Runs of dressed-up letters and digits: full width, in a ring or a box.
_DRESSED = ((0xFF01, 0xFF5E, 0x21), (0x24B6, 0x24CF, 65), (0x24D0, 0x24E9, 97), (0x249C, 0x24B5, 97), (0x1F110, 0x1F129, 65),
            (0x1F130, 0x1F149, 65), (0x1F150, 0x1F169, 65), (0x1F170, 0x1F189, 65), (0x2460, 0x2468, 49), (0x2776, 0x277E, 49),
            (0x24EA, 0x24EA, 48), (0x1FBF0, 0x1FBF9, 48), (0x660, 0x669, 48), (0x6F0, 0x6F9, 48))


def _undress(c):
    """A letter or digit that is only dressed up, without its dress."""
    if c < 0x660:
        return c
    for a, b, to in _DRESSED:
        if a <= c <= b:
            return to + c - a
    if 0x1D400 <= c <= 0x1D6A3:                     # mathematical
        n = (c - 0x1D400) % 52
        return 65 + n if n < 26 else 71 + n
    if 0x1D6A8 <= c <= 0x1D7CB:
        n = (c - 0x1D6A8) % 58
        return 0x391 + n if n < 25 else 0x3B1 + n - 26 if 26 <= n < 51 else c
    if 0x1D7CE <= c <= 0x1D7FF:
        return 48 + (c - 0x1D7CE) % 10
    return c


def _alikes():
    m = {}
    for letter, looks in words.ALIKE:
        for c in looks:
            m.setdefault(c, letter)
    for looks, sign in ((words.DOTS, "."), (words.SLASHES, "/"), (words.COLONS, ":")):
        for c in looks:
            m.setdefault(c, sign)
    # One letter for what Arabic writes in several ways, and for both kinds of kana.
    for looks, letter in (("\u0623\u0625\u0622\u0671", "\u0627"), ("\u0649", "\u064a"), ("\u0629", "\u0647"), ("\u0624", "\u0648"),
                          ("\u0626", "\u064a"), ("\u06a9", "\u0643"), ("\u06cc", "\u064a")):
        for c in looks:
            m.setdefault(c, letter)
    for c in range(0x30A1, 0x30F7):
        m.setdefault(chr(c), chr(c - 0x60))
    half = "をぁぃぅぇぉゃゅょっーあいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわん"
    for i, c in enumerate(half):
        m.setdefault(chr(0xFF66 + i), c)
    return m


_ALIKE = _alikes()


# A text made plain ------------------------------------------------------------

class _Table(dict):
    """For str.translate: what each character becomes, worked out when it first
    comes. Emptied when it is full: a stranger can send any character."""

    def __init__(self, make):
        super().__init__()
        self.make = make

    def __missing__(self, c):
        if len(self) >= 20000:
            self.clear()
        self[c] = r = self.make(c)
        return r


def _plain(c):
    """(what it looks like, the same letter in its own script, "1" for a
    capital); None for one that is left out."""
    ch = chr(c)
    if _is_blank(ch):
        return " ", " ", "0"
    if _is_unseen(ch) or c == 0x640 or unicodedata.category(ch)[0] == "M":
        return None, None, None
    bare = _undress(c)
    low = _lower(bare)
    return _ALIKE.get(chr(low), chr(low)), chr(low), "1" if low != bare else "0"


_plains = _Table(_plain)
_looks = _Table(lambda c: _plains[c][0])
_owns = _Table(lambda c: _plains[c][1])
_capitals = _Table(lambda c: _plains[c][2])
_lowers = _Table(lambda c: chr(_lower(c)))


class Text:
    """A text made plain: four strings of one length."""
    __slots__ = ("c", "o", "up", "strong")

    def __init__(self, c, o, up, strong=None):
        self.c = c              # what it looks like: lower case, Latin where it looks Latin
        self.o = o              # the same letters, lower case, in their own script
        self.up = up            # "1": was a capital
        self.strong = strong or "0" * len(c)    # "1": a full stop that was hidden on purpose


_FLAGS = {words.FLAGS[i:i + 2] for i in range(0, len(words.FLAGS), 2)}
# What fold() cannot do one character at a time: the voice marks of kana, the
# pictures FREE and COOL, regional letters.
_special = re.compile("[\uff9e\uff9f\u3099\u309a\U0001f193\U0001f192\U0001f1e6-\U0001f1ff]").search


def _letters_at(s, i):
    """(how many regional letters stand here, whether they are all flags)"""
    e = i
    while e < len(s) and _regional(s[e]):
        e += 1
    flags = (e - i) % 2 == 0 and all(
        chr(ord(s[k]) - 0x1F1A5) + chr(ord(s[k + 1]) - 0x1F1A5) in _FLAGS for k in range(i, e, 2))
    return e - i, flags


def _fold(s):
    if not _special(s):
        return Text(s.translate(_looks), s.translate(_owns), s.translate(_capitals))
    c, o, up = [], [], []
    run, flags = 0, False       # regional letters up to here
    for i, ch in enumerate(s):
        if ch in "\uff9e\uff9f\u3099\u309a" and c and "\u304b" <= c[-1] <= "\u307b":
            c[-1] = o[-1] = chr(ord(c[-1]) + (1 if ch in "\uff9e\u3099" else 2))
            continue
        if ch in "\U0001f193\U0001f192":            # one picture of a word
            for w in " free " if ch == "\U0001f193" else " cool ":
                if w != " " or not c or c[-1] != " ":
                    c.append(w), o.append(w), up.append("0")
            continue
        if _regional(ch):
            if i >= run:
                n, flags = _letters_at(s, i)
                run = i + n
            if not flags:
                ch = chr(ord(ch) - 0x1F1A5)
        look, own, big = _plains[ord(ch)]
        if look is not None:
            c.append(look), o.append(own), up.append(big)
    return Text("".join(c), "".join(o), "".join(up))


def _each(text):
    return [w for w in text.split("|") if w]


_LEET = str.maketrans("01l!3€4@5$7", "oiiieeaasst")


# Links ------------------------------------------------------------------------

def _folded(text):
    return {_fold(w).c for w in _each(text)}


def _host_key(host):
    return host.translate(_HOST)


_HOST = {**_LEET, ord("-"): None, ord("_"): None}

_ENDS = {}
for _list, _kind in ((words.END_SURE, SURE), (words.END_LOOSE, LOOSE), (words.END_WORD, WORD), (words.END_VERB, VERB),
                     (words.END_LAND, LAND), (words.END_PATH, PATH)):
    for _w in _each(_list):
        _ENDS.setdefault(_w, _kind)
_SERVICES = {}                  # host as _host_key -> its endings
_GLUED = set()                  # "discordgg"
for _w in _each(words.SERVICES):
    _host, _end = _w.split(" ")
    _SERVICES.setdefault(_host_key(_host), []).append(_end)
    if len(_host) >= 5:
        _GLUED.add(_host_key(_host + _end))
_LONG_SERVICES = {h: {_host_key(z) for z in all_} for h, all_ in _SERVICES.items() if len(h) >= 5}
_LONG_SIZES = sorted({len(h) for h in _LONG_SERVICES})
_DOTS = _folded(words.DOT_WORDS)
_DOT_AT_END = _folded(words.DOT_AT_END)
_SPOKEN = set(_each(words.END_SPOKEN))
_NO_HOST = set(_each(words.NO_HOST))
_WEAK = set(_each(words.END_WEAK))
_NO_DOT = set(_each(words.NO_DOT_AFTER))
_CYRILLIC = _folded(words.END_CYRILLIC)         # ".ру" and the like, as they look
_DOT_SIGNS = sorted(_folded(words.DOT_SIGNS), key=lambda w: (-len(w), w))
_HTTP = {"http", "https", "hxxp", "hxxps", "htp", "htps"}
_APOSTROPHES = "'\u2019"

# Where _undotted has to look: a bracket, a "dot" of its own, a sign for one.
_stops = re.compile(r"""[(\[{<"'\-_*~|]|(?<!%s)(?:d|%s)|%s""" % (
    _L, "|".join(map(re.escape, sorted(_DOTS))), "|".join(map(re.escape, _DOT_SIGNS)))).search
_lone = re.compile(f"(?<!{_L}){_L}(?!{_L})").search
_places = re.compile(f"[.:]|(?<!{_L})[a-z0-9]").finditer
_address = re.compile(r"([0-9]{1,4})\.([0-9]{1,4})\.([0-9]{1,4})\.([0-9]{1,4})").match
_port = re.compile("[0-9]*").match


def _at(c, i):
    return c[i] if i < len(c) else " "


def _blanks(c, i):
    return _blanks_end(c, i).end()


def _mixed(own):
    """Letters of two scripts."""
    return any(x >= "\u0370" for x in own) and any(x < "\u0370" for x in own)


def _ending_end(t, i):
    """Where the ending at i ends: behind it may come Chinese without a blank,
    or more of ".рф"."""
    a, e = _ascii_end(t.c, i).end(), _own_end(t.c, i).end()
    return e if e != a and (t.o[i:e] in _ENDS or t.c[i:e] in _CYRILLIC) else a


def _spoken_end(t, i, at_end):
    e = _ending_end(t, i)
    end, own = t.c[i:e], t.o[i:e]
    if end not in _SPOKEN and own not in _SPOKEN and not (end in _CYRILLIC and _mixed(own)):
        return False
    return not at_end or _blanks(t.c, e) >= len(t.c) or _at(t.c, e) == "/"


def _path(c, i):
    if _at(c, i) == ":" and _digit(_at(c, i + 1)):
        i = _port(c, i + 1).end()
    return _at(c, i) in "/\\" and i + 1 < len(c) and (c[i + 1] in "?#@+" or _is_letter(c[i + 1]) is not None)


def _dot_end(t, i):
    """An English "dot" before more endings than those of END_SPOKEN: "example dot site"."""
    e = _ascii_end(t.c, i).end()
    own = t.o[i:e]
    kind = _ENDS.get(own)
    if kind is None:
        return False
    if _path(t.c, e):
        return kind <= LAND or own == "gg"
    return kind <= WORD and own != "lol" and _blanks(t.c, e) >= len(t.c)


def _dot_spelled(c, i):
    """ "d.o.t", "d-o-t": its end, or i."""
    s = _at(c, i + 1)
    if (c[i] == "d" and s in " .-_*" and _at(c, i + 2) in "o0" and _at(c, i + 3) == s and _at(c, i + 4) == "t"
            and not _is_letter(_at(c, i + 5))):
        return i + 5
    return i


def _stop_end(t, i, begin, out):
    """Whether a full stop is written at i in another way: where the text goes
    on behind it, else None. begin: where the text since the last stop begins,
    out: what was before."""
    c = t.c
    k = i
    while k > begin and c[k - 1] == " ":
        k -= 1
    # Something a name can end with comes before.
    if k == begin or not _is_letter(c[k - 1]):
        return None
    if not _is_letter(c[i]):
        j = _blanks(c, i + 1)
        dot = _at(c, j) == "."
        e = j + 1 if dot else _word_end(c, j).end()
        is_stop = dot or (e > j and (c[j:e] in _DOTS or c[j:e] in _DOT_SIGNS))
        k = _blanks(c, e)
        if not is_stop and e == j + 1 and c[j] == "d":
            is_stop = _spoken_end(t, _blanks(c, k + 1), False)      # "[d]"
        if is_stop and k < len(c) and c[k] in ")]}>\"'-_*~|" and _is_letter(_at(c, _blanks(c, k + 1))):
            return k + 1
        return None
    if i and not _is_letter(c[i - 1]):
        e = _word_end(c, i).end()
        w = c[i:e]
        if w in _DOTS and _at(c, e) == " ":
            n = _blanks(c, e)
            if _spoken_end(t, n, w in _DOT_AT_END):
                return e
            # "discord dot gg": said of an invite, the ending may be any of its own.
            b = k
            while b > begin and _is_letter(c[b - 1]):
                b -= 1
            if c[n:_ascii_end(c, n).end()] in _SERVICES.get(_host_key(c[b:k]), ()):
                return e
            if w[0] == "d" and _dot_end(t, n):
                before = _any_letters.findall("".join(out) + c[begin:i])
                if not before or before[-1] not in _NO_DOT:
                    return e
        z = _dot_spelled(c, i)
        if z > i and _spoken_end(t, _blanks(c, z), False):
            return z
    for s in _DOT_SIGNS:
        if c.startswith(s, i) and _spoken_end(t, _blanks(c, i + len(s)), False):
            return i + len(s)
    return None


def _undotted(t):
    """ "(.)", "[dot]", "example dot com", "example点com": a full stop."""
    c = t.c
    m = _stops(c)
    if not m:
        return t
    out, o, up, strong = [], [], [], []
    begin = 0
    while m:
        i = m.start()
        e = _stop_end(t, i, begin, out)
        if e is None:
            m = _stops(c, i + 1)
            continue
        while i > begin and c[i - 1] == " ":
            i -= 1
        out += c[begin:i], "."
        o += t.o[begin:i], "."
        up += t.up[begin:i], "0"
        strong += t.strong[begin:i], "1"
        begin = _blanks(c, e)
        m = _stops(c, begin)
    if not out:
        return t
    return Text("".join(out) + c[begin:], "".join(o) + t.o[begin:], "".join(up) + t.up[begin:], "".join(strong) + t.strong[begin:])


def _together(t):
    """A word spelled with one thing between its letters, "e x a m p l e . c o m",
    is put together. None when there is none."""
    c, size = t.c, len(t.c)
    keep, begin = [], 0         # the places that stay
    m = _lone(c)
    while m:
        i = p = end = m.start()
        between, n, run = None, 0, []
        while p < size and _is_letter(c[p]) and not _is_letter(_at(c, p + 1)):
            run.append(p)
            n += 1
            p += 1
            end = p
            # One thing between, and a stop with one on each side.
            if p < size and c[p] in " -_*~|,+=" and (between is None or c[p] == between):
                between = c[p]
                p += 1
            if p < size and c[p] in "./:":
                run.append(p)
                p += 1
                if p < size and c[p] in " -_*~|,+=" and (between is None or c[p] == between):
                    between = c[p]
                    p += 1
            if p == end:
                break
        if n >= 5:
            while not _is_letter(c[run[-1]]):
                run.pop()
            keep += range(begin, i)
            keep += run
            begin = end
        else:
            end = i + 1
        m = _lone(c, end)
    keep += range(begin, size)
    if len(keep) == size:
        return None
    return Text(*("".join([s[k] for k in keep]) for s in (c, t.o, t.up, t.strong)))


_PLAIN, _NAME, _JOINED = range(3)


def _code(t, i):
    """ "Ab12x" behind "discord gg": a code, not a word."""
    e, num, big, small = i, False, False, False
    while e < len(t.c) and (_ascii(t.c[e]) or t.c[e] == "_"):
        digit, upper = _digit(t.c[e]), t.up[e] == "1"
        num |= digit
        big |= e > i and upper
        small |= t.c[e] != "_" and not digit and not upper
        e += 1
    return (num and e - i >= 5) or (big and small and e - i >= 6)


def _slash_said(c, i):
    """ "gg slash ab12" """
    b = _blanks(c, i)
    e = _ascii_end(c, b).end()
    return b > i and c[b:e] == "slash" and _at(c, e) == " " and _ascii(_at(c, _blanks(c, e)))


def _host_at(t, d, how):
    """The full stop at d: is there a host before it and an ending behind it?"""
    c, size = t.c, len(t.c)
    if _at(c, d + 1) == "." or (d and c[d - 1] == "."):
        return False
    le = d
    while le and c[le - 1] == " ":
        le -= 1
    rs = _blanks(c, d + 1)
    strong = t.strong[d] == "1"
    tight = (le == d and rs == d + 1) or strong
    ls = le
    while ls and (c[ls - 1] in "-_" or _is_letter(c[ls - 1])):
        ls -= 1
    while ls < le and not _is_letter(c[ls]):
        ls += 1
    if ls == le:
        return False
    re_ = _ending_end(t, rs)
    if re_ == rs or re_ - rs > 12:
        return False
    end, own = c[rs:re_], t.o[rs:re_]
    if own in _ENDS:
        known = own
    elif end in _CYRILLIC and _mixed(own):
        known = "com"
    else:
        known = end
    kind = _ENDS.get(known)
    way = _path(c, re_)
    host = c[ls:le]

    # An invite or a short link.
    if end in _SERVICES.get(_host_key(host), ()) and not (ls and c[ls - 1] in _APOSTROPHES):
        if tight or way or _code(t, _blanks(c, re_)) or _slash_said(c, re_):
            return True
    if kind is None:
        return False

    letters = digits = others = 0       # others: in another script than Latin, whatever they look like
    dash = False
    for i in range(ls, le):
        if _digit(c[i]):
            digits += 1
        elif _is_letter(c[i]):
            letters += 1
            others += t.o[i] >= "\u0370"
        else:
            dash = True
    if letters + digits < 2 or (not letters and digits < 3):
        return False
    # Russian without a blank after the full stop: "вот.со мной". Written in
    # Cyrillic altogether only ".com" counts.
    if own != known and others == letters and end != "com" and all(x >= "\u0370" for x in own):
        return False

    more = ls >= 2 and c[ls - 1] == "." and _is_letter(c[ls - 2]) is not None     # another label before it
    first = ls
    while first and (c[first - 1] in ".-_+" or _is_letter(c[first - 1])):
        first -= 1
    mail = first >= 2 and c[first - 1] == "@" and _is_letter(c[first - 2]) is not None
    www = c.startswith("www.", first)
    if way or ((mail or www) and tight):
        return True
    if how == _NAME and tight and end == "gg":
        return True
    if not tight:
        # "I like it. Net worked": a blank only behind is the end of a sentence.
        return kind == SURE and le < d and (rs == d + 1 or end == "com" or t.up[rs] == "0") and letters >= 3
    # "das war gut.net so schlecht"
    if end == "net" and not strong and not more and not dash and not digits and letters < 5:
        return False
    if kind == SURE:
        return more or host + " " + end not in _NO_HOST
    if kind == PATH or how == _JOINED:
        return False
    if strong:
        return True
    n = _blanks(c, re_)
    # Only the first letter, and the host is small.
    capital = t.up[rs] == "1" and "1" not in t.up[rs + 1:re_] and "1" not in t.up[ls + 1:le]
    goes_on = re_ < n < size and _is_letter(c[n]) is not None
    odd = dash or (digits and letters >= 3) or (more and letters >= 3)
    if kind == LOOSE:
        return odd or (letters >= 10 and end not in ("lol", "vip"))
    if kind == WORD and not odd and letters < 7:
        return not goes_on and not capital and letters >= 5
    if kind == WORD or (kind == VERB and letters >= 7):
        return not (capital and goes_on)
    if capital:
        return False
    if kind == VERB:
        return odd
    return odd or (letters >= (8 if end in _WEAK else 5) and not _any_letters.search(c, re_))


def _numbers_at(c, i):
    """10.20.30.40:5060"""
    if i and (c[i - 1] == "." or _is_letter(c[i - 1])):
        return False
    m = _address(c, i)
    if not m or any(int(x) > 255 for x in m.groups()):
        return False
    i = m.end()
    if _at(c, i) == "/":
        return "a" <= _at(c, i + 1) <= "z"
    return _at(c, i) == ":" and 3 <= _port(c, i + 1).end() - i - 1 <= 5


def _word_at(t, i):
    """A word of ASCII begins at i: is it the beginning of a link?"""
    c, size = t.c, len(t.c)
    e = _ascii_end(c, i).end()
    w = c[i:e]
    if w in _HTTP:
        k, n = e, 0                                 # "http : / / example", "http:example"
        while k < size and c[k] in ":;/\\ ":
            n += c[k] != " "
            k += 1
        if _ascii(_at(c, k)) and (n > 1 or (n == 1 and _at(c, e) == ":" and k == e + 1)):
            return True
    if w == "xn" and c.startswith("--", e) and _ascii(_at(c, e + 2)):
        return True                                 # a name in another script, as browsers write it
    if w == "www":                                  # "www." and "www example com"; "www" alone is a laugh
        k, dot = e, _at(c, e) == "."
        while k < size and c[k] in ". ":
            k += 1
        h = k
        while h < size and (_ascii(c[h]) or (c[h] == "-" and h > k)):
            h += 1
        if k > e and h >= k + 2:
            if dot and (_at(c, h) == "." or h >= k + 3):
                return True
            z = h
            while z < size and c[z] in ". ":
                z += 1
            if z > h and _ENDS.get(c[z:_ascii_end(c, z).end()], PATH) <= LAND:
                return True
    after = _at(c, e)
    if after == "/" and _path(c, e) and _host_key(w) in _GLUED:
        return True
    # "example,com/ab"
    if after in ",;_*|~" and _ascii(_at(c, e + 1)) and e - i >= 3:
        z = _ascii_end(c, e + 1).end()
        end = c[e + 1:z]
        if _ENDS.get(end, PATH) <= SURE and _path(c, z):
            return True
        if after == "," and e - i >= 5 and end == "com" and z >= size:
            return True
    # "discord gg Ab12x", "discord|gg/ab": no full stop at all.
    endings = _SERVICES.get(_host_key(w))
    if endings is None:
        return False
    k = e
    while k < size and k < e + 3 and c[k] not in "/." and not _is_letter(c[k]):
        k += 1
    if w == "discord":                              # "discord invite code Ab12x"
        q, n = _blanks(c, e), 0
        while n < 2:
            a = _ascii_end(c, q).end()
            if c[q:a] not in ("invite", "inv", "code"):
                break
            q = _blanks(c, a)
            n += 1
        while n and q < size and c[q] in " :=>-":
            q += 1
        if n and _code(t, q):
            return True
    z = _ascii_end(c, k).end()
    if k > e and not (i and c[i - 1] in _APOSTROPHES) and c[k:z] in endings:
        q = z
        while q < size and c[q] in " :=>-":
            q += 1
        return bool(_path(c, z) or (_at(c, q) == "/" and _is_letter(_at(c, _blanks(c, q + 1)))) or (q > z and _code(t, q))
                    or _slash_said(c, z))
    return False


def _link_in(t, how):
    c = t.c
    for m in _places(c):
        i = m.start()
        ch = c[i]
        if ch == ".":
            if _host_at(t, i, how):
                return True
            # "example.c om"
            if (c[i + 1:i + 5] in ("c om", "co m") and i >= 3 and all(map(_is_letter, c[i - 3:i]))
                    and not _is_letter(_at(c, i + 5))):
                return True
        elif ch == ":":                             # scheme://
            if c.startswith("//", i + 1) and i >= 2 and _ascii(c[i - 1]) and _ascii(c[i - 2]) and _is_letter(_at(c, i + 3)):
                return True
        elif (_digit(ch) and _numbers_at(c, i)) or _word_at(t, i):
            return True
    # Blanks anywhere in it: "dis cord.gg/ab".
    if "." not in c or "/" not in c:
        return False
    tight = c.replace(" ", "").translate(_LEET)
    i = tight.find(".", 1)
    while 0 < i < len(tight) - 3:
        slash = tight.find("/", i)
        if slash < 0:
            return False
        if slash + 1 < len(tight) and _ascii(tight[slash + 1]):
            end = tight[i + 1:slash]
            for n in _LONG_SIZES:
                if n <= i and end in _LONG_SERVICES.get(tight[i - n:i], ()):
                    return True
        i = tight.find(".", i + 1)
    return False


def _without_pictures(s):
    """s without the pictures in it, but for those that stand for a letter or a stop."""
    out, run, flags = [], 0, False
    for i, ch in enumerate(s):
        if _is_picture(ch):
            if _regional(ch):
                if i >= run:
                    n, flags = _letters_at(s, i)
                    run = i + n
                means = not flags
            else:
                means = _undress(ord(ch)) != ord(ch) or ch in _ALIKE or ch in "\U0001f192\U0001f193"
            if not means:
                continue
        out.append(ch)
    return "".join(out)


def _link_text(s, how, folded=None):
    while True:
        t = _undotted(folded or _fold(s))
        if _link_in(t, how):
            return True
        j = _together(t)
        if j and _link_in(_undotted(j), how):
            return True
        if not _pictures.search(s):
            return False
        bare = _without_pictures(s)
        if len(bare) == len(s):
            return False
        s, folded = bare, None


# Words ------------------------------------------------------------------------

_tokens_in = re.compile(f"(?:{_L}|[$@€!](?<={_LETTER}.)(?={_LETTER})|[$@](?<!{_L}.)(?={_LETTER}))+").findall
_has_letter = re.compile(_LETTER).search


def _tokens(t):
    """The words of a text, each as it is compared: digits for letters read as
    letters, l as i, doubled letters once."""
    out = []
    for raw in _tokens_in(t.c):
        w = raw.translate(_LEET) if _has_letter(raw) else raw
        if _twice.search(w):
            kept = [w[0]]
            for i in range(1, len(w)):
                # "il" is not one letter twice, though both read as i.
                if w[i] != kept[-1] or (raw[i - 1] == "l") != (raw[i] == "l"):
                    kept.append(w[i])
            w = "".join(kept)
        # The Arabic article, also behind "and" or "with".
        for a in ("\u0648\u0627\u0644", "\u0628\u0627\u0644", "\u0627\u0644"):
            if w.startswith(a) and len(w) >= len(a) + 3:
                w = w[len(a):]
                break
        out.append(w)
    return out


def _squash(all_):
    return _twice.sub(r"\1", "".join(all_))


_GAP = "\x01"                   # where a harmless phrase was


class _Phrases:
    def __init__(self):
        self.exact, self.begins = {}, {}        # first word, or what it begins with -> [(what, [(word, any)])]
        self.longest = 0
        self.signs = {}                         # the first two letters -> [(what, whole)]
        self.wholes = []

    def add(self, text, what):
        for p in _each(text):
            parts, inner = [], False
            pieces = p.split(" ")
            for n, w in enumerate(pieces):
                star = w.endswith("*")
                inner |= star and n + 1 < len(pieces)
                made = _tokens(_fold(w.removesuffix("*")))
                parts += [(m, star and k + 1 == len(made)) for k, m in enumerate(made)]
            if not parts:
                continue
            whole = _squash([w for w, _ in parts])
            east = _eastern.search(whole) is not None
            if not east:
                word, star = parts[0]
                (self.begins if star else self.exact).setdefault(word, []).append((what, parts))
                if star:
                    self.longest = max(self.longest, len(word))
            if east or (not inner and len(whole) >= 7):
                self.signs.setdefault(whole[:2], []).append((what, whole))
                self.wholes.append(whole)

    def find(self, w):
        """Words in a row: [(what, where, how many)]."""
        out = []
        for i, first in enumerate(w):
            found = self.exact.get(first, ())
            for n in range(1, min(len(first), self.longest) + 1):
                more = self.begins.get(first[:n])
                if more:
                    found = [*found, *more]
            for what, parts in found:
                if i + len(parts) <= len(w) and all(
                        w[i + k].startswith(x) if star else w[i + k] == x for k, (x, star) in enumerate(parts) if k):
                    out.append((what, i, len(parts)))
        return out

    def find_in(self, s):
        """Anywhere, blanks or not: eastern ones, and long ones that somebody
        took apart. The kinds of them."""
        out = set()
        for i in range(len(s)):
            for what, whole in self.signs.get(s[i:i + 2], ()):
                if what not in out and s.startswith(whole, i):
                    out.add(what)
            for what, _ in self.signs.get(s[i], ()):        # one of a single letter
                out.add(what)
        return out


def _phrases(lists):
    p = _Phrases()
    for what, text in lists:
        p.add(text, what)
    return p


def _keys(*lists):
    return {_squash(_tokens(_fold(w))) for text in lists for w in _each(text)}


_SWINDLE = _phrases(words.SWINDLE)
_HARMLESS = _phrases(("", w) for w in words.HARMLESS)
_harmless_in = re.compile("|".join(map(re.escape, _HARMLESS.wholes)))
_OFFICE = _phrases([("", words.OFFICE)])
_COMMON = _keys(*words.COMMON)
_ASKED = _keys(words.ASKED)
_MESSENGER = _keys(words.MESSENGER)
_MESSENGER_SHORT = _keys(words.MESSENGER_SHORT)
_NO_HANDLE = _keys(words.NO_HANDLE)
_MONEY = _folded(words.CURRENCY)
_MONEY_EAST = tuple(_fold(w).c for w in _each(words.CURRENCY_CJK))
_POINTS = dict(zip(words.KINDS, words.POINTS))
_DEAL = {"Sell", "Trade", "Money", "Price", "Goods", "FreeGoods", "Crypto"}
_digits = re.compile("[0-9]").finditer
_phone_begins = re.compile(r"(?<![.:\-/,+])(?<!%s)[+0]" % _L).finditer


def _price(t):
    c = t.c

    def sign(i):
        return i < len(c) and t.o[i] in words.CURRENCY_SIGNS
    for m in _digits(c):
        i = m.start()
        if i and (sign(i - 1) or (i > 1 and c[i - 1] == " " and sign(i - 2))):
            return True
        if _digit(_at(c, i + 1)):
            continue
        k = _blanks(c, i + 1)
        if k > i + 2:
            continue
        if sign(k) or c[k:_word_end(c, k).end()] in _MONEY or c.startswith(_MONEY_EAST, k):
            return True
    return False


def _phone(c):
    """ "+49 151 23456789", "010-1234-5678". A date or a count is none."""
    for m in _phone_begins(c):
        i = m.start()
        plus = c[i] == "+"
        digits, groups = 0, [0]
        k = _blanks(c, i + 1) if plus else i
        while k < len(c) and digits <= 15:
            x = c[k]
            if _digit(x):
                digits += 1
                groups[-1] += 1
            elif x in " -()/" or (plus and x not in ".:%," and not _is_letter(x)):
                if groups[-1]:
                    groups.append(0)
            else:
                break
            k += 1
        if not groups[-1]:
            groups.pop()
        if not groups or digits > 15 or (k < len(c) and c[k] in ".:%"):
            continue
        if plus:
            if digits >= 9:
                return True
        elif 10 <= digits <= 12 and (groups == [2] * 5 or (groups[0] >= 3 and len(groups) <= 4)):
            return True
    return False


def _weight(s):
    return len(s) + len(_eastern.findall(s))


def _comparable(t):
    """What is left of a text to compare it: letters only, unless too few."""
    letters = _twice.sub(r"\1", "".join(_letters.findall(t.c)).translate(_LEET))
    return letters if _weight(letters) >= WAVE_LETTERS else t.c.replace(" ", "")


def _distance(a, b, most):
    """How many letters are to be changed, added or left out between the two
    (Myers 1999: a column of the table at a time, as the bits of a number);
    more than `most` is only said to be more."""
    top = 1 << (len(a) - 1)
    full = 2 * top - 1
    at = {}
    for i, x in enumerate(a):
        at[x] = at.get(x, 0) | 1 << i
    more, less, score, left = full, 0, len(a), len(b)
    for x in b:
        same = at.get(x, 0)
        across = ((same & more) + more ^ more) | same
        up, down = less | (full & ~(across | more)), more & across
        score += 1 if up & top else -1 if down & top else 0
        left -= 1
        if score - left > most:
            return most + 1
        up = up << 1 | 1
        more = (down << 1 | ~(same | less | up)) & full
        less = up & (same | less) & full
    return score


def _nearly(a, b):
    """At most one letter in ten apart."""
    if a == b:
        return True
    n = len(a)
    most = min(n, len(b)) // 10
    if not most or abs(n - len(b)) > most or _weight(a) < NEAR_LETTERS or _weight(b) < NEAR_LETTERS:
        return False
    # Of one piece more than letters may differ, one is there as it was, near
    # its place. Says no to nearly everything, in a moment.
    for k in range(most + 1):
        i, e = k * n // (most + 1), (k + 1) * n // (most + 1)
        if b.find(a[i:e], max(0, i - most), e + most) >= 0:
            return _distance(a, b, most) <= most
    return False


def _tally(s):
    n = [0] * 32
    for x in s:
        n[ord(x) & 31] += 1
    return n


def _kinds(t, all_):
    w = all_
    found = _HARMLESS.find(all_)
    if found:
        w = list(all_)
        for _, i, n in found:
            w[i:i + n] = [_GAP] * n
    s = _harmless_in.sub(lambda m: _GAP * len(m.group()), _squash(w))
    has = {what for what, _, _ in _SWINDLE.find(w)} | _SWINDLE.find_in(s)
    if _price(t):
        has.add("Price")
    if _phone(t.c):
        has.add("Phone")
    # "telegram exampleuser"; "dc exampleuser" only where something is sold.
    deal = not has.isdisjoint(_DEAL)
    for a, b in zip(all_, all_[1:]):
        if (a in _MESSENGER or (deal and a in _MESSENGER_SHORT)) and len(b) >= 5 and b not in _NO_HANDLE:
            has |= {"Handle", "Away"}
    # "free" and "skins" somewhere in it are as much as "free skins".
    if "Free" in has and "Goods" in has:
        has.add("FreeGoods")
    if "FreeGoods" in has:
        has -= {"Free", "Goods"}
    if "Staff" in has:
        has.discard("Support")
    return has


def _points(has):
    return sum(_POINTS[k] for k in has)


def _office(name):
    w = _tokens(_fold(name[:4 * TEXT_MOST]))
    return bool(_OFFICE.find(w) or _OFFICE.find_in(_squash(w)))


def _advert(name):
    """A name that sells something or wants to be written to. One word alone is a name."""
    t = _fold(name)
    w = _tokens(t)
    has = _kinds(t, w)
    return "FreeGoods" in has or ("Away" in has and len(w) > 1) or _points(has) >= MARK_NORMAL


def _letters_of(s):
    return "".join(_any_letters.findall(_fold(s[:TEXT_MOST]).c))


def _scam_points(t, all_, name=""):
    return _points(_kinds(t, all_)) + (3 if name and _office(name) else 0)


# The parts, also for tests ----------------------------------------------------

def link(text):
    return _link_text(text[:TEXT_MOST], _PLAIN)


def link_name(name):
    return _link_text(name[:TEXT_MOST], _NAME)


def scam(text, name=""):
    """Points: from MARK_NORMAL on it is a likely scam."""
    t = _fold(text[:TEXT_MOST])
    return _scam_points(t, _tokens(t), name)


def alike(a, b):
    """The same word to the eye."""
    x = _letters_of(a)
    return bool(x) and x == _letters_of(b)


_ours = re.compile("player[0-9]{4}").fullmatch


def safe_name(sender, name):
    """The name as it came, or "Player 1234" when it is a link or an advert
    itself, or looks like what we write instead."""
    if not _ours(_letters_of(name)) and not link_name(name) and not _advert(name[:TEXT_MOST]):
        return name
    return f"Player {sender % 10000:04d}"


_runs = re.compile(r"(.)\1{7,}", re.S).finditer
_TURKISH = set("ıİğĞşŞ")


def _skin(c):
    return SKINS[0] <= ord(c) <= SKINS[1]


def _fewer_pictures(s):
    """The first six."""
    kept, n, second, drop = [], 0, False, False     # second: second half of a flag
    for i, c in enumerate(s):
        if _is_picture(c) and not _skin(c):
            second = _regional(c) and i > 0 and _regional(s[i - 1]) and not second
            if not second and not (i and s[i - 1] == JOINER):
                n += 1
                drop = n > 6
        elif c != JOINER and c not in "\ufe0e\ufe0f" and not _skin(c):
            drop = False
            if c == " " and kept and kept[-1] == " ":
                continue
        if not drop:
            kept.append(c)
    return "".join(kept).rstrip(" ")


def calm(text):
    """The text as it came, or calmed: shouting, long runs, walls of pictures."""
    s = text[:4 * TEXT_MOST]
    low = s.translate(_lowers)
    # One sign over and over: three are enough. Not digits: 10000000 is a number.
    out, begin = [], 0
    for m in _runs(low):
        c = s[m.start()]
        if not _digit(c) and not _regional(c):
            out.append(s[begin:m.start() + 3])
            begin = m.end()
    if begin:
        s = "".join(out) + s[begin:]
        low = s.translate(_lowers)
    pictures = [c for c in _pictures.findall(s) if not _skin(c)]
    if len(pictures) > 10 and len(pictures) > sum(1 for c in s if _is_letter(c)):
        s = _fewer_pictures(s)
        low = s.translate(_lowers)
    # Shouting. Turkish has two letters i.
    big = sum(map(operator.ne, s, low))
    if big >= 15:               # seven in ten of more than twenty
        small = sum(1 for c, l in zip(s, low) if c == l and (
            (c < "\u0250" and _is_letter(c) and not _digit(c)) or "\u03ac" <= c <= "\u03ce" or "\u0430" <= c <= "\u045f"))
        if big + small > 20 and big * 10 >= (big + small) * 7:
            turkish = not _TURKISH.isdisjoint(s)
            first, out = True, []
            for c, l in zip(s, low):
                if c == l:
                    first = first and not _is_letter(c)
                else:
                    if not first:
                        c = "ı" if turkish and c == "I" else l
                    first = False
                out.append(c)
            s = "".join(out)
    return text if s == text[:4 * TEXT_MOST] else s


# Senders ----------------------------------------------------------------------

class Verdict:
    __slots__ = ("show", "why", "name", "text", "muted", "mute_seconds", "tell")

    def __init__(self):
        self.show, self.why = SHOW, ""
        self.name = ""          # to show: safe_name
        self.text = ""          # to show: calm
        self.muted = False      # a mute began with this message
        self.mute_seconds = 0.0     # how long; 0 = until the game ends
        self.tell = False       # say so in a grey line: not for everyone of a whole wave of bots


class _Sender:
    __slots__ = ("times", "over", "strikes", "since", "green", "waved", "said", "pieces", "last")

    def __init__(self):
        self.times = collections.deque()        # RATE_SECONDS
        self.over = 0           # dropped for the rate, since it last was quiet
        self.strikes, self.since = 0, 0.0       # the next strike fades FADE after this
        self.green = False      # Steam level 0
        self.waved = float("-inf")              # hidden as one of a wave
        self.said = collections.deque(maxlen=SAID_MOST)     # (at, plain), REPEATS
        self.pieces = collections.deque(maxlen=2)           # (at, text): the last short ones, SPLIT
        self.last = 0.0

    def fade(self, now):
        while self.strikes > 0 and now - self.since >= FADE:
            self.strikes -= 1
            self.since += FADE

    def quiet(self, now, seconds):
        while self.times and now - self.times[0] >= seconds:
            self.times.popleft()

    def split(self, text, now):
        """The last three short messages read as one."""
        if len(text) > SHORT:
            return False
        close = apart = text
        for at, piece in reversed(self.pieces):
            if now - at >= SPLIT:
                break
            close, apart = piece + close, piece + " " + apart
            if _link_text(close, _JOINED) or _link_text(apart, _JOINED):
                return True
        return False

    def remember(self, text, now):
        if len(text) > SHORT:
            self.pieces.clear()
        else:
            self.pieces.append((now, text))

    def repeated(self, plain, now):
        while self.said and now - self.said[0][0] >= REPEATS:
            self.said.popleft()
        most = SHORT_AGAIN if _weight(plain) < WAVE_LETTERS else 1
        for _, x in self.said:
            most -= _nearly(x, plain)
            if most <= 0:
                return True
        return False


class _Mute:
    __slots__ = ("until", "times", "at")

    def __init__(self, now):
        self.until, self.times, self.at = 0.0, 0, now


class _Group:
    __slots__ = ("plain", "letters", "who", "at")

    def __init__(self, plain, letters, who, now):
        self.plain, self.letters, self.who, self.at = plain, letters, [who], now


class Guard:
    """One for what comes in, one of its own for what the player sends."""

    def __init__(self):
        self.filter = NORMAL
        self.senders, self.mutes = {}, {}       # Steam id -> _Sender, _Mute
        self.groups = []
        self.told = collections.deque()
        self.me = _Sender()

    def _of(self, sender, now):
        s = self.senders.get(sender)
        if s is None:
            if len(self.senders) >= SENDERS_MOST:
                # First whoever has nothing against him and was quiet longest. Mutes are kept apart.
                self.senders = {k: x for k, x in self.senders.items() if now - x.last < FADE * STRIKES_MOST}
                if len(self.senders) >= SENDERS_MOST:
                    del self.senders[min(self.senders, key=lambda k: self._rank(k, now))]
            s = self.senders[sender] = _Sender()
        s.last = now
        return s

    def _rank(self, sender, now):
        s = self.senders[sender]
        return s.strikes > 0 and now - s.last < FADE, s.last, sender

    def _strike(self, s, sender, n, now, v):
        """True: a mute began."""
        s.fade(now)
        if not s.strikes:
            s.since = now
        s.strikes += n
        if s.strikes < STRIKES_MOST:
            return False
        s.strikes = 0
        m = self.mutes.get(sender)
        if m is None:
            if len(self.mutes) >= MUTES_MOST:
                del self.mutes[min(self.mutes, key=lambda k: (self.mutes[k].until > now, self.mutes[k].at, k))]
            m = self.mutes[sender] = _Mute(now)
        m.times += 1
        m.at = now
        m.until = float("inf") if m.times > 1 else now + MUTE
        v.muted, v.mute_seconds = True, 0.0 if m.times > 1 else MUTE
        while self.told and now - self.told[0] >= 60:
            self.told.popleft()
        v.tell = len(self.told) < TELL_MOST
        if v.tell:
            self.told.append(now)
        return True

    def muted(self, sender, now):
        m = self.mutes.get(sender)
        return m is not None and now < m.until

    def strikes(self, sender, now):
        s = self.senders.get(sender)
        return max(0, s.strikes - int((now - s.since) / FADE)) if s else 0

    def recent(self, sender, now):
        """Taken in, in the last RATE_SECONDS."""
        s = self.senders.get(sender)
        return sum(1 for at in s.times if now - at < RATE_SECONDS) if s else 0

    def forgive(self, sender):
        """The player undoes a mute: strikes and mutes forgotten."""
        self.mutes.pop(sender, None)
        if sender in self.senders:
            self.senders[sender].strikes = self.senders[sender].over = 0

    def forgive_all(self):
        self.mutes.clear()
        for s in self.senders.values():
            s.strikes = s.over = 0

    def _wave(self, sender, plain, now):
        """The third sender of one text, and all after him; of a short one,
        which many may mean, the sixth."""
        if _weight(plain) < WAVE_LETTERS:
            return False
        self.groups = [g for g in self.groups if now - g.at < WAVES]
        letters, far, looked = _tally(plain), len(plain) // 10 * 2, 0
        for g in self.groups:
            if g.plain != plain:
                if abs(len(g.plain) - len(plain)) > far or sum(map(abs, map(operator.sub, letters, g.letters))) > far:
                    continue
                looked += 1
                if looked > 12 or not _nearly(g.plain, plain):
                    continue
            g.at = now
            most = SHORT_WAVE_OF if _weight(g.plain) < NEAR_LETTERS else WAVE_OF
            if sender not in g.who and len(g.who) < most:
                g.who.append(sender)
            return len(g.who) >= most
        if len(self.groups) >= GROUPS_MOST:
            self.groups.remove(min(self.groups, key=lambda g: g.at))
        self.groups.append(_Group(plain, letters, sender, now))
        return False

    # Judging ------------------------------------------------------------------

    def judge(self, sender, name, text, now, level=None):
        """One message from the room, cleaned. Only for senders who are not
        muted by the player. level: Steam's, when it is known."""
        v = Verdict()
        self._judge(v, sender, name, text, now, level)
        if v.show != HIDE or v.muted:
            v.name = safe_name(sender, name)
        return v

    def _judge(self, v, sender, name, text, now, level):
        def hide(why):
            v.show, v.why = HIDE, why
        if self.muted(sender, now):
            return hide(MUTED)
        s = self._of(sender, now)
        s.fade(now)
        if level == 0 and not s.green:
            s.green = True
            if not s.strikes:
                s.since = now
            s.strikes += 2
        s.quiet(now, RATE_SECONDS)
        if not s.times:
            s.over = 0
        if len(s.times) >= (1 if s.green else MOST):
            # The first one too many counts, then every fifth. A newcomer has only one: his first four are free.
            s.over += 1
            if s.over % MOST == (0 if s.green else 1):
                self._strike(s, sender, 1, now, v)
            return hide(RATE)
        s.times.append(now)

        t = text[:TEXT_MOST]
        folded = _fold(t)
        # What will be seen counts as well: calming takes signs out.
        v.text = calm(text)
        seen = "" if v.text == text else v.text[:TEXT_MOST]
        if _link_text(t, _PLAIN, folded) or (seen and _link_text(seen, _PLAIN)) or s.split(t, now):
            s.pieces.clear()
            self._strike(s, sender, 2, now, v)
            return hide(LINK)
        s.remember(t, now)
        said = _tokens(folded)
        likely = False
        if self.filter != OFF:
            mark = MARK_STRICT if self.filter == STRICT else MARK_NORMAL
            likely = _scam_points(folded, said, name) >= mark or (seen != "" and scam(seen, name) >= mark)
        if likely and self._strike(s, sender, 1, now, v):
            return hide(SCAM)
        key = _squash(said)
        if key not in _COMMON:
            plain = _comparable(folded)
            # A repeat first: what nobody sees keeps no wave going.
            if s.repeated(plain, now):
                return hide(REPEAT)
            if key not in _ASKED and self._wave(sender, plain, now):
                # Once may be chance: others can have said his sentence on purpose.
                if now - s.waved < FADE:
                    self._strike(s, sender, 2, now, v)
                s.waved = now
                return hide(WAVE)
            s.said.append((now, plain))
        if likely:
            v.show, v.why = FOLDED, SCAM

    def own(self, text, now, green=False):
        """The player's own message before it is sent. SHOW and FOLDED: may go
        (FOLDED: others will see it folded up), and is remembered. HIDE: nobody
        would see it; why says what to tell the player. Never mutes. green: his
        own Steam level is 0."""
        v, me = Verdict(), self.me
        v.text = text
        me.quiet(now, OWN_SECONDS)
        t = text[:TEXT_MOST]
        folded = _fold(t)
        calmed = calm(text)
        seen = "" if calmed == text else calmed[:TEXT_MOST]
        said, plain = _tokens(folded), None
        if len(me.times) >= (1 if green else MOST):
            v.why = RATE
        elif _link_text(t, _PLAIN, folded) or (seen and _link_text(seen, _PLAIN)) or me.split(t, now):
            v.why = LINK
        elif _squash(said) not in _COMMON:
            plain = _comparable(folded)
            if me.repeated(plain, now):
                v.why = REPEAT
        if v.why:
            v.show = HIDE
            return v
        me.times.append(now)
        me.remember(t, now)
        if plain:
            me.said.append((now, plain))
        if _scam_points(folded, said) >= MARK_NORMAL or (seen and scam(seen) >= MARK_NORMAL):
            v.show, v.why = FOLDED, SCAM
        return v

    def own_failed(self, text):
        """It was not sent after all: may be said again."""
        plain = _comparable(_fold(text[:TEXT_MOST]))
        for i in range(len(self.me.said) - 1, -1, -1):
            if self.me.said[i][1] == plain:
                del self.me.said[i]
                break
