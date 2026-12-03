"""Tests for the variable search result limit of the app (issue #149)."""

from pyx2cscope.app.search import MAX_SEARCH_RESULTS, search_names

EXTRA_NAMES = 500
TOTAL_NAMES = MAX_SEARCH_RESULTS + EXTRA_NAMES
NAMES = [f"pwm.history[{i}].current" for i in range(TOTAL_NAMES)] + ["motorSpeed"]


def test_search_names_limits_and_counts():
    """Only the first matches are returned, but all matches are counted."""
    matches, total = search_names(NAMES, "CURRENT")
    assert total == TOTAL_NAMES
    assert matches == NAMES[:MAX_SEARCH_RESULTS]


def test_search_names_below_limit():
    """A search with few matches returns all of them."""
    assert search_names(NAMES, "motor") == (["motorSpeed"], 1)
    assert search_names(NAMES, "nothing") == ([], 0)
