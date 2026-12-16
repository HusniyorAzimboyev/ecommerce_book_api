"""Step 4 of 4: copy each book's author and genre into the new relations.

Run `python manage.py check_catalog` first (it works before any migration) and read its report. This migration then:

1. Merges authors that differ only by case or spacing ("Jane Smith" / "jane  smith").
   The oldest row is kept and its books are repointed. Authors without books (ids 2 and
   12 on the live site) are not duplicates, so they stay untouched.
2. Splits the one combined row "David Thomas, Andrew Hunt" into two authors, by hand
   (see SPLIT_AUTHORS). There is deliberately no generic comma splitting.
3. Creates one BookAuthor per book: the author FK wins; with no FK, the author_name text
   is used (found or created by name).
4. Genre: the FK wins. Only when the FK is empty and genre_name is set, the genre is found
   or created by name and linked. A text that disagrees with an existing FK is ignored.
5. Existing books get language "en" and script "latin", except the titles in
   UZBEK_TITLES. Edit those in the admin afterwards if a book is wrong.

The old columns (author, author_name, genre_name) are left alone. A later migration drops them.
"""
from django.db import migrations

from api.slugs import unique_slug

# Combined author rows that hold several people. Key: normalised name.
SPLIT_AUTHORS = {
    "david thomas, andrew hunt": ["David Thomas", "Andrew Hunt"],
}

# Existing books written in Uzbek (everything else already on the site is English).
UZBEK_TITLES = ("bas qil ey nafs",)


def norm(text):
    return " ".join((text or "").split()).casefold()


def forwards(apps, schema_editor):
    Author = apps.get_model("api", "Author")
    Genre = apps.get_model("api", "Genre")
    Book = apps.get_model("api", "Book")
    BookAuthor = apps.get_model("api", "BookAuthor")

    def author_named(name):
        """Existing author with this name (case/spacing-insensitive) or a new one."""
        wanted = norm(name)
        for author in Author.objects.order_by("id"):
            if norm(author.name) == wanted:
                return author
        clean = " ".join(name.split())
        return Author.objects.create(name=clean, slug=unique_slug(Author, clean, "author"))

    # 1. merge duplicates that differ only by case or spacing
    groups = {}
    for author in Author.objects.order_by("id"):
        groups.setdefault(norm(author.name), []).append(author)
    for rows in groups.values():
        keep, extras = rows[0], rows[1:]
        for dup in extras:
            Book.objects.filter(author=dup).update(author=keep)
            dup.delete()

    # 2. split the combined rows
    done = set()  # book ids whose links are already complete
    for combined in list(Author.objects.order_by("id")):
        names = SPLIT_AUTHORS.get(norm(combined.name))
        if not names:
            continue
        people = [author_named(n) for n in names]
        for book in Book.objects.filter(author=combined):
            for position, person in enumerate(people):
                BookAuthor.objects.get_or_create(
                    book=book, author=person, role="author", defaults={"position": position},
                )
            book.author = people[0]
            book.save(update_fields=["author"])
            done.add(book.id)
        combined.delete()

    # 3 + 4 + 5. one pass over the books
    for book in Book.objects.order_by("id"):
        if book.id not in done:
            if book.author_id:
                people = [book.author]
            elif norm(book.author_name):
                names = SPLIT_AUTHORS.get(norm(book.author_name), [book.author_name])
                people = [author_named(n) for n in names]
            else:
                people = []
            for position, person in enumerate(people):
                BookAuthor.objects.get_or_create(
                    book=book, author=person, role="author", defaults={"position": position},
                )

        if book.genre_id is None and norm(book.genre_name):
            wanted = norm(book.genre_name)
            genre = next((g for g in Genre.objects.order_by("id") if norm(g.name) == wanted), None)
            if genre is None:
                clean = " ".join(book.genre_name.split())
                genre = Genre.objects.create(
                    name=clean, name_en=clean, slug=unique_slug(Genre, clean, "genre"),
                )
            book.genre = genre

        is_uzbek = any(t in norm(book.title) for t in UZBEK_TITLES)
        book.language = "uz" if is_uzbek else "en"
        book.script = "latin"
        book.save(update_fields=["genre", "language", "script"])


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0015_author_genre_slug_required"),
    ]

    operations = [
        # Not reversible in content (merged rows stay merged). Reversing 0013 drops the new tables.
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
