"""Read-only report: which books have proof of their rights.

    python manage.py rights_report

"would pass" means: public_domain with a reason, or permission / licensed with a proof file.
It changes nothing, and nothing is blocked by it yet.
"""
from django.core.management.base import BaseCommand

from api.models import Book

HEADER = ("id", "title", "author", "rights", "proof", "reason", "published", "would pass")


def yes(value):
    return "yes" if value else "no"


class Command(BaseCommand):
    help = "List every book's rights, proof and whether it would pass the proof rule (read-only)."

    def handle(self, *args, **options):
        books = Book.objects.order_by("id").prefetch_related("book_authors__author")
        rows = [(str(b.id), b.title, b.author_names or "-", b.rights, yes(b.has_rights_proof),
                 yes(b.public_domain_reason.strip()), yes(b.is_published), yes(b.has_proven_rights))
                for b in books]
        widths = [max(len(row[i]) for row in [HEADER, *rows]) for i in range(len(HEADER))]
        for row in [HEADER, *rows]:
            self.stdout.write(" | ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())

        published = [r for r in rows if r[6] == "yes"]
        failing = [r[0] for r in published if r[7] == "no"]
        self.stdout.write("")
        self.stdout.write(f"{len(rows)} books, {len(published)} published, "
                          f"{len(published) - len(failing)} of those would pass.")
        self.stdout.write(f"Published but would not pass: {', '.join(failing) or 'none'}")
