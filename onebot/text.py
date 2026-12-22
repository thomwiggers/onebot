"""Helpers for putting text from external services in an IRC message."""

import re
import unicodedata

# Characters that render as blanks, but that Unicode doesn't consider whitespace
_BLANKS = re.compile("[\u115f\u1160\u2800\u3164\uffa0]")


def single_line(text: str) -> str:
    r"""Collapse whitespace and blanks, and drop control characters.

    >>> single_line("  foo\r\n\u00a0 \u2800 bar\x00\t ")
    'foo bar'
    """
    text = " ".join(_BLANKS.sub(" ", text).split())
    return "".join(c for c in text if unicodedata.category(c) != "Cc")


def shorten(text: str, max_bytes: int) -> str:
    """Cut text to at most max_bytes of UTF-8, marking the cut with an ellipsis.

    >>> shorten("foo", 3)
    'foo'
    >>> shorten("foo bar baz", 9)
    'foo ba…'
    """
    encoded = text.encode()
    if len(encoded) <= max_bytes:
        return text
    cut = encoded[: max_bytes - len("…".encode())].decode(errors="ignore")
    return f"{cut.rstrip()}…"
