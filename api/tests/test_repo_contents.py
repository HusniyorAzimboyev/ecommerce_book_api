"""Database exports don't belong in the repository."""
import re
import subprocess
from unittest import SkipTest

from django.conf import settings
from django.test import SimpleTestCase

# Serialized rows (`dumpdata` output, JSON or YAML) that are live data rather than catalog fixtures.
LIVE_ROWS = re.compile(
    r"""["']?model["']?\s*:\s*["']?(admin\.|auth\.|billing\.|sessions\.|sms_auth\.|team\.|api\.order|api\.review)""",
    re.IGNORECASE,
)


def git(*args):
    try:
        return subprocess.run(["git", *args], cwd=settings.BASE_DIR, capture_output=True, timeout=30)
    except OSError as exc:
        raise SkipTest("git is not available") from exc


class RepositoryContentsTests(SimpleTestCase):
    def setUp(self):
        if not (settings.BASE_DIR / ".git").exists():
            raise SkipTest("not a git checkout")

    def test_no_tracked_file_is_an_export_of_live_data(self):
        found = []
        for name in git("ls-files", "-z").stdout.decode().split("\0"):
            path = settings.BASE_DIR / name
            if not name or name.startswith("staticfiles/") or not path.is_file():
                continue
            raw = path.read_bytes()
            encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
            if LIVE_ROWS.search(raw.decode(encoding, errors="ignore")):
                found.append(name)
        self.assertEqual(found, [])

    def test_exports_are_ignored(self):
        for name in ("data", "backup.dump", "backup.sql.gz", "dump.json", "dump.yaml"):
            self.assertEqual(git("check-ignore", "-q", "--no-index", name).returncode, 0, name)
