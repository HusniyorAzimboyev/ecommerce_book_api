from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models

from api.book_text import validate_book_text
from api.private_storage import RIGHTS_PROOF_TYPES, private_storage, rights_proof_path
from api.slugs import unique_slug
from api.textnorm import normalize


def _include_in_update_fields(kwargs, trigger, derived):
    """save(update_fields=[...]) naming `trigger` must also write the field derived from it."""
    fields = kwargs.get("update_fields")
    if fields is not None and trigger in fields and derived not in fields:
        kwargs["update_fields"] = [*fields, derived]


class Author(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True, blank=True)  # filled from the name when left empty
    birth_year = models.SmallIntegerField(null=True, blank=True)
    death_year = models.SmallIntegerField(null=True, blank=True)
    bio = models.TextField(blank=True)
    photo = models.ImageField(upload_to='authors/photos/', null=True, blank=True)
    # The name in search form (see api.textnorm). Filled on save, never edited by hand.
    search_name = models.CharField(max_length=400, blank=True, default="", editable=False)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Author, self.name, "author", exclude_pk=self.pk)
        self.search_name = normalize(self.name)
        _include_in_update_fields(kwargs, "name", "search_name")
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Genre(models.Model):
    # `name` is the base (English) label. name_uz / name_ru are optional translations.
    name = models.CharField(max_length=100)
    name_en = models.CharField(max_length=100, blank=True)
    name_ru = models.CharField(max_length=100, blank=True)
    name_uz = models.CharField(max_length=100, blank=True)
    slug = models.SlugField(unique=True, blank=True)  # filled from the name when left empty

    def save(self, *args, **kwargs):
        if not self.name_en:
            self.name_en = self.name
        if not self.slug:
            self.slug = unique_slug(Genre, self.name, "genre", exclude_pk=self.pk)
        return super().save(*args, **kwargs)

    def localized_name(self, lang="en"):
        """Name in `lang` (uz / ru / en). Falls back to English, then to `name`."""
        translated = getattr(self, f"name_{lang}", "") if lang in ("uz", "ru", "en") else ""
        return translated or self.name_en or self.name

    def __str__(self):
        return self.name


