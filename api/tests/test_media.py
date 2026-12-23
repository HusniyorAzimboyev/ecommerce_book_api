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
        os.makedirs(f"{MEDIA}/books/texts", exist_ok=True)
        with open(f"{MEDIA}/books/texts/t.json", "wb") as f:
            f.write(b"text")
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

    def test_disguised_paths_do_not_reach_protected_files(self):
        for folder, name in (("pdfs", "p.pdf"), ("texts", "t.json")):
            for url in [
                f"/media/books/{folder}/{name}",
                f"/media/books//{folder}/{name}",
                f"/media//books/{folder}/{name}",
                f"/media/./books/{folder}/{name}",
                f"/media/books/./{folder}/{name}",
                f"/media/books/%2e/{folder}/{name}",
                f"/media/books/%2F{folder}/{name}",
                f"/media/books/covers/../{folder}/{name}",
                f"/media/books/covers/%2e%2e/{folder}/{name}",
                f"/media/books/covers/..%5C{folder}%5C{name}",
                f"/media/authors/photos/../../books/{folder}/{name}",
            ]:
                self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_only_listed_folders_are_public(self):
        with open(f"{MEDIA}/loose.txt", "wb") as f:
            f.write(b"x")
        self.assertEqual(self.client.get("/media/loose.txt").status_code, 404)

    def test_no_directory_traversal(self):
        self.assertIn(self.client.get("/media/../manage.py").status_code, (400, 404))
