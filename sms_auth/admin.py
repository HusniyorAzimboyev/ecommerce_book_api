from django.contrib import admin

from api.admin_overview import RecentReaderFilter, recent_filter

from .models import CustomUser, TelegramLogin


@admin.register(CustomUser)
class CustomUserAdmin(admin.ModelAdmin):
    list_display = ("id", "email", "email_verified", "phone_number", "telegram_id", "first_name", "last_name",
                    "is_staff", "is_active", "date_joined")
    list_filter = (recent_filter("date_joined", "joined", "joined"), RecentReaderFilter, "is_staff",
                   "email_verified", "is_active")
    search_fields = ("email", "phone_number", "first_name", "last_name")
    ordering = ("-date_joined", "-id")
    exclude = ("password",)
    readonly_fields = ("date_joined", "last_login", "google_sub", "telegram_id")


@admin.register(TelegramLogin)
class TelegramLoginAdmin(admin.ModelAdmin):
    list_display = ("id", "status", "user", "chat_id", "created_at")
    list_filter = ("status",)
    readonly_fields = [f.name for f in TelegramLogin._meta.fields]
