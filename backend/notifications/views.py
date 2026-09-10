from django.utils import timezone
from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from notifications.models import Notification
from notifications.serializers import NotificationSerializer
from projects.models import Project


class NotificationListView(generics.ListAPIView):
    """
    GET /notifications/ -- every notification across every project this
    user has access to (any role -- a notification is informational, not
    a permission-gated action). ?project_id= narrows to one project, used
    by ProjectDetailPage's own notification panel.
    """

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = NotificationSerializer

    def get_queryset(self):
        projects = Project.objects.for_user(self.request.user)
        qs = Notification.objects.filter(project__in=projects).select_related("project")
        project_id = self.request.query_params.get("project_id")
        if project_id:
            qs = qs.filter(project_id=project_id)
        return qs


class NotificationUnreadCountView(APIView):
    """GET /notifications/unread-count/ -- for the dashboard bell badge, without fetching every notification's body."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        projects = Project.objects.for_user(request.user)
        count = Notification.objects.filter(project__in=projects, read_at__isnull=True).count()
        return Response({"unread_count": count})


class NotificationMarkReadView(APIView):
    """POST /notifications/{id}/read/"""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, notification_id):
        projects = Project.objects.for_user(request.user)
        notification = generics.get_object_or_404(Notification.objects.filter(project__in=projects), pk=notification_id)
        if not notification.read_at:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at"])
        return Response(NotificationSerializer(notification).data)


class NotificationMarkAllReadView(APIView):
    """POST /notifications/read-all/ -- optionally scoped to ?project_id=."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        projects = Project.objects.for_user(request.user)
        qs = Notification.objects.filter(project__in=projects, read_at__isnull=True)
        project_id = request.query_params.get("project_id")
        if project_id:
            qs = qs.filter(project_id=project_id)
        qs.update(read_at=timezone.now())
        return Response({"marked": True})
