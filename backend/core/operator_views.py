"""GET /api/operator/<section>/ -- staff only. The in-app staff console reads these; changes are made in the admin panel."""
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from core import health, operator


class StaffOnly(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_staff)


class _Base(APIView):
    permission_classes = [StaffOnly]


class OverviewView(_Base):
    def get(self, request):
        checks = health.checks()
        return Response({"numbers": operator.overview(), "health": checks, "needs_attention": sum(1 for c in checks if c["severity"] == "fix")})


class UsersView(_Base):
    def get(self, request):
        return Response({"results": operator.users(request.query_params.get("q", ""))})


class ProjectsView(_Base):
    def get(self, request):
        return Response({"results": operator.projects(request.query_params.get("status", ""), request.query_params.get("q", ""))})


class BillingView(_Base):
    def get(self, request):
        return Response(operator.billing())


class ServersView(_Base):
    def get(self, request):
        return Response({"results": operator.servers()})


class AuditView(_Base):
    def get(self, request):
        return Response({"results": operator.audit(request.query_params.get("q", ""))})
