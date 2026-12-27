from django.contrib import admin
from django.urls import include, path

from accounts.views import admin_login

urlpatterns = [
    path("admin/login/", admin_login),  # must come before the next line
    path("admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("items.urls")),
    path("", include("claims.urls")),
    path("", include("lost.urls")),
    path("", include("security.urls")),
]
