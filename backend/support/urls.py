from django.urls import path

from support import views

urlpatterns = [
    path("tickets/", views.TicketListCreateView.as_view(), name="ticket-list"),
    path("tickets/<uuid:ticket_id>/", views.TicketDetailView.as_view(), name="ticket-detail"),
    path("tickets/<uuid:ticket_id>/reply/", views.TicketReplyView.as_view(), name="ticket-reply"),
    path("attachments/<uuid:attachment_id>/", views.TicketAttachmentView.as_view(), name="ticket-attachment"),
    path("tickets/<uuid:ticket_id>/rate/", views.TicketRateView.as_view(), name="ticket-rate"),
    path("tickets/<uuid:ticket_id>/close/", views.TicketCloseView.as_view(), name="ticket-close"),
]
