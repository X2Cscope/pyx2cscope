"""Tests for the variable search result limit in the Qt and web GUIs (issue #149)."""

import json

from pyx2cscope.gui.search import MAX_SEARCH_RESULTS, search_names

HTTP_OK = 200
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


def test_qt_dialog_shows_limited_list_and_hint(qt_app):
    """The Qt dialog lists at most MAX_SEARCH_RESULTS names plus a disabled hint."""
    from PyQt5.QtCore import Qt

    from pyx2cscope.gui.qt.dialogs.variable_selection import VariableSelectionDialog

    dialog = VariableSelectionDialog(NAMES, show_clear=True)
    items = dialog.variable_list
    assert items.count() == 1 + MAX_SEARCH_RESULTS + 1  # [ Clear ], matches, hint
    assert items.item(0).text() == "[ Clear ]"
    hint = items.item(items.count() - 1)
    assert f"{TOTAL_NAMES + 1 - MAX_SEARCH_RESULTS} more matches" in hint.text()
    assert hint.flags() == Qt.NoItemFlags

    dialog.search_bar.setText("motor")  # narrowing the search removes the hint
    assert [items.item(i).text() for i in range(items.count())] == ["[ Clear ]", "motorSpeed"]


def test_web_search_limits_results(flask_client, mocker):
    """The web search returns at most MAX_SEARCH_RESULTS names plus a disabled hint."""
    from pyx2cscope.gui.web.scope import web_scope

    mocker.patch.object(web_scope, "is_connected", return_value=True)
    mocker.patch.object(web_scope, "list_variables", return_value=NAMES)

    items = json.loads(flask_client.get("/variables?q=current").data)["items"]
    assert len(items) == MAX_SEARCH_RESULTS + 1
    assert items[0] == {"id": NAMES[0], "text": NAMES[0]}
    assert items[-1]["disabled"] is True
    assert f"{EXTRA_NAMES} more matches" in items[-1]["text"]

    items = json.loads(flask_client.get("/variables?q=motor").data)["items"]
    assert items == [{"id": "motorSpeed", "text": "motorSpeed"}]
