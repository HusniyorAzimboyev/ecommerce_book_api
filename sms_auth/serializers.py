from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from team.permissions import is_team_member

User = get_user_model()
LANGS = ("en", "uz", "ru")


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()
    lang = serializers.ChoiceField(LANGS, default="en")

    def validate_email(self, value):
        return value.strip().lower()


class RegisterSerializer(EmailSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    first_name = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        try:
            validate_password(attrs["password"], User(email=attrs["email"], first_name=attrs["first_name"]))
        except Exception as exc:  # django.core.exceptions.ValidationError
            raise serializers.ValidationError({"password": list(getattr(exc, "messages", [str(exc)]))})
        return attrs


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False)

    def validate_email(self, value):
        return value.strip().lower()


class UidTokenSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()


class PasswordResetConfirmSerializer(UidTokenSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)


class GoogleSerializer(serializers.Serializer):
    credential = serializers.CharField()


class TelegramPollSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=64)


class MeSerializer(serializers.ModelSerializer):
    telegram_linked = serializers.SerializerMethodField()
    google_linked = serializers.SerializerMethodField()
    has_password = serializers.SerializerMethodField()
    is_team_member = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "email", "email_verified", "phone_number", "first_name", "last_name",
            "telegram_linked", "google_linked", "has_password", "is_team_member",
        ]
        read_only_fields = ["id", "email", "email_verified", "phone_number"]

    def get_telegram_linked(self, obj):
        return obj.telegram_id is not None

    def get_google_linked(self, obj):
        return bool(obj.google_sub)

    def get_has_password(self, obj):
        return obj.has_usable_password()

    def get_is_team_member(self, obj):
        return is_team_member(obj)
