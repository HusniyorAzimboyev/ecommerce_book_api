"""Step 2 of 2: fill the new search fields for the books and authors that already exist.

0018 added Book.search_text and Author.search_name (empty). From now on `save()` keeps them
up to date; this migration fills them once for the existing rows. Uses api.textnorm, the same
function as the live search, so stored text and query always meet in the same form.

Re-running is harmless: the values are recomputed from title/description/name each time.
Reversing does nothing (0018 drops the columns).
"""
from django.db import migrations

from api.textnorm import normalize


def fill(apps, schema_editor):
    Author = apps.get_model("api", "Author")
    Book = apps.get_model("api", "Book")
    # .update() per row: skips save() and signals, touches only the search column.
    for pk, name in Author.objects.values_list("pk", "name"):
        Author.objects.filter(pk=pk).update(search_name=normalize(name))
    for pk, title, description in Book.objects.values_list("pk", "title", "description"):
        Book.objects.filter(pk=pk).update(search_text=normalize(f"{title}\n{description}"))


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0018_search_fields"),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
