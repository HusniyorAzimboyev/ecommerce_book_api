"""Step 3 of 4: every row has a slug now, so make it required and unique."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0014_fill_author_genre_slugs"),
    ]

    operations = [
        migrations.AlterField(
            model_name="author",
            name="slug",
            field=models.SlugField(blank=True, unique=True),
        ),
        migrations.AlterField(
            model_name="genre",
            name="slug",
            field=models.SlugField(blank=True, unique=True),
        ),
    ]
