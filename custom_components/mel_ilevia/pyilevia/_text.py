"""Text helpers: disruption HTML to plain text, and name normalisation."""

from __future__ import annotations

import html
import re
import unicodedata

_LINE_BREAK_TAGS = re.compile(r"<\s*(?:br\s*/?|/p|/div|/li)\s*>", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")
_HREF = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
_SPACES = re.compile("[ \t\u00a0\u202f]+")
_LIGATURES = str.maketrans({"œ": "oe", "Œ": "oe", "æ": "ae", "Æ": "ae"})
_NON_ALNUM = re.compile(r"[^0-9a-z]+")


def html_to_text(value: str) -> str:
    """Render a disruption message as plain text: tags dropped, breaks kept as newlines."""
    text = html.unescape(_TAGS.sub("", _LINE_BREAK_TAGS.sub("\n", value)))
    lines = (_SPACES.sub(" ", line.translate(_INVISIBLE)).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def extract_links(value: str) -> tuple[str, ...]:
    """URLs of the links in a disruption message, in order, without duplicates."""
    return tuple(dict.fromkeys(html.unescape(url) for url in _HREF.findall(value)))


def normalize(value: str) -> str:
    """Comparison form of a name: lower case, no accents, words split on anything else.

    ``"L'OCTROI"``, ``"L OCTROI"`` and ``"l\u2019Octroi"`` (curly apostrophe) all give ``"l octroi"``.
    """
    decomposed = unicodedata.normalize("NFKD", value.translate(_LIGATURES))
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _NON_ALNUM.sub(" ", stripped.casefold()).strip()
