"""Private storage for job attachments (SECURITY.md §6).

Files are never exposed through a public URL. They live under
``PRIVATE_MEDIA_ROOT`` (outside the web root) and are streamed only through an
authenticated job-scoped view.
"""

from __future__ import annotations

import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivateMediaStorage(FileSystemStorage):
    """Filesystem storage whose location follows Django settings."""

    def __init__(self):
        super().__init__(location=None, base_url=None)

    @property
    def location(self):
        return os.path.abspath(str(settings.PRIVATE_MEDIA_ROOT))

    @property
    def base_url(self):
        return None


def private_storage() -> PrivateMediaStorage:
    return PrivateMediaStorage()
