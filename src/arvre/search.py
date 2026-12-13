"""Filter sessions by a typed query.

Every word of the query has to be found in a session, either in its title,
folder or branch (loosely: see fuzzy) or in its message text (verbatim). The
text is matched verbatim because over thousands of characters a loose match
finds nearly any word, which would filter nothing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from arvre.scanner import Session

HOME = os.path.expanduser("~")


@dataclass(frozen=True)
class Haystack:
    """What one session is searched in, already lower-cased."""

    fields: tuple[str, ...]  # title, folder, branch
    text: str  # prompts and replies


def haystack_for(session: Session, text: str) -> Haystack:
    # Without the home directory, which every folder shares: on macOS it would
    # make "user" match every session.
    folder = session.cwd
    if folder == HOME or folder.startswith(HOME + os.sep):
        folder = "~" + folder[len(HOME) :]
    return Haystack((session.name.lower(), folder.lower(), session.branch.lower()), text.lower())


def query_words(query: str) -> list[str]:
    return query.lower().split()


@lru_cache(maxsize=8192)
def _word_starts(haystack: str) -> frozenset[int]:
    return frozenset(
        i for i, ch in enumerate(haystack) if ch.isalnum() and (i == 0 or not haystack[i - 1].isalnum())
    )


def fuzzy(needle: str, haystack: str) -> bool:
    """True if `needle` is in `haystack` verbatim, or as an abbreviation of
    it: its characters in order from the start of a word, each one either
    continuing that word or starting a later one. So "authref" and "ar" find
    "auth refactor", but letters that are merely scattered through it don't.
    (The graph shows matches in tree order rather than best first, so a looser
    rule would only add noise.) Both arguments must be lower case."""
    if needle in haystack:
        return True
    starts = _word_starts(haystack)
    # Where the last matched character can sit, across every way of matching so far.
    ends = {i for i in starts if haystack[i] == needle[0]}
    for ch in needle[1:]:
        if not ends:
            return False
        earliest = min(ends)
        ends = {i + 1 for i in ends if haystack[i + 1 : i + 2] == ch} | {
            i for i in starts if i > earliest and haystack[i] == ch
        }
    return bool(ends)


def matching_ids(query: str, haystacks: dict[str, Haystack]) -> set[str]:
    """Ids of the sessions in which every word of the query is found."""
    words = query_words(query)
    return {
        sid
        for sid, hay in haystacks.items()
        if all(any(fuzzy(word, field) for field in hay.fields) or word in hay.text for word in words)
    }


def excerpt(text: str, query: str, width: int = 70) -> str:
    """One line of `text` around the first query word found in it, or "" if none is."""
    lowered = text.lower()
    for word in query_words(query):
        at = lowered.find(word)
        if at < 0:
            continue
        start = max(0, at - width // 3)
        end = start + width
        line = " ".join(text[start:end].split())
        return ("…" if start > 0 else "") + line + ("…" if end < len(text) else "")
    return ""
