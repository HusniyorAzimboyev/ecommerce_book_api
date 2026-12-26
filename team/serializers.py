from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from .models import Project, WorkSession

# Longer than this and the stopwatch was probably left running.
LONG_SESSION = timedelta(hours=8)


def display_name(user):
    """A name teammates recognise, without showing a whole email address or phone number."""
    full = f"{user.first_name} {user.last_name}".strip()
    if full:
        return full
    return user.email.split("@")[0] if user.email else f"Member {user.pk}"


class ProjectSer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ["id", "name"]
        # Uniqueness is checked below, ignoring case.
        extra_kwargs = {"name": {"validators": []}}

    def validate_name(self, value):
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Give the project a name.")
        if Project.objects.filter(name__iexact=value).exists():
            raise serializers.ValidationError("A project with this name already exists.")
        return value


class WorkSessionSer(serializers.ModelSerializer):
    person = serializers.SerializerMethodField()
    project = ProjectSer(read_only=True)
    seconds = serializers.SerializerMethodField()
    long = serializers.SerializerMethodField()

    class Meta:
        model = WorkSession
        fields = ["id", "person", "project", "plan", "summary", "started_at", "ended_at", "seconds", "edited", "long"]

    def get_person(self, obj):
        return {"id": obj.user_id, "name": display_name(obj.user)}

    def _duration(self, obj):
        return (obj.ended_at or timezone.now()) - obj.started_at

    def get_seconds(self, obj):
        return int(self._duration(obj).total_seconds())

    def get_long(self, obj):
        return self._duration(obj) > LONG_SESSION


class LoginSer(serializers.Serializer):
    name = serializers.CharField(max_length=30)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class StartSer(serializers.Serializer):
    project = serializers.PrimaryKeyRelatedField(queryset=Project.objects.filter(is_active=True))
    plan = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class StopSer(serializers.Serializer):
    summary = serializers.CharField(max_length=2000)  # required, and blank is refused
    # Only for a forgotten stopwatch: when the work really ended.
    ended_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
