from rest_framework import permissions

# Membership is a group of its own on purpose: `is_staff` also lets people edit the catalog.
TEAM_GROUP = "Team"


def is_team_member(user):
    if not (user and user.is_authenticated and user.is_active):
        return False
    return user.is_superuser or user.groups.filter(name=TEAM_GROUP).exists()


class IsTeamMember(permissions.BasePermission):
    message = "This page is for team members."

    def has_permission(self, request, view):
        return is_team_member(request.user)
