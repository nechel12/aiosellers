"""Shared cursor progress checks for PlayerOK list and iterator APIs."""

from ..schemas import PageInfo
from .exceptions import PaginationError


def next_cursor(page: PageInfo, seen: set[str]) -> str | None:
    if not page.has_next_page:
        return None
    cursor = page.end_cursor
    if not cursor or cursor in seen:
        raise PaginationError("PlayerOK pagination did not advance to a new cursor")
    seen.add(cursor)
    return cursor
