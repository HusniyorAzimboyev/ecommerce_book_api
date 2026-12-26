from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models import F, Q


class Project(models.Model):
    """Something the team spends time on. Archived projects keep their history."""

    name = models.CharField(max_length=80, unique=True)
    is_active = models.BooleanField("active", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class WorkSession(models.Model):
    """One stretch of work, from starting the stopwatch to stopping it."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="work_sessions")
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="sessions")
    plan = models.CharField("planned to do", max_length=200, blank=True)
    summary = models.TextField("what was done", blank=True, max_length=2000)
    started_at = models.DateTimeField()
    # Empty while the stopwatch is running.
    ended_at = models.DateTimeField(null=True, blank=True)
    # True when the end time was typed in instead of taken from the clock.
    edited = models.BooleanField("end time corrected", default=False)

    class Meta:
        ordering = ["-started_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["user"], condition=Q(ended_at__isnull=True),
                                    name="one_running_session_per_user"),
            models.CheckConstraint(condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")),
                                   name="session_ends_after_start"),
        ]

    def __str__(self):
        return f"{self.user} - {self.project} ({self.started_at:%Y-%m-%d %H:%M})"


class Member(get_user_model()):
    """An account seen as a team member. Only for the admin page; there is no table of its own."""

    class Meta:
        proxy = True
        verbose_name = "team member"
