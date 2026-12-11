"""Small helpers for progressive-enhancement htmx responses.

Every view keeps working as a normal full-page request. htmx only improves
latency on top of the same server-side authorization, validation and audit
rules; it never replaces them (BR-704).
"""

from __future__ import annotations


def is_htmx(request) -> bool:
    """Return True when the request came from htmx."""
    return request.headers.get("HX-Request") == "true"
