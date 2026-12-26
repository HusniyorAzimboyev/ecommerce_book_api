from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import DurationField, F, Q, Sum
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from api.views.reading import LOCAL_TZ, local_today
from sms_auth.views import issue_tokens

from .models import Project, WorkSession
from .permissions import TEAM_GROUP, IsTeamMember
from .serializers import LoginSer, ProjectSer, StartSer, StopSer, WorkSessionSer, display_name


def team_users():
    return get_user_model().objects.filter(groups__name=TEAM_GROUP, is_active=True)


class LoginView(APIView):
    """Name and password, for team members only. Passwords are set in the admin."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth"  # the same limit as the other sign-in endpoints

    def post(self, request):
        ser = LoginSer(data=request.data)
        ser.is_valid(raise_exception=True)
        name, password = ser.validated_data["name"], ser.validated_data["password"]
        found = list(team_users().filter(first_name__iexact=name))
        for user in found:
            if user.check_password(password):
                return Response(issue_tokens(user))
        if not found:
            # Take as long as a wrong password would, so response times don't list the members.
            get_user_model()().set_password(password)
        return Response({"detail": "Wrong name or password."}, status=status.HTTP_401_UNAUTHORIZED)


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


def last_days(user_ids, count=7):
    """Finished seconds on each of the last `count` Tashkent days, oldest first, per user."""
    today = local_today()
    starts = [day_start(today - timedelta(days=back)) for back in range(count - 1, -1, -1)]
    result = {pk: [0] * count for pk in user_ids}
    recent = (finished().filter(user_id__in=user_ids, ended_at__gt=starts[0])
              .values_list("user_id", "started_at", "ended_at"))
    for pk, started, ended in recent:
        for i, since in enumerate(starts):
            overlap = min(ended, since + timedelta(days=1)) - max(started, since)
            result[pk][i] += max(0, int(overlap.total_seconds()))
    return result


def members(me):
    """Everyone on the team, the person asking first, each with their last week and last note."""
    found = (get_user_model().objects
             .filter(Q(groups__name=TEAM_GROUP) | Q(pk=me.pk) | Q(work_sessions__ended_at__isnull=True,
                                                                  work_sessions__isnull=False),
                     is_active=True)
             .distinct())
    users = sorted(found, key=lambda user: (user.pk != me.pk, display_name(user).lower(), user.pk))
    days = last_days([user.pk for user in users])
    rows = []
    for user in users:
        last = sessions().filter(user=user, ended_at__isnull=False).order_by("-ended_at", "-id").first()
        rows.append({"id": user.pk, "name": display_name(user), "is_me": user.pk == me.pk, "days": days[user.pk],
                     "last": WorkSessionSer(last).data if last else None})
    return rows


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
            "members": members(request.user),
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
