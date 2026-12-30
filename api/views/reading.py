from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import Book, LibraryEntry, ReadingDay
from api.reading_sync import run_sync
from api.serializers.reading import LibraryEntrySer, ReadingPingSer
from api.serializers.sync import AnnotationSer, SyncLibraryEntrySer, SyncRequestSer

LOCAL_TZ = ZoneInfo("Asia/Tashkent")
# One ping can add at most this much reading time, so a tab left open doesn't count as reading.
MAX_PING_SECONDS = 90
# A day counts toward the streak once the reader has read this long.
STREAK_SECONDS = 60


def local_today():
    return timezone.now().astimezone(LOCAL_TZ).date()


class LibraryViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """The signed-in reader's shelves. Entries are addressed by book id: /library/<book_id>/."""

    permission_classes = [IsAuthenticated]
    serializer_class = LibraryEntrySer
    pagination_class = None
    lookup_url_kwarg = "pk"

    def get_queryset(self):
        # Shelves only list published books, so a book that was taken down disappears from them.
        qs = (LibraryEntry.objects.filter(user=self.request.user, book__is_published=True, deleted_at=None)
              .select_related("book").prefetch_related("book__book_authors__author"))
        shelf = self.request.query_params.get("shelf")
        if shelf:
            qs = qs.filter(shelf=shelf)
        return qs

    def get_object(self):
        return get_object_or_404(LibraryEntry, user=self.request.user, book_id=self.kwargs["pk"],
                                 book__is_published=True, deleted_at=None)

    def retrieve(self, request, pk=None):
        return Response(self.get_serializer(self.get_object()).data)

    def update(self, request, pk=None):
        """Add the book to the library or change its shelf, page or bookmarks."""
        book = get_object_or_404(Book, pk=pk, is_published=True)
        entry, created = LibraryEntry.objects.get_or_create(user=request.user, book=book)
        if entry.deleted_at:
            entry.revive()
            created = True
        ser = self.get_serializer(entry, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        now = timezone.now()
        shelf = ser.validated_data.pop("shelf", None)
        page = ser.validated_data.get("page")
        if page is not None and page != entry.page:
            # the exact place belonged to the old page
            entry.set_position(None)
            entry.position_updated_at = now
        for field, value in ser.validated_data.items():
            setattr(entry, field, value)
        if shelf:
            entry.move_to(shelf, now)
            entry.shelf_updated_at = now
        entry.save()
        return Response(self.get_serializer(entry).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    partial_update = update

    def destroy(self, request, pk=None):
        entry = self.get_object()
        entry.mark_deleted(timezone.now())
        entry.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReadingPingView(APIView):
    """Called by the reader while a book is open: saves the page and adds reading time."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = ReadingPingSer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        book = data["book"]
        seconds = min(data["seconds"], MAX_PING_SECONDS)

        with transaction.atomic():
            entry, _ = LibraryEntry.objects.select_for_update().get_or_create(user=request.user, book=book)
            if entry.deleted_at:
                entry.revive()
            now = timezone.now()
            total = data["total_pages"] or entry.total_pages
            entry.total_pages = total
            page = min(data["page"], total) if total else data["page"]
            position = data.get("position")
            # A ping without a position keeps the stored one only while the page stays the same.
            if page != entry.page or (position and position != entry.position):
                entry.set_position(position)
                entry.position_updated_at = now
            entry.page = page
            entry.last_read_at = now
            if entry.shelf == LibraryEntry.WANT:
                entry.move_to(LibraryEntry.READING, now)
            if total and entry.page >= total and entry.shelf != LibraryEntry.FINISHED:
                entry.move_to(LibraryEntry.FINISHED, now)
            entry.save()

            if seconds:
                day, _ = ReadingDay.objects.get_or_create(user=request.user, date=local_today())
                ReadingDay.objects.filter(pk=day.pk).update(seconds=F("seconds") + seconds)

        return Response(LibraryEntrySer(entry, context={"request": request}).data)


class ReadingSyncView(APIView):
    """Send this device's changes, get everything that changed since its last sync (see api.reading_sync)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = SyncRequestSer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = run_sync(request.user, **ser.validated_data)
        context = {"request": request}
        return Response({
            "server_time": serializers.DateTimeField().to_representation(result["server_time"]),
            "library": SyncLibraryEntrySer(result["library"], many=True, context=context).data,
            "annotations": AnnotationSer(result["annotations"], many=True).data,
            "replaced": result["replaced"],
            "rejected": result["rejected"],
        })


def streaks(dates, today):
    """(current, best) runs of consecutive days. The current run may end yesterday."""
    best = run = 0
    prev = None
    for d in sorted(dates):
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        best = max(best, run)
        prev = d
    current = 0
    day = today if today in dates else today - timedelta(days=1)
    while day in dates:
        current += 1
        day -= timedelta(days=1)
    return current, best


class ReadingStatsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        today = local_today()
        days = {d.date: d.seconds for d in ReadingDay.objects.filter(user=request.user)}
        active = {d for d, s in days.items() if s >= STREAK_SECONDS}
        current, best = streaks(active, today)
        week = [today - timedelta(days=i) for i in range(6, -1, -1)]
        shelves = LibraryEntry.objects.filter(user=request.user, deleted_at=None)
        return Response({
            "streak": current,
            "best_streak": best,
            "read_today": today in active,
            "today_seconds": days.get(today, 0),
            "total_seconds": sum(days.values()),
            "week": [{"date": d.isoformat(), "seconds": days.get(d, 0)} for d in week],
            "goal_seconds": STREAK_SECONDS,
            "reading": shelves.filter(shelf=LibraryEntry.READING).count(),
            "finished": shelves.filter(shelf=LibraryEntry.FINISHED).count(),
            "want": shelves.filter(shelf=LibraryEntry.WANT).count(),
        })
