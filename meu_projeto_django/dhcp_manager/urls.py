from django.urls import path
from . import views

app_name = "dhcp_manager"

urlpatterns = [
    path("", views.dhcp_console, name="dhcp_console"),
]