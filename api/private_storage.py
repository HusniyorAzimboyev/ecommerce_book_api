"""Files that must never be public: proof of a book's rights (permission letters, licences).

They live in PRIVATE_ROOT, outside MEDIA_ROOT, so no /media URL can reach them. The only way out
is the admin download view (see BookAdmin.rights_proof_view).
"""
import os
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.urls import reverse

RIGHTS_PROOF_DIR = "rights-proofs"
RIGHTS_PROOF_TYPES = ["pdf", "jpg", "jpeg", "png", "webp", "eml"]


class PrivateStorage(FileSystemStorage):
    # Read the folder from settings each time (not cached), so tests can point it elsewhere.
    @property
    def base_location(self):
        return settings.PRIVATE_ROOT

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        """The admin-only download link; there is no public URL for these files."""
        return reverse("admin:api_book_rights_proof", args=[os.path.basename(name)])


private_storage = PrivateStorage()


def rights_proof_path(instance, filename):
    """A random name: the uploaded name may hold a person's name, and must not be guessable."""
    extension = os.path.splitext(filename)[1].lower()
    return f"{RIGHTS_PROOF_DIR}/{uuid.uuid4().hex}{extension}"
