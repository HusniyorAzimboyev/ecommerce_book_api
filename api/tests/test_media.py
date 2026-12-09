import shutil
import tempfile

from django.test import TestCase, override_settings

MEDIA = tempfile.mkdtemp()


@override_settings(DEBUG=False, MEDIA_ROOT=MEDIA)
class MediaServingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import os
        os.makedirs(f"{MEDIA}/books/covers", exist_ok=True)
        os.makedirs(f"{MEDIA}/books/pdfs", exist_ok=True)
        with open(f"{MEDIA}/books/covers/c.jpg", "wb") as f:
            f.write(b"img")
        with open(f"{MEDIA}/books/pdfs/p.pdf", "wb") as f:
            f.write(b"pdf")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def test_covers_served_without_debug(self):
        resp = self.client.get("/media/books/covers/c.jpg")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(b"".join(resp.streaming_content), b"img")

    def test_pdfs_not_public(self):
        self.assertEqual(self.client.get("/media/books/pdfs/p.pdf").status_code, 404)

    def test_no_directory_traversal(self):
        self.assertIn(self.client.get("/media/../manage.py").status_code, (400, 404))
