from django.contrib import admin

from .models import CustomUser, TelegramLogin


@admin.register(CustomUser)
class CustomUserAdmin(admin.ModelAdmin):
    list_display = ("id", "email", "email_verified", "phone_number", "telegram_id", "first_name", "is_staff", "date_joined")
    list_filter = ("is_staff", "email_verified", "is_active")
    search_fields = ("email", "phone_number", "first_name", "last_name")
    exclude = ("password",)
    readonly_fields = ("date_joined", "last_login", "google_sub", "telegram_id")


@admin.register(TelegramLogin)
class TelegramLoginAdmin(admin.ModelAdmin):
    list_display = ("id", "status", "user", "chat_id", "created_at")
    list_filter = ("status",)
    readonly_fields = [f.name for f in TelegramLogin._meta.fields]
