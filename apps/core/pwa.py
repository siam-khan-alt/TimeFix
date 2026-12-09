"""PWA endpoints: manifest and service worker served from the site root."""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET


@require_GET
def manifest(request):
    data = {
        "name": "TimeFix",
        "short_name": "TimeFix",
        "description": (
            "Service business management for electrical, refrigerator, AC and plumbing work."
        ),
        "id": "/",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#F8FAFC",
        "theme_color": "#0F766E",
        "lang": "bn",
        "dir": "ltr",
        "icons": [
            {
                "src": "/static/icons/icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/icons/icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/icons/icon-maskable-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
    response = HttpResponse(
        json.dumps(data, ensure_ascii=False),
        content_type="application/manifest+json",
    )
    response["Cache-Control"] = "public, max-age=3600"
    return response


@require_GET
def service_worker(request):
    path = Path(settings.BASE_DIR) / "static" / "js" / "sw.js"
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = HttpResponse(content, content_type="text/javascript")
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = "/"
    return response
