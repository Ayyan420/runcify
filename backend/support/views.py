from django.http import FileResponse
from rest_framework import generics, permissions, serializers, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from audit.models import record
from core.throttles import WriteScopedThrottle
from branding.alerts import alert_operator
from projects.models import Project
from support import attachments
from support.models import Ticket, TicketAttachment, TicketMessage
from support.serializers import TicketDetailSerializer, TicketSerializer


class _CreateTicketSerializer(TicketSerializer):
    message = serializers.CharField(max_length=10000, write_only=True)

    class Meta(TicketSerializer.Meta):
        fields = TicketSerializer.Meta.fields + ["message"]
        read_only_fields = [f for f in TicketSerializer.Meta.read_only_fields]

    def validate_project(self, project):
        if project and not Project.objects.for_user(self.context["request"].user).filter(pk=project.pk).exists():
            raise serializers.ValidationError("Choose one of your own projects.")
        return project


class TicketListCreateView(generics.ListCreateAPIView):
    """GET /support/tickets/ (own tickets) and POST (open a ticket with its first message)."""

    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    throttle_classes = [AnonRateThrottle, UserRateThrottle, WriteScopedThrottle]
    write_throttle_scope = "support_write"

    def create(self, request, *args, **kwargs):
        try:
            self._checked = attachments.validate(request.FILES.getlist("files"))
        except attachments.AttachmentError as exc:
            return Response({"error": {"code": "bad_attachment", "message": str(exc)}}, status=400)
        return super().create(request, *args, **kwargs)

    def get_serializer_class(self):
        return _CreateTicketSerializer if self.request.method == "POST" else TicketSerializer

    def get_queryset(self):
        return Ticket.objects.filter(user=self.request.user).select_related("project")

    def perform_create(self, serializer):
        text = serializer.validated_data.pop("message")
        ticket = serializer.save(user=self.request.user)
        message = TicketMessage.objects.create(ticket=ticket, author=self.request.user, body=text)
        attachments.save(message, self._checked)
        record("support.ticket_opened", ticket, actor=self.request.user)
        alert_operator(f"New support ticket: {ticket.subject}", f"From {self.request.user.email} (priority {ticket.priority}).\n\n{text[:1000]}")


class _OwnTicketMixin:
    permission_classes = [permissions.IsAuthenticated]

    def get_ticket(self, request, ticket_id):
        # Scoped to the requester: someone else's ticket is a 404, not a 403.
        return generics.get_object_or_404(Ticket.objects.filter(user=request.user), id=ticket_id)


class TicketDetailView(_OwnTicketMixin, APIView):
    def get(self, request, ticket_id):
        return Response(TicketDetailSerializer(self.get_ticket(request, ticket_id)).data)


class TicketReplyView(_OwnTicketMixin, APIView):
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    throttle_classes = [AnonRateThrottle, UserRateThrottle, WriteScopedThrottle]
    write_throttle_scope = "support_write"

    def post(self, request, ticket_id):
        ticket = self.get_ticket(request, ticket_id)
        body = str(request.data.get("body", "")).strip()
        if not body:
            return Response({"error": {"code": "empty", "message": "Write a message first."}}, status=400)
        if len(body) > 10000:
            return Response({"error": {"code": "too_long", "message": "That message is too long."}}, status=400)
        try:
            checked = attachments.validate(request.FILES.getlist("files"))
        except attachments.AttachmentError as exc:
            return Response({"error": {"code": "bad_attachment", "message": str(exc)}}, status=400)
        message = TicketMessage.objects.create(ticket=ticket, author=request.user, body=body)
        attachments.save(message, checked)
        ticket.status = "open"  # a customer reply reopens a closed or answered ticket
        ticket.save(update_fields=["status", "updated_at"])
        return Response(TicketDetailSerializer(ticket).data, status=status.HTTP_201_CREATED)


class TicketCloseView(_OwnTicketMixin, APIView):
    def post(self, request, ticket_id):
        ticket = self.get_ticket(request, ticket_id)
        rating = request.data.get("rating")
        if rating not in (None, "") and str(rating) not in {"1", "2", "3", "4", "5"}:
            return Response({"error": {"code": "bad_rating", "message": "Rating must be 1 to 5."}}, status=400)
        ticket.status = "closed"
        if rating not in (None, ""):
            ticket.rating = int(rating)
        ticket.save(update_fields=["status", "rating", "updated_at"])
        record("support.ticket_closed", ticket, actor=request.user)
        return Response(TicketDetailSerializer(ticket).data)


class TicketRateView(_OwnTicketMixin, APIView):
    """POST /support/tickets/<id>/rate/ {rating 1-5, comment} -- rate the help on a closed ticket (changeable)."""

    def post(self, request, ticket_id):
        ticket = self.get_ticket(request, ticket_id)
        if ticket.status != "closed":
            return Response({"error": {"code": "not_closed", "message": "You can rate a ticket once it is closed."}}, status=400)
        rating = str(request.data.get("rating", ""))
        if rating not in {"1", "2", "3", "4", "5"}:
            return Response({"error": {"code": "bad_rating", "message": "Rating must be 1 to 5."}}, status=400)
        ticket.rating = int(rating)
        ticket.rating_comment = str(request.data.get("comment", "")).strip()[:500]
        ticket.save(update_fields=["rating", "rating_comment", "updated_at"])
        record("support.ticket_rated", ticket, actor=request.user)
        return Response(TicketDetailSerializer(ticket).data)


class TicketAttachmentView(APIView):
    """GET /support/attachments/<id>/ -- the ticket's owner or staff. Never a public URL."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, attachment_id):
        qs = TicketAttachment.objects.all() if request.user.is_staff else TicketAttachment.objects.filter(message__ticket__user=request.user)
        item = generics.get_object_or_404(qs, pk=attachment_id)
        response = FileResponse(item.file.open("rb"), content_type=item.content_type, filename=item.name)
        # Customer-supplied content: never let the browser run or sniff it.
        response["Content-Disposition"] = f'attachment; filename="{item.name}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
