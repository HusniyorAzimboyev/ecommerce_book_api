from django import forms
from django.contrib import admin
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password

from .models import Member, Project, WorkSession
from .permissions import TEAM_GROUP


class MemberForm(forms.ModelForm):
    """A name and a password are all a member needs."""

    first_name = forms.CharField(label="Name", max_length=30, help_text="Used to sign in.")
    password1 = forms.CharField(label="New password", widget=forms.PasswordInput, required=False)
    password2 = forms.CharField(label="New password again", widget=forms.PasswordInput, required=False)

    class Meta:
        model = Member
        fields = ["first_name", "is_active"]

    def clean_first_name(self):
        name = self.cleaned_data["first_name"].strip()
        others = Member.objects.filter(groups__name=TEAM_GROUP, first_name__iexact=name).exclude(pk=self.instance.pk)
        if others.exists():
            raise forms.ValidationError("Someone on the team already signs in with this name.")
        return name

    def clean(self):
        data = super().clean()
        first, second = data.get("password1"), data.get("password2")
        if not first and not second:
            if not (self.instance.pk and self.instance.has_usable_password()):
                self.add_error("password1", "Set a password so this person can sign in.")
        elif first != second:
            self.add_error("password2", "The two passwords don't match.")
        else:
            try:
                validate_password(first, Member(first_name=data.get("first_name", "")))
            except forms.ValidationError as error:
                self.add_error("password1", error)
        return data

    def save(self, commit=True):
        member = super().save(commit=False)
        if self.cleaned_data.get("password1"):
            member.set_password(self.cleaned_data["password1"])
        if commit:
            member.save()
        return member


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    form = MemberForm
    fields = ["first_name", "password1", "password2", "is_active"]
    list_display = ("first_name", "can_sign_in", "is_active")
    search_fields = ("first_name",)
    actions = ["remove_from_team"]

    def get_queryset(self, request):
        return super().get_queryset(request).filter(groups__name=TEAM_GROUP).order_by("first_name", "pk")

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.groups.add(Group.objects.get(name=TEAM_GROUP))

    # Deleting here would delete the person's whole account: they can only be removed from the team.
    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(boolean=True, description="Has a password")
    def can_sign_in(self, member):
        return member.has_usable_password()

    @admin.action(description="Remove from the team", permissions=["change"])
    def remove_from_team(self, request, queryset):
        group = Group.objects.get(name=TEAM_GROUP)
        group.user_set.remove(*queryset.values_list("pk", flat=True))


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
