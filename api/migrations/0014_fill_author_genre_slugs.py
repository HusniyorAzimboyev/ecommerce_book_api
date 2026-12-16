"""Step 2 of 4: data migration. Give every existing Author and Genre a unique slug.

Rules
- Rows are handled in id order, so the result is the same on every run.
- Cyrillic is transliterated first, so an Uzbek or Russian name does not end up with
  an empty slug. If a name gives nothing usable (for example "???"), the slug is
  "author-<id>" / "genre-<id>".
- Two rows with the same slug get -2, -3, ... in id order. Authors that differ only
  by case or spacing collide here on purpose; 0016 merges them. Nothing is deleted here.
- Genre.name_en is copied from name. name_ru and name_uz stay empty, so the API falls
  back to English instead of showing English text as if it were translated.
"""
from django.db import migrations

from api.slugs import make_slug


def fill(model, prefix):
    used = set()
    for row in model.objects.order_by("id"):
        base = make_slug(row.name, f"{prefix}-{row.id}")
        slug, n = base, 2
        while slug in used:
            slug = f"{base}-{n}"
            n += 1
        used.add(slug)
        row.slug = slug
        yield row


def forwards(apps, schema_editor):
    Author = apps.get_model("api", "Author")
    Genre = apps.get_model("api", "Genre")

    for author in fill(Author, "author"):
        author.save(update_fields=["slug"])

    for genre in fill(Genre, "genre"):
        genre.name_en = genre.name
        genre.save(update_fields=["slug", "name_en"])


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0013_catalog_schema"),
    ]

    operations = [
        # Nothing to undo: reversing 0013 drops the columns.
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
