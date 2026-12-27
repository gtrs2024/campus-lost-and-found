from django.urls import path

from . import views

urlpatterns = [
    path("feed/", views.feed, name="feed"),
    path("lost/", views.lost_list, name="lost_list"),
    path("lost/archive/", views.lost_archive, name="lost_archive"),
    path("lost/new/", views.lost_create, name="lost_create"),
    path("lost/<int:pk>/", views.lost_detail, name="lost_detail"),
    path("lost/<int:pk>/edit/", views.lost_edit, name="lost_edit"),
    path("lost/<int:pk>/remove/", views.lost_remove, name="lost_remove"),
    path("lost/<int:pk>/archive/", views.lost_to_archive, name="lost_to_archive"),
    path("lost/<int:pk>/post-again/", views.lost_post_again, name="lost_post_again"),
    path("lost/<int:pk>/got-it-back/", views.lost_got_back, name="lost_got_back"),
    path("lost/<int:pk>/i-have-this/", views.lost_have_this, name="lost_have_this"),
    path("lost/photos/<int:pk>/", views.lost_photo, name="lost_photo"),
    path("lost/chats/<int:pk>/", views.direct_chat, name="direct_chat"),
    path("lost/chats/<int:pk>/archive/", views.direct_archive, name="direct_archive"),
    path("lost/chats/<int:pk>/end/", views.direct_end, name="direct_end"),
    path("lost/chats/<int:pk>/report/", views.direct_report, name="direct_report"),
    path("lost/chats/<int:pk>/got-it-back/", views.direct_got_back, name="direct_got_back"),
    path("staff/reports/<int:pk>/", views.report, name="report"),
]
