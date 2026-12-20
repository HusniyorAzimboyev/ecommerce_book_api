"""Fill the search fields again, now that `normalize` also treats "tk" and "tg" alike.

0019 already ran on databases that existed before the tk/tg rule, and a migration that has
run is never repeated, so its values there are stale (title "Oʻtkan kunlar" was stored as
"o'tkan kunlar", the search form is now "o'tgan kunlar"). This recomputes every row with the
same function `save()` uses, so a database that migrates 0019 and 0020 in one go and one that
ran 0019 earlier end up identical. Safe to re-run. Reversing does nothing.
"""
from django.db import migrations

from api.textnorm import normalize


def refill(apps, schema_editor):
    Author = apps.get_model("api", "Author")
    Book = apps.get_model("api", "Book")
    for pk, name in Author.objects.values_list("pk", "name"):
        Author.objects.filter(pk=pk).update(search_name=normalize(name))
    for pk, title, description in Book.objects.values_list("pk", "title", "description"):
        Book.objects.filter(pk=pk).update(search_text=normalize(f"{title}\n{description}"))


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0019_fill_search_fields"),
    ]

    operations = [
        migrations.RunPython(refill, migrations.RunPython.noop),
    ]
