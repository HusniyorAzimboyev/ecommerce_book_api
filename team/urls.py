from django.urls import path

from . import views

urlpatterns = [
    path("", views.DashboardView.as_view(), name="team-dashboard"),
    path("login/", views.LoginView.as_view(), name="team-login"),
    path("projects/", views.ProjectCreateView.as_view(), name="team-projects"),
    path("sessions/", views.SessionListView.as_view(), name="team-sessions"),
    path("sessions/stop/", views.StopView.as_view(), name="team-stop"),
]
