"""Small helpers for progressive-enhancement htmx responses.

Every view keeps working as a normal full-page request. htmx only improves
latency on top of the same server-side authorization, validation and audit
rules; it never replaces them (BR-704).
"""

from __future__ import annotations


def is_htmx(request) -> bool:
    """Return True for a targeted htmx request that expects a fragment.

    ``hx-boost`` also sends ``HX-Request: true`` (plus ``HX-Boosted: true``)
    because a boosted click is still a full-page navigation. Treating those as
    fragment requests would swap the whole ``<body>`` for a single results
    table, so boosted requests must keep receiving the full page.
    """
    return (
        request.headers.get("HX-Request") == "true"
        and request.headers.get("HX-Boosted") != "true"
    )
