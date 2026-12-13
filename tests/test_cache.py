import json

from conftest import fake_uuid, message, write_session, write_title_sidecar

from arvre.cache import MISS, ScanCache, text_cache_path
from arvre.forks import link_forks
from arvre.scanner import UUID_PREFIX_LEN, discover

SID = "aaaaaaaa-0000-0000-0000-000000000001"


def test_cold_scan_then_warm_scan_yield_identical_sessions(projects_root):
    cache = ScanCache()
    cold = discover(projects_root, cache)
    assert cache.dirty  # new entries were stored

    warm = discover(projects_root, cache)
    assert warm.keys() == cold.keys()
    for sid in cold:
        assert warm[sid].name == cold[sid].name
        assert warm[sid].uuids == cold[sid].uuids
        assert warm[sid].last_ts == cold[sid].last_ts


def test_changed_file_invalidates_its_cache_entry(projects_root):
    cache = ScanCache()
    before = discover(projects_root, cache)

    write_session(projects_root, SID, [message("u1", 3.2), message("u2", 0.1, kind="assistant")])

    after = discover(projects_root, cache)
    assert after[SID].uuids == {fake_uuid("u1")[:UUID_PREFIX_LEN], fake_uuid("u2")[:UUID_PREFIX_LEN]}
    assert after[SID].last_ts != before[SID].last_ts


def test_lookup_reports_miss_for_an_unknown_or_stale_key(projects_root, tmp_path):
    cache = ScanCache()
    path = tmp_path / "x.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    assert cache.lookup(str(path), 1, 2, 0) is MISS
    cache.store(str(path), 1, 2, 0, None)
    assert cache.lookup(str(path), 1, 2, 0) is None  # a hit can legitimately be None
    assert cache.lookup(str(path), 1, 3, 0) is MISS  # size changed
    assert cache.lookup(str(path), 9, 2, 0) is MISS  # mtime changed
    assert cache.lookup(str(path), 1, 2, 7) is MISS  # title sidecar mtime changed


def test_save_and_load_round_trip_through_disk(projects_root, tmp_path):
    cache_path = tmp_path / "scan-v1.json"
    cache = ScanCache()
    sessions = discover(projects_root, cache)
    link_forks(sessions)
    cache.save(cache_path)
    assert cache_path.exists()

    loaded = ScanCache.load(cache_path)
    reloaded = discover(projects_root, loaded)
    # Nothing on disk changed, so every lookup should be a cache hit and the
    # reloaded sessions should match exactly, fork links included.
    assert not loaded.dirty
    assert reloaded.keys() == sessions.keys()
    for sid in sessions:
        assert reloaded[sid].uuids == sessions[sid].uuids
        assert reloaded[sid].cwd == sessions[sid].cwd
        assert reloaded[sid].name == sessions[sid].name


def test_save_is_a_noop_when_not_dirty(tmp_path):
    cache_path = tmp_path / "scan-v1.json"
    ScanCache().save(cache_path)
    assert not cache_path.exists()


def test_load_ignores_a_corrupt_file(tmp_path):
    cache_path = tmp_path / "scan-v1.json"
    cache_path.write_text("not json", encoding="utf-8")
    cache = ScanCache.load(cache_path)
    assert cache.lookup("whatever", 1, 2, 0) is MISS


def test_load_ignores_a_different_cache_version(tmp_path):
    cache_path = tmp_path / "scan-v1.json"
    cache_path.write_text('{"version": 999, "sessions": {}}', encoding="utf-8")
    cache = ScanCache.load(cache_path)
    assert cache.lookup("whatever", 1, 2, 0) is MISS


def said(kind: str, content) -> dict:
    return {"message": {"role": kind, "content": content}}


