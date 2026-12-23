from django.contrib import admin
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils.html import format_html_join

from branding.email_delivery import send_platform_email
from support.models import Ticket, TicketAttachment, TicketMessage


class MessageInline(admin.TabularInline):
    """Existing messages are read-only history; add a row to reply as staff."""

    model = TicketMessage
    extra = 1
    fields = ["is_staff_reply", "is_internal", "author", "body", "files", "created_at"]
    readonly_fields = ["is_staff_reply", "author", "files", "created_at"]

    @admin.display(description="Attachments")
    def files(self, obj):
        if not obj.pk:
            return "-"
        return format_html_join(", ", '<a href="{}" target="_blank">{}</a>', (
            (reverse("admin:support_ticket_attachment", args=[a.pk]), a.name) for a in obj.attachments.all()
        )) or "-"

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ["subject", "user", "project", "status", "priority", "assigned_to", "rating", "updated_at"]
    list_filter = ["status", "priority", "assigned_to"]
    search_fields = ["subject", "user__email", "messages__body"]
    list_select_related = ["user", "project"]
    readonly_fields = ["user", "project", "subject", "rating", "created_at", "updated_at"]
    fields = ["subject", "user", "project", "status", "priority", "assigned_to", "rating", "created_at", "updated_at"]
    inlines = [MessageInline]
    actions = ["close_tickets"]

    def has_add_permission(self, request):
        return False

    def get_urls(self):
        return [path("attachment/<uuid:pk>/", self.admin_site.admin_view(self.attachment_view), name="support_ticket_attachment")] + super().get_urls()

    def attachment_view(self, request, pk):
        item = get_object_or_404(TicketAttachment, pk=pk)
        response = FileResponse(item.file.open("rb"), content_type=item.content_type)
        response["Content-Disposition"] = f'attachment; filename="{item.name}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @admin.action(description="Close selected tickets")
    def close_tickets(self, request, queryset):
        queryset.update(status="closed")

    def save_formset(self, request, form, formset, change):
        replies = formset.save(commit=False)
        for reply in replies:
            if not reply.pk and reply.body.strip():
                reply.author = request.user
                reply.is_staff_reply = True
                reply.save()
                if reply.is_internal:
                    continue
                ticket = reply.ticket
                ticket.status = "answered"
                ticket.save(update_fields=["status", "updated_at"])
                send_platform_email(
                    ticket.user.email, f"Re: {ticket.subject}",
                    f"{reply.body}\n\nYou can reply from your dashboard under Support.",
                )
        formset.save_m2m()
