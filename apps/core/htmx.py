"""Small helpers for progressive-enhancement htmx responses.

Every view keeps working as a normal full-page request. htmx only improves
latency on top of the same server-side authorization, validation and audit
rules; it never replaces them (BR-704).
"""

from __future__ import annotations


def is_htmx(request) -> bool:
    """Return True for a targeted htmx request that expects a fragment.

    Not every ``HX-Request`` wants a fragment:

    - ``hx-boost`` sends ``HX-Boosted: true`` because a boosted click is still
      a full-page navigation.
    - Back/forward cache misses send ``HX-History-Restore-Request: true`` and
      restore the response into ``<body>``.

    Treating either as a fragment request would replace the whole shell with a
    single results table, so only return True for targeted requests.
    """
    if request.headers.get("HX-Request") != "true":
        return False
    return (
        request.headers.get("HX-Boosted") != "true"
        and request.headers.get("HX-History-Restore-Request") != "true"
    )
