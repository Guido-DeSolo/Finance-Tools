"""Bound a single Alpaca fetch without counting rate-limit retries."""

MAX_PAGES = 100_000


class PaginationError(RuntimeError):
    pass


def record_cursor(seen: set[str], token: str) -> None:
    """Check a continuation token before requesting the next page."""
    if token in seen:
        raise PaginationError("Alpaca repeated a pagination token")
    if len(seen) + 1 >= MAX_PAGES:
        raise PaginationError(f"Alpaca pagination exceeded {MAX_PAGES} pages")
    seen.add(token)
