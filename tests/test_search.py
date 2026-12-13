from arvre import search
from arvre.scanner import discover
from arvre.search import Haystack, excerpt, fuzzy, haystack_for, matching_ids

ROOT = "aaaaaaaa-0000-0000-0000-000000000001"


def hay(title: str = "", folder: str = "", branch: str = "", text: str = "") -> Haystack:
    return Haystack((title, folder, branch), text)


def test_fuzzy_finds_a_verbatim_fragment_anywhere():
    assert fuzzy("auth", "auth refactor")
    assert fuzzy("efac", "auth refactor")  # mid-word
    assert fuzzy("flow-sm", "arvre flow-sm view")


def test_fuzzy_finds_an_abbreviation_made_from_word_starts():
    assert fuzzy("ar", "auth refactor")
    assert fuzzy("authref", "auth refactor")
    assert fuzzy("pct", "pond critter tracker")
    assert fuzzy("flsm", "arvre flow-sm view")  # punctuation separates words too
    assert fuzzy("feasea", "feature/search")


def test_fuzzy_rejects_letters_that_are_only_scattered_through_the_text():
    assert not fuzzy("atr", "auth refactor")  # the t is neither next to the a nor at a word start
    assert not fuzzy("uf", "auth refactor")  # an abbreviation has to begin at a word start
    assert not fuzzy("tok", "try the other approach")
    assert not fuzzy("auth", "")


def test_every_word_must_be_found_but_each_can_be_found_in_a_different_place():
    haystacks = {
        "both": hay(title="auth refactor", text="we should rotate the token"),
        "title-only": hay(title="auth refactor", text="nothing relevant"),
        "text-only": hay(title="billing", text="rotate the token"),
    }
    assert matching_ids("auth token", haystacks) == {"both"}
    assert matching_ids("TOKEN", haystacks) == {"both", "text-only"}  # the query's case doesn't matter
    assert matching_ids("auth", haystacks) == {"both", "title-only"}


def test_message_text_is_matched_verbatim_not_as_an_abbreviation():
    haystacks = {"a": hay(title="untitled", text="the pond critter tracker")}
    assert matching_ids("critter", haystacks) == {"a"}
    assert matching_ids("pct", haystacks) == set()


def test_folder_and_branch_are_searched_like_the_title():
    haystacks = {"a": hay(title="untitled", folder="~/code/arvre", branch="feature/search")}
    assert matching_ids("arvre", haystacks) == {"a"}
    assert matching_ids("feasea", haystacks) == {"a"}
    assert matching_ids("elsewhere", haystacks) == set()


def test_haystack_is_lower_case_and_leaves_the_home_directory_out_of_the_folder(projects_root, monkeypatch):
    monkeypatch.setattr(search, "HOME", "/Users/me")
    session = discover(projects_root)[ROOT]
    built = haystack_for(session, "Fix The TOKEN")
    assert built.fields == ("auth refactor", "~/project", "main")
    assert built.text == "fix the token"
    # Otherwise "user" would match every session on macOS, by way of /Users.
    assert matching_ids("user", {ROOT: built}) == set()


def test_excerpt_is_one_line_around_the_first_word_found():
    text = "intro " * 30 + "then the Token\nrefresh failed " + "outro " * 30
    line = excerpt(text, "missing token")
    assert "then the Token refresh failed" in line  # original case, the line break folded away
    assert line.startswith("…") and line.endswith("…")
    assert len(line) <= 72


def test_excerpt_of_a_short_text_is_the_whole_text_and_of_no_match_is_empty():
    assert excerpt("short text", "short") == "short text"
    assert excerpt("short text", "absent") == ""
