from django.urls import path

from . import views

app_name = "web"

urlpatterns = [
    path("", views.root, name="root"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("app/", views.home, name="home"),
    path("app/<str:area>/", views.page, {"module": "dashboard"}, name="dashboard"),
    path("app/<str:area>/<str:module>/", views.page, name="module"),
]
