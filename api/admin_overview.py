"""The owner's overview on the admin home page, and the list filters its numbers link to.

Each number and the list it opens are built from the same query, so they agree. Each number is
shown only to staff who may view that model in the admin.
"""
from datetime import timedelta

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, Q, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from api.views.reading import local_today
from billing.models import Bill

from .models import Author, Book, Flashsale, Genre, LibraryEntry, Order, ReadingDay, Review


def can_view(request, model):
    return admin.site.is_registered(model) and admin.site.get_model_admin(model).has_view_permission(request)


def since(days):
    return timezone.now() - timedelta(days=days)


def first_reading_date():
    """The first of the last 7 calendar days, today included (reading days are Tashkent days)."""
    return local_today() - timedelta(days=6)


def recent_reader_ids():
    return ReadingDay.objects.filter(date__gte=first_reading_date()).values("user_id")


def readable_book_ids():
    """Books a signed-out visitor can open right now.

    Asks Book.can_read, so the rights gate lives in one place. Only published books are loaded,
    and only the columns the gate looks at.
    """
    books = Book.objects.filter(is_published=True).only(
        "is_published", "rights", "public_domain_reason", "rights_proof", "pdf", "text")
    return [book.pk for book in books.iterator() if book.can_read]


# --- list filters -------------------------------------------------------------------------------

class ReadableFilter(admin.SimpleListFilter):
    title = "readable by the public"
    parameter_name = "readable"

    def lookups(self, request, model_admin):
        return [("yes", "Yes"), ("no", "No")]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(pk__in=readable_book_ids())
        if self.value() == "no":
            return queryset.exclude(pk__in=readable_book_ids())
        return queryset


def recent_filter(field, label, parameter):
    """A "last 7 / 30 days" filter on a date-time field."""

    class RecentFilter(admin.SimpleListFilter):
        title = label
        parameter_name = parameter

        def lookups(self, request, model_admin):
            return [("7", "Last 7 days"), ("30", "Last 30 days")]

        def queryset(self, request, queryset):
            if self.value() in ("7", "30"):
                return queryset.filter(**{f"{field}__gte": since(int(self.value()))})
            return queryset

    return RecentFilter


class RecentReaderFilter(admin.SimpleListFilter):
    """On the user list. Reading activity is only offered to staff who may view reading days."""

    title = "reading"
    parameter_name = "read"

    def lookups(self, request, model_admin):
        return [("7", "Read in the last 7 days")] if can_view(request, ReadingDay) else []

    def queryset(self, request, queryset):
        if self.value() == "7":
            return queryset.filter(pk__in=recent_reader_ids())
        return queryset


class SaleStateFilter(admin.SimpleListFilter):
    title = "state"
    parameter_name = "state"

    def lookups(self, request, model_admin):
        return [("running", "Running now"), ("upcoming", "Not started"), ("ended", "Ended")]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "running":
            return queryset.filter(start_time__lte=now, end_time__gte=now)
        if self.value() == "upcoming":
            return queryset.filter(start_time__gt=now)
        if self.value() == "ended":
            return queryset.filter(end_time__lt=now)
        return queryset


# --- the overview -------------------------------------------------------------------------------

def _list_url(model, **params):
    url = reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist")
    return f"{url}?{urlencode(params)}" if params else url


def _number(label, value, model=None, **params):
    return {"label": label, "value": value, "url": _list_url(model, **params) if model else None}


def _duration(seconds):
    hours, minutes = divmod(seconds // 60, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _books(request):
    items = []
    if can_view(request, Book):
        counts = Book.objects.aggregate(total=Count("id"), published=Count("id", filter=Q(is_published=True)))
        items += [
            _number("Books", counts["total"], Book),
            _number("Published", counts["published"], Book, is_published__exact=1),
            _number("Readable by the public", len(readable_book_ids()), Book, readable="yes"),
            _number("Drafts", counts["total"] - counts["published"], Book, is_published__exact=0),
        ]
    if can_view(request, Author):
        items.append(_number("Authors", Author.objects.count(), Author))
    if can_view(request, Genre):
        items.append(_number("Genres", Genre.objects.count(), Genre))
    return {"title": "Library", "items": items}


def _users(request):
    User = get_user_model()
    items = []
    may_list = can_view(request, User)
    if may_list:
        counts = User.objects.aggregate(
            total=Count("id"),
            week=Count("id", filter=Q(date_joined__gte=since(7))),
            month=Count("id", filter=Q(date_joined__gte=since(30))),
        )
        items += [
            _number("Users", counts["total"], User),
            _number("New users, 7 days", counts["week"], User, joined="7"),
            _number("New users, 30 days", counts["month"], User, joined="30"),
        ]
    if can_view(request, ReadingDay):
        readers = User.objects.filter(pk__in=recent_reader_ids()).count()
        items.append(_number("Active readers, 7 days", readers, User if may_list else None, read="7"))
    return {"title": "People", "items": items}


def _reading(request):
    items, note = [], ""
    if can_view(request, ReadingDay):
        first = first_reading_date()
        seconds = ReadingDay.objects.filter(date__gte=first).aggregate(total=Sum("seconds"))["total"] or 0
        items.append(_number("Time read, 7 days", _duration(seconds), ReadingDay, date__gte=first.isoformat()))
        note = "Only signed-in readers are counted: reading without an account is not recorded."
    if can_view(request, LibraryEntry):
        counts = LibraryEntry.objects.aggregate(
            **{shelf: Count("id", filter=Q(shelf=shelf)) for shelf, _ in LibraryEntry.SHELVES})
        for shelf, label in (("reading", "Books being read"), ("finished", "Books finished"),
                             ("want", "Saved for later")):
            items.append(_number(label, counts[shelf], LibraryEntry, shelf__exact=shelf))
    return {"title": "Reading", "items": items, "note": note}


def _reviews(request):
    items = []
    if can_view(request, Review):
        counts = Review.objects.aggregate(
            total=Count("id"), week=Count("id", filter=Q(date__gte=since(7))), rating=Avg("rating"))
        rating = "-" if counts["rating"] is None else f"{counts['rating']:.1f}"
        items += [
            _number("Reviews", counts["total"], Review),
            _number("New reviews, 7 days", counts["week"], Review, written="7"),
            _number("Average rating", rating, Review),
        ]
    return {"title": "Reviews", "items": items}


def _money(request):
    items = []
    if can_view(request, Order):
        counts = Order.objects.aggregate(
            total=Count("id"),
            paid=Count("id", filter=Q(is_paid=True)),
            pending=Count("id", filter=Q(status=Order.PENDING)),
        )
        items += [
            _number("Orders", counts["total"], Order),
            _number("Paid orders", counts["paid"], Order, is_paid__exact=1),
            _number("Waiting orders", counts["pending"], Order, status__exact=Order.PENDING),
        ]
    if can_view(request, Bill):
        paid = Bill.objects.aggregate(total=Sum("amount"))["total"] or 0
        items.append(_number("Card payments received", f"${paid:,.2f}", Bill))
    if can_view(request, Flashsale):
        now = timezone.now()
        running = Flashsale.objects.filter(start_time__lte=now, end_time__gte=now).count()
        items.append(_number("Flash sales running", running, Flashsale, state="running"))
    note = ("There are no paid plans or subscriptions in Book Journey. "
            "The only money the app records is from book orders.")
    return {"title": "Money", "items": items, "note": note}


def overview(request):
    """The sections this staff member may see. Empty sections are left out."""
    sections = (build(request) for build in (_books, _users, _reading, _reviews, _money))
    return [section for section in sections if section["items"]]
