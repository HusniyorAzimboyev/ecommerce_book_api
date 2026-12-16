"""Step 1 of 4: additive schema changes for authors, genres and the new book fields.

Nothing is removed from Book here (author, author_name and genre_name stay), so this
deploy can be rolled back. slug is nullable on purpose: existing rows have no value
yet, and a unique column can't take one shared default. 0014 fills it, 0015 makes it
required and unique.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0012_reading_library"),
    ]

    operations = [
        # --- Author -------------------------------------------------------------
        # Give age a default first. Without it, migrating backwards would try to
        # re-add a NOT NULL column with no default and fail once rows exist.
        # (The real ages are not restored; they are lost when the column is dropped.)
        migrations.AlterField(
            model_name="author",
            name="age",
            field=models.SmallIntegerField(default=0),
        ),
        migrations.RemoveField(model_name="author", name="age"),
        migrations.AddField(
            model_name="author",
            name="slug",
            field=models.SlugField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="author",
            name="birth_year",
            field=models.SmallIntegerField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="author",
            name="death_year",
            field=models.SmallIntegerField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="author",
            name="bio",
            field=models.TextField(blank=True, default=""),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="author",
            name="photo",
            field=models.ImageField(null=True, blank=True, upload_to="authors/photos/"),
        ),
        # --- Genre --------------------------------------------------------------
        migrations.AddField(
            model_name="genre",
            name="slug",
            field=models.SlugField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="genre",
            name="name_en",
            field=models.CharField(max_length=100, blank=True, default=""),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="genre",
            name="name_ru",
            field=models.CharField(max_length=100, blank=True, default=""),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="genre",
            name="name_uz",
            field=models.CharField(max_length=100, blank=True, default=""),
            preserve_default=False,
        ),
        # --- Book: old columns become optional (they are dropped in a later migration)
        migrations.AlterField(
            model_name="book",
            name="author",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="legacy_books", to="api.author",
            ),
        ),
        migrations.AlterField(
            model_name="book",
            name="author_name",
            field=models.CharField(blank=True, max_length=120, null=True),
        ),
        migrations.AlterField(
            model_name="book",
            name="genre_name",
            field=models.CharField(blank=True, max_length=120, null=True),
        ),
        migrations.AlterField(
            model_name="book",
            name="genre",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to="api.genre",
            ),
        ),
        # --- Book: new fields ---------------------------------------------------
        migrations.AlterField(
            model_name="book",
            name="title",
            field=models.CharField(max_length=200),
        ),
        migrations.AddField(
            model_name="book",
            name="language",
            field=models.CharField(
                choices=[("uz", "Uzbek"), ("ru", "Russian"), ("en", "English"), ("other", "Other")],
                default="uz", max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="book",
            name="script",
            field=models.CharField(
                blank=True, choices=[("latin", "Latin"), ("cyrillic", "Cyrillic")],
                max_length=10, default="",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="book",
            name="publisher",
            field=models.CharField(blank=True, max_length=150, default=""),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="book",
            name="published_year",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="book",
            name="rights",
            field=models.CharField(
                choices=[("public_domain", "Public domain"), ("licensed", "Licensed"),
                         ("permission", "Permission from the rights holder"), ("unknown", "Unknown")],
                default="unknown", max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="book",
            name="rights_note",
            field=models.TextField(blank=True, default=""),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="book",
            name="source_url",
            field=models.URLField(blank=True, default=""),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="book",
            name="is_published",
            field=models.BooleanField(default=True),
        ),
        migrations.AlterField(
            model_name="book",
            name="price",
            field=models.SmallIntegerField(blank=True, default=0),
        ),
        migrations.AlterField(
            model_name="book",
            name="stock",
            field=models.SmallIntegerField(blank=True, default=0),
        ),
        # --- Several authors per book --------------------------------------------
        migrations.CreateModel(
            name="BookAuthor",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(
                    choices=[("author", "Author"), ("translator", "Translator")],
                    default="author", max_length=12,
                )),
                ("position", models.PositiveSmallIntegerField(default=0)),
                ("author", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="book_links", to="api.author",
                )),
                ("book", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="book_authors", to="api.book",
                )),
            ],
            options={"ordering": ["position", "id"]},
        ),
        migrations.AddConstraint(
            model_name="bookauthor",
            constraint=models.UniqueConstraint(fields=("book", "author", "role"), name="unique_book_author_role"),
        ),
        migrations.AddField(
            model_name="book",
            name="authors",
            field=models.ManyToManyField(blank=True, related_name="books", through="api.BookAuthor", to="api.author"),
        ),
    ]
