from django.contrib import admin

from .models import Author, Book, BookAuthor, Genre, LibraryEntry, Order, OrderItem, ReadingDay

admin.site.site_title = "BookJourney Admin"
admin.site.site_header = "BookJourney Admin"
admin.site.index_title = "Manage the shop"


@admin.register(Author)
class AuthorAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "birth_year", "death_year")
    search_fields = ("name", "slug")  # needed for the author autocomplete on the book form
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ("name", "name_uz", "name_ru", "name_en", "slug")
    search_fields = ("name", "name_uz", "name_ru", "name_en", "slug")
    prepopulated_fields = {"slug": ("name",)}


class BookAuthorInline(admin.TabularInline):
    model = BookAuthor
    extra = 1
    autocomplete_fields = ("author",)
    fields = ("author", "role", "position")


@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    list_display = ("title", "author_names", "genre", "language", "rights", "is_published", "has_file", "has_text")
    list_filter = ("language", "genre", "rights", "is_published")
    search_fields = ("title", "authors__name")
    inlines = [BookAuthorInline]
    # The old free-text author/genre fields stay hidden: authors come from the inline,
    # the genre from the dropdown.
    exclude = ("author", "author_name", "genre_name")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("genre").prefetch_related("book_authors__author")

    @admin.display(description="Authors")
    def author_names(self, obj):
        return obj.author_names

    @admin.display(description="Readable PDF", boolean=True)
    def has_file(self, obj):
        return obj.has_readable_pdf

    @admin.display(description="Reader text", boolean=True)
    def has_text(self, obj):
        return obj.has_reader_text


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    fields = ("product", "title", "quantity", "unit_price")
    readonly_fields = fields
    can_delete = False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "phone_number", "status", "is_paid", "total", "created_at")
    list_filter = ("status", "is_paid")
    search_fields = ("id", "customer", "phone_number", "items__title")
    inlines = [OrderItemInline]

    @admin.display(description="Total")
    def total(self, obj):
        return f"${obj.total_price:,.2f}"


@admin.register(LibraryEntry)
class LibraryEntryAdmin(admin.ModelAdmin):
    list_display = ("user", "book", "shelf", "page", "total_pages", "last_read_at")
    list_filter = ("shelf",)
    search_fields = ("book__title", "user__email", "user__phone_number")
    raw_id_fields = ("user", "book")


@admin.register(ReadingDay)
class ReadingDayAdmin(admin.ModelAdmin):
    list_display = ("user", "date", "seconds")
    date_hierarchy = "date"
    raw_id_fields = ("user",)
