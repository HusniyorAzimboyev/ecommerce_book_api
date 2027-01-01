from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import FileResponse, Http404
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.text import Truncator

from billing.models import Bill

from .admin_overview import ReadableFilter, SaleStateFilter, can_view, recent_filter
from .private_storage import RIGHTS_PROOF_DIR
from .models import (Author, Book, BookAuthor, Flashsale, Genre, LibraryEntry, Order, OrderItem, ReadingDay,
                     Review)

admin.site.site_title = "BookJourney Admin"
admin.site.site_header = "BookJourney Admin"
admin.site.index_title = "Overview"
# The stock admin home page with the owner's numbers above the lists (see api/admin_overview.py).
admin.site.index_template = "api/admin/index.html"


@admin.register(Author)
class AuthorAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "birth_year", "death_year", "book_count")
    list_filter = (("death_year", admin.EmptyFieldListFilter),)
    search_fields = ("name", "slug")  # needed for the author autocomplete on the book form
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("name", "id")

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(books_total=Count("books", distinct=True))

    def get_list_display(self, request):
        columns = super().get_list_display(request)
        return columns if can_view(request, Book) else tuple(c for c in columns if c != "book_count")

    @admin.display(description="Books", ordering="books_total")
    def book_count(self, obj):
        url = reverse("admin:api_book_changelist")
        return format_html('<a href="{}?authors__id__exact={}">{}</a>', url, obj.pk, obj.books_total)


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
    list_display = ("title", "author_names", "genre", "language", "rights", "is_published", "readable",
                    "has_file", "has_text", "price", "stock")
    list_filter = ("is_published", ReadableFilter, "rights", "language", "genre")
    search_fields = ("title", "authors__name")
    ordering = ("title", "id")
    inlines = [BookAuthorInline]
    # The old free-text author/genre fields stay hidden: authors come from the inline,
    # the genre from the dropdown.
    exclude = ("author", "author_name", "genre_name")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("genre").prefetch_related("book_authors__author")

    def get_urls(self):
        # Before the default urls, whose catch-all would swallow this one.
        return [
            path("rights-proof/<str:filename>/", self.admin_site.admin_view(self.rights_proof_view),
                 name="api_book_rights_proof"),
        ] + super().get_urls()

    def rights_proof_view(self, request, filename):
        """The only way to open a proof file: signed-in staff who may see books."""
        if not self.has_view_permission(request):
            raise PermissionDenied
        book = Book.objects.filter(rights_proof=f"{RIGHTS_PROOF_DIR}/{filename}").first()
        if book is None or not book.has_rights_proof:
            raise Http404
        # Always a download, never rendered in the admin's own origin.
        response = FileResponse(book.rights_proof.open("rb"), as_attachment=True, filename=filename)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @admin.display(description="Authors")
    def author_names(self, obj):
        return obj.author_names

    @admin.display(description="Public can read", boolean=True)
    def readable(self, obj):
        return obj.can_read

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
    list_display = ("id", "customer", "phone_number", "books", "status", "is_paid", "total", "created_at")
    list_filter = ("status", "is_paid", recent_filter("created_at", "ordered", "ordered"))
    search_fields = ("id", "customer", "phone_number", "user__email", "items__title")
    raw_id_fields = ("user",)
    inlines = [OrderItemInline]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("items").order_by("-created_at", "-id")

    @admin.display(description="Books")
    def books(self, obj):
        return Truncator(", ".join(f"{item.title} x{item.quantity}" for item in obj.items.all())).chars(80)

    @admin.display(description="Total")
    def total(self, obj):
        return f"${obj.total_price:,.2f}"


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("book", "user", "rating", "short_message", "date")
    list_filter = ("rating", recent_filter("date", "written", "written"))
    search_fields = ("book__title", "message", "user__email", "user__phone_number")
    list_select_related = ("book", "user")
    raw_id_fields = ("book", "user")
    ordering = ("-date", "-id")

    @admin.display(description="Message")
    def short_message(self, obj):
        return Truncator(obj.message or "").chars(80)


@admin.register(Flashsale)
class FlashsaleAdmin(admin.ModelAdmin):
    list_display = ("book", "discount", "start_time", "end_time", "running")
    list_filter = (SaleStateFilter,)
    search_fields = ("book__title",)
    list_select_related = ("book",)
    autocomplete_fields = ("book",)
    ordering = ("-start_time", "-id")

    @admin.display(description="Discount", ordering="discount_perc")
    def discount(self, obj):
        return f"{obj.discount_perc}%"

    @admin.display(description="Running now", boolean=True)
    def running(self, obj):
        return obj.start_time <= timezone.now() <= obj.end_time


@admin.register(Bill)
class BillAdmin(admin.ModelAdmin):
    """Card payments. Written by the payment endpoint, so the admin only shows them."""

    list_display = ("id", "order_id", "amount", "stripe_charge_id", "created_at")
    list_filter = (recent_filter("created_at", "paid", "paid"),)
    search_fields = ("stripe_charge_id", "order__id")
    ordering = ("-created_at", "-id")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LibraryEntry)
class LibraryEntryAdmin(admin.ModelAdmin):
    list_display = ("user", "book", "shelf", "page", "total_pages", "last_read_at", "deleted_at")
    list_filter = ("shelf",)
    search_fields = ("book__title", "user__email", "user__phone_number")
    raw_id_fields = ("user", "book")


@admin.register(ReadingDay)
class ReadingDayAdmin(admin.ModelAdmin):
    list_display = ("user", "date", "seconds")
    search_fields = ("user__email", "user__phone_number")
    list_select_related = ("user",)
    date_hierarchy = "date"
    raw_id_fields = ("user",)
