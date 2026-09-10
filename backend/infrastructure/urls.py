from django.urls import path

from infrastructure.views import DeploymentRegionListView

urlpatterns = [
    path("regions/", DeploymentRegionListView.as_view(), name="deployment-region-list"),
]
