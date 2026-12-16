"""Read-only report: where the book's text columns and relations disagree.

Run it BEFORE migrating (it works on the old schema too) and read the output.
It changes nothing.

    python manage.py check_catalog
"""
from django.core.management.base import BaseCommand

from api.models import Author, Book


def norm(text):
    return " ".join((text or "").split()).casefold()


class Command(BaseCommand):
    help = "List mismatches between Book.author_name/genre_name and the author/genre relations (read-only)."

    def handle(self, *args, **options):
        # values() reads only the old columns, so this also runs before migration 0013.
        books = list(Book.objects.order_by("id").values(
            "id", "title", "author_id", "author__name", "author_name",
            "genre_id", "genre__name", "genre_name",
        ))
        authors = list(Author.objects.order_by("id").values("id", "name"))
        problems = 0

        def line(msg):
            self.stdout.write(msg)

        def title(b):
            return f"book {b['id']} {b['title']!r}"

        line("== Genre: text differs from the genre link ==")
        for b in books:
            if b["genre_id"] and norm(b["genre_name"]) and norm(b["genre_name"]) != norm(b["genre__name"]):
                problems += 1
                line(f"  {title(b)}: link says {b['genre__name']!r}, text says {b['genre_name']!r}"
                     "  (the migration trusts the link)")

        line("== Genre: no link, text only (the migration finds or creates it) ==")
        for b in books:
            if not b["genre_id"] and norm(b["genre_name"]):
                problems += 1
                line(f"  {title(b)}: text {b['genre_name']!r}")

        line("== Author: text differs from the author link ==")
        for b in books:
            if b["author_id"] and norm(b["author_name"]) and norm(b["author_name"]) != norm(b["author__name"]):
                problems += 1
                line(f"  {title(b)}: link says {b['author__name']!r}, text says {b['author_name']!r}"
                     "  (the migration trusts the link)")

        line("== Author: no link, text only (the migration finds or creates it) ==")
        for b in books:
            if not b["author_id"] and norm(b["author_name"]):
                problems += 1
                line(f"  {title(b)}: text {b['author_name']!r}")

        line("== Books with no author at all ==")
        for b in books:
            if not b["author_id"] and not norm(b["author_name"]):
                problems += 1
                line(f"  {title(b)}")

        line("== Books with no genre at all ==")
        for b in books:
            if not b["genre_id"] and not norm(b["genre_name"]):
                problems += 1
                line(f"  {title(b)}")

        line("== Authors that differ only by case or spacing (the migration merges them) ==")
        groups = {}
        for a in authors:
            groups.setdefault(norm(a["name"]), []).append(a)
        for rows in groups.values():
            if len(rows) > 1:
                problems += 1
                line("  " + ", ".join(f"id {a['id']} {a['name']!r}" for a in rows))

        line("== Author rows that look like several people (comma or ' and ') ==")
        for a in authors:
            if "," in a["name"] or " and " in a["name"].lower():
                problems += 1
                line(f"  id {a['id']} {a['name']!r}  (only names listed in SPLIT_AUTHORS in 0016 are split)")

        line("== Authors with no books (left alone) ==")
        used = {b["author_id"] for b in books if b["author_id"]}
        for a in authors:
            if a["id"] not in used:
                line(f"  id {a['id']} {a['name']!r}")

        line(f"\n{problems} thing(s) to review.")
