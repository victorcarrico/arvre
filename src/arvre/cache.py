"""Persistent, disposable cache of parsed session metadata and text.

Parsing every line of every session file with json.loads is the entire cost
of a scan -- 99% of it, measured on a 300-session / 650 MB corpus
(docs/plan-0.3.md). This cache lets a warm run skip that work for any file
whose (mtime, size) -- and title sidecar mtime -- haven't changed, which cut
that scan from ~2.8s to ~6ms in the same measurement.

The same parse also yields each session's searchable text, which goes in a
second file that is only read when a search first needs it (see TextCache).

Safe to delete at any time: deleting it only costs one slow rescan. Never
written anywhere under ~/.claude -- that directory belongs to Claude Code.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from arvre.scanner import Session, UUID_PREFIX_LEN, parse_ts, session_text

CACHE_VERSION = 1
TEXT_VERSION = 1

MISS = object()  # returned by ScanCache.lookup() on a miss; a hit may legitimately be None


def default_cache_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "arvre" / "scan-v1.json"


def text_cache_path(scan_path: Path) -> Path:
    return scan_path.with_name("text-v1.json")


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, path)


class TextCache:
    """Each session's searchable text, valid for the (mtime, size) it was
    read at. It is megabytes where the scan cache is kilobytes, so its file
    is read only when a search first asks for a text, never at startup."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path  # read on first use; None keeps the texts in memory only
        self._entries: dict[str, tuple[int, int, str]] = {}
        self.dirty = False

    def store(self, path_str: str, mtime_ns: int, size: int, text: str) -> None:
        self._entries[path_str] = (mtime_ns, size, text)
        self.dirty = True

    def get(self, path_str: str, mtime_ns: int, size: int) -> str | None:
        """The text, or None if nothing stored matches this (mtime, size)."""
        self._read_file()
        entry = self._entries.get(path_str)
        if entry is None or entry[:2] != (mtime_ns, size):
            return None
        return entry[2]

    def _read_file(self) -> None:
        if self._path is None:
            return
        path, self._path = self._path, None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if raw.get("version") != TEXT_VERSION:
            return
        for path_str, entry in raw.get("sessions", {}).items():
            if path_str in self._entries:
                continue  # stored during this run, so newer than the file
            try:
                mtime_ns, size, text = entry
                self._entries[path_str] = (int(mtime_ns), int(size), str(text))
            except (TypeError, ValueError):
                continue  # one corrupt entry doesn't invalidate the rest

    def save(self, path: Path) -> None:
        if not self.dirty:
            return
        self._read_file()  # keep the texts this run never touched
        # Claude Code deletes old session files; without this their text would pile up here.
        sessions = {path_str: list(entry) for path_str, entry in self._entries.items() if os.path.exists(path_str)}
        _write_json(path, {"version": TEXT_VERSION, "sessions": sessions})
        self.dirty = False


@dataclass(frozen=True)
class _Entry:
    mtime_ns: int
    size: int
    title_mtime_ns: int
    session: Session | None  # None means "parsed, but had no messages"


class ScanCache:
    """Maps a session file's path to its already-parsed Session, valid as
    long as the file's (mtime, size) and its title sidecar's mtime match."""

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}
        self.texts = TextCache()
        self.dirty = False

    @classmethod
    def load(cls, path: Path | None = None) -> "ScanCache":
        cache = cls()
        path = path or default_cache_path()
        text_path = text_cache_path(path)
        if not text_path.exists():
            # No text yet (the first run with search, or the file was deleted):
            # start cold, so the one full parse that follows builds it.
            return cache
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cache
        if raw.get("version") != CACHE_VERSION:
            return cache
        cache.texts = TextCache(text_path)
        for path_str, entry in raw.get("sessions", {}).items():
            try:
                cache._entries[path_str] = _entry_from_json(path_str, entry)
            except (KeyError, TypeError, ValueError):
                continue  # one corrupt entry doesn't invalidate the rest
        return cache

    def save(self, path: Path | None = None) -> None:
        path = path or default_cache_path()
        self.texts.save(text_cache_path(path))
        if not self.dirty:
            return
        payload = {
            "version": CACHE_VERSION,
            "sessions": {path_str: _entry_to_json(entry) for path_str, entry in self._entries.items()},
        }
        _write_json(path, payload)
        self.dirty = False

    def lookup(self, path_str: str, mtime_ns: int, size: int, title_mtime_ns: int) -> Session | None:
        """Returns the cached Session (or None, for a known-empty file) on a
        hit, or the MISS sentinel if nothing cached matches this key."""
        entry = self._entries.get(path_str)
        if entry is None:
            return MISS
        if (entry.mtime_ns, entry.size, entry.title_mtime_ns) != (mtime_ns, size, title_mtime_ns):
            return MISS
        return entry.session

    def store(
        self,
        path_str: str,
        mtime_ns: int,
        size: int,
        title_mtime_ns: int,
        session: Session | None,
        text: str = "",
    ) -> None:
        self._entries[path_str] = _Entry(mtime_ns, size, title_mtime_ns, session)
        self.texts.store(path_str, mtime_ns, size, text)
        self.dirty = True

    def text_of(self, session: Session) -> str:
        """The session's searchable text as of the last scan. Comes from the
        text cache; if that has nothing current (its file was lost, or was
        written by a run that ended before saving), the session file is read
        again for it."""
        path_str = str(session.path)
        entry = self._entries.get(path_str)
        if entry is None:  # not scanned through this cache, so there is no key to check against
            return session_text(session.path)
        text = self.texts.get(path_str, entry.mtime_ns, entry.size)
        if text is None:
            text = session_text(session.path)
            self.texts.store(path_str, entry.mtime_ns, entry.size, text)
        return text


def _entry_to_json(entry: _Entry) -> dict:
    data: dict = {"mtime_ns": entry.mtime_ns, "size": entry.size, "title_mtime_ns": entry.title_mtime_ns}
    if entry.session is not None:
        s = entry.session
        data["session"] = {
            "id": s.id,
            "cwd": s.cwd,
            "name": s.name,
            "first": s.first_ts.isoformat(),
            "last": s.last_ts.isoformat(),
            "branch": s.branch,
            "created": s.created,
            # Fixed-width uuids concatenated into one string: ~3x smaller and
            # ~9x faster to load than a JSON array (docs/plan-0.3.md).
            "u": "".join(sorted(s.uuids)),
        }
    return data


def _entry_from_json(path_str: str, data: dict) -> _Entry:
    session_data = data.get("session")
    session = None
    if session_data is not None:
        blob = session_data.get("u", "")
        uuids = frozenset(blob[i : i + UUID_PREFIX_LEN] for i in range(0, len(blob), UUID_PREFIX_LEN))
        session = Session(
            id=session_data["id"],
            path=Path(path_str),
            cwd=session_data["cwd"],
            name=session_data["name"],
            first_ts=parse_ts(session_data["first"]),
            last_ts=parse_ts(session_data["last"]),
            branch=session_data["branch"],
            created=session_data["created"],
            uuids=uuids,
        )
    return _Entry(data["mtime_ns"], data["size"], data.get("title_mtime_ns", 0), session)
