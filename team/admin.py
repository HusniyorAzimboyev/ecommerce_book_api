from django.contrib import admin

from .models import Project, WorkSession


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "created_at")
    list_editable = ("is_active",)
    search_fields = ("name",)


@admin.register(WorkSession)
class WorkSessionAdmin(admin.ModelAdmin):
    list_display = ("user", "project", "started_at", "ended_at", "edited")
    list_filter = ("project", "edited")
    search_fields = ("user__first_name", "user__email", "summary")
    autocomplete_fields = ("user", "project")
    list_select_related = ("user", "project")
    date_hierarchy = "started_at"