class Book(models.Model):
    class Language(models.TextChoices):
        UZBEK = "uz", "Uzbek"
        RUSSIAN = "ru", "Russian"
        ENGLISH = "en", "English"
        OTHER = "other", "Other"

    class Script(models.TextChoices):
        LATIN = "latin", "Latin"
        CYRILLIC = "cyrillic", "Cyrillic"

    class Rights(models.TextChoices):
        PUBLIC_DOMAIN = "public_domain", "Public domain"
        LICENSED = "licensed", "Licensed"
        PERMISSION = "permission", "Permission from the rights holder"
        UNKNOWN = "unknown", "Unknown"

    # DEPRECATED: author, author_name and genre_name only stay so the first deploy can be
    # rolled back. The API no longer reads them (see BookSer). A later migration drops them.
    author = models.ForeignKey(Author, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="legacy_books")
    author_name = models.CharField(max_length=120, null=True, blank=True)
    genre_name = models.CharField(max_length=120, null=True, blank=True)

    authors = models.ManyToManyField(Author, through="BookAuthor", related_name="books", blank=True)
    genre = models.ForeignKey(Genre, on_delete=models.SET_NULL, null=True, blank=True)

    title = models.CharField(max_length=200)
    cover = models.ImageField(upload_to='books/covers/', null=True, blank=True)
    pdf = models.FileField(upload_to='books/pdfs/', null=True, blank=True)
    # The same book as flowing text (made by tools/bookmaker). Lets the online reader change
    # font size and turn pages like an e-book. Login-protected like the PDF.
    text = models.FileField(upload_to='books/texts/', null=True, blank=True, validators=[validate_book_text])
    pages =models.SmallIntegerField()
    description = models.TextField()
    # Title and description in search form (see api.textnorm). Filled on save, never edited by hand.
    search_text = models.TextField(blank=True, default="", editable=False)

    language = models.CharField(max_length=10, choices=Language.choices, default=Language.UZBEK)
    script = models.CharField(max_length=10, choices=Script.choices, blank=True)
    publisher = models.CharField(max_length=150, blank=True)
    published_year = models.PositiveSmallIntegerField(null=True, blank=True)

    rights = models.CharField(max_length=20, choices=Rights.choices, default=Rights.UNKNOWN)
    rights_note = models.TextField(blank=True)  # staff only, never in the API
    source_url = models.URLField(blank=True)    # staff only, never in the API
    # Proof of the rights, all staff only and never in the API.
    rights_proof = models.FileField(
        upload_to=rights_proof_path, storage=private_storage, blank=True,
        validators=[FileExtensionValidator(RIGHTS_PROOF_TYPES)],
        help_text="Permission letter or licence. Stored privately; only admins can open it.")
    rights_granted_by = models.CharField(max_length=200, blank=True, help_text="Who gave the permission or licence.")
    rights_granted_on = models.DateField(null=True, blank=True)
    public_domain_reason = models.TextField(
        blank=True, help_text="Why the book is free: the author's death year and the source of the text.")
    is_published = models.BooleanField(default=False)  # drafts are hidden from the public list

    price = models.SmallIntegerField(default=0, blank=True)
    stock = models.SmallIntegerField(default=0, blank=True)

    # Saving any of these is checked against the publishing rule (see publishing_problem).
    PUBLISHING_FIELDS = frozenset({"is_published", "rights", "public_domain_reason", "rights_proof"})

    @property
    def can_be_read(self):
        """The reading gate: published, and we can show why we may show it (see has_proven_rights).

        Every way of reading a book (PDF stream, PDF download, flowing text, reading pings) goes
        through this one rule. It says nothing about whether a file exists; see `can_read` for that.
        """
        return self.is_published and self.has_proven_rights

    @property
    def has_rights_proof(self):
        """True when a proof file is attached and is really there (or is being uploaded right now)."""
        if not self.rights_proof:
            return False
        if not self.rights_proof._committed:  # chosen in the admin form, not written to disk yet
            return True
        return self.rights_proof.storage.exists(self.rights_proof.name)

    @property
    def has_proven_rights(self):
        """Public domain with a written reason, or permission / licence with a proof file."""
        if self.rights == self.Rights.PUBLIC_DOMAIN:
            return bool(self.public_domain_reason.strip())
        if self.rights in (self.Rights.PERMISSION, self.Rights.LICENSED):
            return self.has_rights_proof
        return False

    def publishing_problem(self):
        """Why this book may not be published, in Uzbek for the admin. None when it may."""
        if self.has_proven_rights:
            return None
        if self.rights == self.Rights.PUBLIC_DOMAIN:
            return ("Kitobni saytga chiqarib boʻlmaydi: «Public domain reason» maydoni boʻsh. Unga muallifning "
                    "vafot yili va matn manbasini yozing yoki «Is published» belgisini olib tashlang.")
        if self.rights in (self.Rights.PERMISSION, self.Rights.LICENSED):
            return ("Kitobni saytga chiqarib boʻlmaydi: isbot fayli yoʻq. «Rights proof» maydoniga ruxsatnoma yoki "
                    "litsenziya faylini yuklang yoki «Is published» belgisini olib tashlang.")
        return ("Kitobni saytga chiqarib boʻlmaydi: huquqi nomaʼlum. «Rights» maydonida huquq turini tanlab, "
                "isbotini kiriting yoki «Is published» belgisini olib tashlang.")

    def clean(self):
        super().clean()
        if self.is_published and (problem := self.publishing_problem()):
            raise ValidationError({"is_published": problem})

    @property
    def can_read(self):
        """True when the gate is open and there is a file the reader can open."""
        return self.can_be_read and (self.has_readable_pdf or self.has_reader_text)

    @property
    def has_readable_pdf(self):
        """True when the uploaded file is a PDF the online reader can open."""
        return bool(self.pdf) and self.pdf.name.lower().endswith(".pdf")

    @property
    def has_reader_text(self):
        """True when flowing text was uploaded for the reader."""
        return bool(self.text) and self.text.name.lower().endswith(".json")

    def people(self, role):
        """Authors (or translators) in display order. Uses prefetched links when available."""
        return [link.author for link in self.book_authors.all() if link.role == role]

    @property
    def author_names(self):
        """'First, Second' - what the old author_name column used to hold."""
        return ", ".join(a.name for a in self.people(BookAuthor.Role.AUTHOR))

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        # The same rule as clean(), for code that saves without going through a form.
        if self.is_published and (fields is None or self.PUBLISHING_FIELDS & set(fields)):
            if problem := self.publishing_problem():
                raise ValidationError({"is_published": problem})
        self.search_text = normalize(f"{self.title}\n{self.description}")
        if fields is not None and ({"title", "description"} & set(fields)) and "search_text" not in fields:
            kwargs["update_fields"] = [*fields, "search_text"]
        return super().save(*args, **kwargs)

    def increase_stock(self,quantity):
        self.stock+=quantity
        self.save(update_fields=["stock"])
        return f"Increased to {self.stock}"
    def reduce_stock(self,quantity):
        self.stock-=quantity
        self.save(update_fields=["stock"])
        return f'Reduced to {self.stock}'
    def __str__(self):
        return f'{self.title}({self.stock})'


class BookAuthor(models.Model):
    """Links a book to an author (or translator). Deleting an author removes only the link."""

    class Role(models.TextChoices):
        AUTHOR = "author", "Author"
        TRANSLATOR = "translator", "Translator"

    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="book_authors")
    author = models.ForeignKey(Author, on_delete=models.CASCADE, related_name="book_links")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.AUTHOR)
    position = models.PositiveSmallIntegerField(default=0)  # 0 is shown first

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["book", "author", "role"], name="unique_book_author_role"),
        ]

    def __str__(self):
        return f"{self.book_id}: {self.author} ({self.role})"
