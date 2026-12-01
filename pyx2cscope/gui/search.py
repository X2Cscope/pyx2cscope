"""Variable name search shared by the Qt and web GUIs.

The ELF parser lists every array element and struct/union member, so an ELF can hold tens of
thousands of names (see issue #149). The search dialogs only show the first matches, which keeps
them responsive; the user narrows the list by typing more of the name.
"""

from typing import Iterable, List, Tuple

MAX_SEARCH_RESULTS = 1000


def search_names(names: Iterable[str], text: str, limit: int = MAX_SEARCH_RESULTS) -> Tuple[List[str], int]:
    """Return the names that contain text (case-insensitive), at most limit of them.

    Args:
        names: The names to search, in display order.
        text: The text to look for. An empty text matches every name.
        limit: The maximum number of names to return.

    Returns:
        Tuple[List[str], int]: The first matching names and the total number of matches.
    """
    text = text.lower()
    matches = []
    total = 0
    for name in names:
        if text in name.lower():
            total += 1
            if total <= limit:
                matches.append(name)
    return matches, total


def more_matches_text(total: int, shown: int) -> str:
    """Return the hint shown below a truncated result list.

    Args:
        total: The total number of matches.
        shown: The number of matches shown.

    Returns:
        str: A hint telling the user how many matches are hidden.
    """
    return f"... {total - shown} more matches, type more of the name to narrow the list"