def test_scan_collects_prompts_and_replies_but_not_tools_thinking_or_subagents(projects_root):
    reply = [
        {"type": "thinking", "thinking": "private reasoning"},
        {"type": "text", "text": "Done, see auth.py."},
        {"type": "tool_use", "name": "Bash", "input": {"command": "grep secret"}},
    ]
    write_session(
        projects_root,
        SID,
        [
            message("u1", 3.2, **said("user", "rotate the token")),
            message("u2", 3.1, kind="assistant", **said("assistant", reply)),
            message("u3", 3.0, **said("user", [{"type": "tool_result", "content": "huge tool output"}])),
            message("u4", 2.9, isMeta=True, **said("user", "inserted by Claude Code")),
            message("u5", 2.8, isSidechain=True, **said("user", "subagent chatter")),
        ],
    )
    cache = ScanCache()
    sessions = discover(projects_root, cache)
    assert cache.text_of(sessions[SID]) == "rotate the token\nDone, see auth.py."


def test_changed_file_gets_fresh_text(projects_root):
    cache = ScanCache()
    discover(projects_root, cache)
    write_session(projects_root, SID, [message("u1", 3.2, **said("user", "a new prompt"))])
    sessions = discover(projects_root, cache)
    assert cache.text_of(sessions[SID]) == "a new prompt"


def test_text_file_round_trips_and_is_not_read_until_a_text_is_asked_for(projects_root, tmp_path):
    cache_path = tmp_path / "scan-v1.json"
    cache = ScanCache()
    sessions = discover(projects_root, cache)
    cache.save(cache_path)
    text_file = text_cache_path(cache_path)

    loaded = ScanCache.load(cache_path)
    # Change the file after load(): the answer can only show the change if
    # load() left the file unread.
    raw = json.loads(text_file.read_text(encoding="utf-8"))
    raw["sessions"][str(sessions[SID].path)][2] = "swapped in after load"
    text_file.write_text(json.dumps(raw), encoding="utf-8")

    reloaded = discover(projects_root, loaded)
    assert loaded.text_of(reloaded[SID]) == "swapped in after load"


def test_without_its_text_file_the_cache_starts_cold_and_rebuilds_it(projects_root, tmp_path):
    cache_path = tmp_path / "scan-v1.json"
    cache = ScanCache()
    discover(projects_root, cache)
    cache.save(cache_path)
    text_cache_path(cache_path).unlink()

    loaded = ScanCache.load(cache_path)
    sessions = discover(projects_root, loaded)
    assert loaded.dirty  # every file was parsed again
    assert loaded.text_of(sessions[SID]) == "hi\nhi"
    loaded.save(cache_path)
    assert text_cache_path(cache_path).exists()


def test_text_missing_from_the_text_file_is_read_from_the_session_and_kept(projects_root, tmp_path):
    # As after a run that saved the scan cache and was killed before saving the text.
    cache_path = tmp_path / "scan-v1.json"
    cache = ScanCache()
    discover(projects_root, cache)
    cache.save(cache_path)
    text_cache_path(cache_path).write_text('{"version": 1, "sessions": {}}', encoding="utf-8")

    loaded = ScanCache.load(cache_path)
    sessions = discover(projects_root, loaded)
    assert not loaded.dirty  # the scan itself was all cache hits
    assert loaded.text_of(sessions[SID]) == "hi\nhi"

    loaded.save(cache_path)
    saved = json.loads(text_cache_path(cache_path).read_text(encoding="utf-8"))["sessions"]
    assert saved[str(sessions[SID].path)][2] == "hi\nhi"


def test_saving_drops_the_text_of_sessions_whose_files_are_gone(projects_root, tmp_path):
    cache_path = tmp_path / "scan-v1.json"
    cache = ScanCache()
    sessions = discover(projects_root, cache)
    gone = sessions[SID].path
    gone.unlink()
    cache.save(cache_path)

    saved = json.loads(text_cache_path(cache_path).read_text(encoding="utf-8"))["sessions"]
    assert str(gone) not in saved
    assert saved  # the sessions that still exist are kept


def test_sidecar_rename_invalidates_cache_even_if_the_jsonl_is_untouched(projects_root):
    cache = ScanCache()
    before = discover(projects_root, cache)
    assert before[SID].name == "Auth refactor"

    write_title_sidecar(projects_root, SID, "Renamed later")
    after = discover(projects_root, cache)
    assert after[SID].name == "Renamed later"
