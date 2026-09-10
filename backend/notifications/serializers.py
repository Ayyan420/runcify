from rest_framework import serializers

from notifications.models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    project_id = serializers.UUIDField(read_only=True)
    project_name = serializers.CharField(source="project.name", read_only=True)

    class Meta:
        model = Notification
        fields = ["id", "project_id", "project_name", "kind", "severity", "title", "message", "read_at", "created_at"]
        read_only_fields = fields
