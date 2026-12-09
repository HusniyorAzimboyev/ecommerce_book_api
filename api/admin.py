from django.contrib import admin

from .models import Author, Book, Genre, LibraryEntry, Order, OrderItem, ReadingDay

admin.site.register([Book, Author, Genre])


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
