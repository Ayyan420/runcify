from rest_framework import serializers

from support.models import Ticket, TicketMessage


class TicketMessageSerializer(serializers.ModelSerializer):
    attachments = serializers.SerializerMethodField()

    def get_attachments(self, obj):
        return [{"id": str(a.id), "name": a.name, "size": a.size, "content_type": a.content_type} for a in obj.attachments.all()]

    class Meta:
        model = TicketMessage
        fields = ["id", "is_staff_reply", "body", "created_at", "attachments"]
        read_only_fields = fields


class TicketSerializer(serializers.ModelSerializer):
    project_name = serializers.CharField(source="project.name", read_only=True, default=None)
    message_count = serializers.SerializerMethodField()

    def get_message_count(self, obj):
        return obj.messages.filter(is_internal=False).count()

    class Meta:
        model = Ticket
        fields = ["id", "subject", "status", "priority", "category", "project", "project_name", "rating", "rating_comment", "message_count", "created_at", "updated_at"]
        read_only_fields = ["id", "status", "rating", "rating_comment", "project_name", "message_count", "created_at", "updated_at"]


class TicketDetailSerializer(TicketSerializer):
    messages = serializers.SerializerMethodField()

    def get_messages(self, obj):
        # Internal staff notes are never part of what a customer can read.
        return TicketMessageSerializer(obj.messages.filter(is_internal=False), many=True, context=self.context).data

    class Meta(TicketSerializer.Meta):
        fields = TicketSerializer.Meta.fields + ["messages"]
        read_only_fields = fields
