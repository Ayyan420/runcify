from rest_framework import serializers

from infrastructure.models import DeploymentRegion, Server


class DeploymentRegionSerializer(serializers.ModelSerializer):
    provider = serializers.CharField(source="provider_account.provider", read_only=True, default="")
    available_capacity = serializers.SerializerMethodField()

    class Meta:
        model = DeploymentRegion
        fields = [
            "code",
            "label",
            "provider",
            "provider_region",
            "monthly_adjustment_cents",
            "available_capacity",
        ]

    def get_available_capacity(self, obj):
        servers = Server.objects.filter(region=obj.code, status="active", is_dedicated=False)
        return {
            "servers": servers.count(),
            "free_ram_mb": sum(server.free_ram_mb() for server in servers),
        }
