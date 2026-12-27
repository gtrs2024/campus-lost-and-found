from django.urls import path

from . import views

urlpatterns = [
    path("items/<int:pk>/claim/", views.item_claim, name="item_claim"),
    path("claims/", views.my_claims, name="my_claims"),
    path("claims/<int:pk>/code/", views.handover_code, name="handover_code"),
    path("chats/", views.chat_list, name="chat_list"),
    path("chats/archived/", views.chat_list, {"archived": True}, name="archived_chats"),
    path("chats/<int:pk>/", views.chat, name="chat"),
    path("chats/<int:pk>/archive/", views.chat_archive, name="chat_archive"),
    path("staff/", views.staff_desk, name="staff_desk"),
    path("staff/items/<int:pk>/", views.review, name="review"),
    path("staff/items/<int:pk>/receive/", views.item_receive, name="item_receive"),
    path("staff/claims/<int:pk>/decide/", views.claim_decide, name="claim_decide"),
    path("staff/claims/<int:pk>/cancel/", views.claim_cancel, name="claim_cancel"),
    path("staff/claims/<int:pk>/hand-over/", views.claim_hand_over, name="claim_hand_over"),
    path("staff/claims/<int:pk>/open-chat/", views.claim_open_chat, name="claim_open_chat"),
    path("staff/claims/<int:pk>/block/", views.claim_block, name="claim_block"),
]
