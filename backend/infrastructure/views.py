from rest_framework import generics, permissions

from infrastructure.models import DeploymentRegion
from infrastructure.serializers import DeploymentRegionSerializer


class DeploymentRegionListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = DeploymentRegionSerializer

    def get_queryset(self):
        return DeploymentRegion.objects.filter(is_active=True).select_related("provider_account")
