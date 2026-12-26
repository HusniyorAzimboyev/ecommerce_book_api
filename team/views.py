from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import DurationField, F, Sum
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from api.views.reading import LOCAL_TZ, local_today

from .models import Project, WorkSession
from .permissions import IsTeamMember
from .serializers import ProjectSer, StartSer, StopSer, WorkSessionSer, display_name


def people_names(ids):
    return {user.pk: display_name(user) for user in get_user_model().objects.filter(pk__in=ids)}


def project_names(ids):
    return dict(Project.objects.filter(pk__in=ids).values_list("pk", "name"))


def day_start(date):
    return datetime.combine(date, time.min, tzinfo=LOCAL_TZ)


def sessions():
    return WorkSession.objects.select_related("user", "project")


def finished():
    return WorkSession.objects.filter(ended_at__isnull=False)


def totals(field):
    """
    Seconds of finished work today, this week (from Monday) and in all, per user or per project.
    Days are Tashkent days; a session that crosses midnight is split between them.
    """
    today = local_today()
    starts = {"today": day_start(today), "week": day_start(today - timedelta(days=today.weekday()))}

    result = {}
    overall = (finished().values(field)
               .annotate(total=Sum(F("ended_at") - F("started_at"), output_field=DurationField()))
               .order_by())
    for row in overall:
        result[row[field]] = {"today": 0, "week": 0, "all": int(row["total"].total_seconds())}

    recent = finished().filter(ended_at__gt=starts["week"]).values_list(field, "started_at", "ended_at")
    for key, started, ended in recent:
        for period, since in starts.items():
            # setdefault: a session may have been stopped between the two queries.
            result.setdefault(key, {"today": 0, "week": 0, "all": 0})[period] += max(0, int((ended - max(started, since)).total_seconds()))
    return result


def named_totals(field, names_for):
    """Totals with a name on each row, the busiest this week first. `names_for` maps ids to names."""
    found = totals(field)
    names = names_for(list(found))
    rows = [{"id": key, "name": names[key], **value} for key, value in found.items()]
    return sorted(rows, key=lambda row: (-row["week"], -row["all"], row["name"].lower()))


class DashboardView(APIView):
    """Everything the team page shows above the log."""

    permission_classes = [IsTeamMember]

    def get(self, request):
        running = list(sessions().filter(ended_at__isnull=True).order_by("started_at"))
        mine = next((s for s in running if s.user_id == request.user.id), None)
        return Response({
            # The page counts from the server's clock, so a wrong clock on a laptop doesn't matter.
            "now": timezone.now(),
            "mine": WorkSessionSer(mine).data if mine else None,
            "running": WorkSessionSer(running, many=True).data,
            "projects": ProjectSer(Project.objects.filter(is_active=True), many=True).data,
            "people": named_totals("user_id", people_names),
            "project_totals": named_totals("project_id", project_names),
        })


class ProjectCreateView(generics.CreateAPIView):
    permission_classes = [IsTeamMember]
    serializer_class = ProjectSer


class LogPagination(PageNumberPagination):
    page_size = 20


class SessionListView(generics.ListAPIView):
    """GET: finished sessions, newest first (?person=, ?project=). POST: start the stopwatch."""

    permission_classes = [IsTeamMember]
    serializer_class = WorkSessionSer
    pagination_class = LogPagination

    def get_queryset(self):
        qs = sessions().filter(ended_at__isnull=False).order_by("-ended_at", "-id")
        for param, field in (("person", "user_id"), ("project", "project_id")):
            value = self.request.query_params.get(param, "")
            if value.isdigit():
                qs = qs.filter(**{field: int(value)})
        return qs

    def post(self, request):
        ser = StartSer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                session = WorkSession.objects.create(user=request.user, started_at=timezone.now(),
                                                     **ser.validated_data)
        except IntegrityError:
            return Response({"detail": "Your stopwatch is already running."}, status=status.HTTP_409_CONFLICT)
        return Response(WorkSessionSer(session).data, status=status.HTTP_201_CREATED)


class StopView(APIView):
    permission_classes = [IsTeamMember]

    def post(self, request):
        ser = StopSer(data=request.data)
        ser.is_valid(raise_exception=True)
        with transaction.atomic():
            session = (WorkSession.objects.select_for_update()
                       .filter(user=request.user, ended_at__isnull=True).first())
            if session is None:
                return Response({"detail": "Your stopwatch is not running."}, status=status.HTTP_409_CONFLICT)
            now = timezone.now()
            ended_at = ser.validated_data["ended_at"]
            if ended_at is not None and not session.started_at < ended_at <= now:
                return Response({"ended_at": ["The end must be after the start and not in the future."]},
                                status=status.HTTP_400_BAD_REQUEST)
            session.edited = ended_at is not None
            session.ended_at = ended_at or now
            session.summary = ser.validated_data["summary"]
            session.save(update_fields=["ended_at", "summary", "edited"])
        return Response(WorkSessionSer(sessions().get(pk=session.pk)).data)
