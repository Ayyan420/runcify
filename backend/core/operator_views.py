"""GET /api/operator/<section>/ -- staff only. The in-app staff console reads these; changes are made in the admin panel."""
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from datetime import timedelta

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit.models import record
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


def _err(code, message, status=400):
    return Response({"error": {"code": code, "message": message}}, status=status)


class ProjectDetailView(_Base):
    def get(self, request, project_id):
        from projects.models import Project

        project = get_object_or_404(Project.objects.alive().select_related("workspace__owner", "subscription__plan"), pk=project_id)
        return Response(operator.project_detail(project))


class ProjectEnvActionView(_Base):
    """POST {action: start|stop|redeploy} on one environment of a project. Always recorded in the audit log."""

    def post(self, request, project_id, env_id, action):
        from deployment_engine.adapter import get_engine
        from environments.models import Deployment, Environment
        from environments.tasks import trigger_deployment

        env = get_object_or_404(Environment.objects.select_related("project"), pk=env_id, project_id=project_id)
        if action == "stop":
            if env.status not in ("running", "sleeping"):
                return _err("not_running", f"This environment is {env.status}.", 409)
            get_engine().stop(env)
            Environment.objects.filter(pk=env.pk).update(status="stopped")
        elif action == "start":
            if env.status == "sleeping":
                from environments.waker import wake

                wake(env, actor=request.user)
            elif env.status == "stopped":
                last = Deployment.objects.filter(environment=env).order_by("-created_at").first()
                if not last:
                    return _err("never_deployed", "It was never deployed, so there is nothing to start.", 409)
                trigger_deployment(env, last.git_commit_sha, "manual", commit_message="Started by staff")
            else:
                return _err("already_on", f"This environment is {env.status}.", 409)
        elif action == "redeploy":
            last = Deployment.objects.filter(environment=env).order_by("-created_at").first()
            if not last:
                return _err("never_deployed", "It was never deployed.", 409)
            trigger_deployment(env, last.git_commit_sha, "manual", commit_message="Redeployed by staff")
        else:
            return _err("bad_action", "Use start, stop or redeploy.")
        record(f"operator.environment_{action}", env, actor=request.user)
        env.refresh_from_db()
        return Response({"status": env.status})


class ProjectTrialView(_Base):
    """POST {days} extends a trial (or restarts the clock for an expired one) by 1 to 60 days."""

    def post(self, request, project_id):
        from billing.models import Subscription

        sub = get_object_or_404(Subscription.objects.select_related("project"), project_id=project_id)
        try:
            days = int(request.data.get("days", 0))
        except (TypeError, ValueError):
            days = 0
        if not 1 <= days <= 60:
            return _err("bad_days", "Give a number of days from 1 to 60.")
        base = max(sub.trial_ends_at or timezone.now(), timezone.now())
        sub.trial_ends_at = base + timedelta(days=days)
        sub.status = "trialing" if sub.status in ("trialing", "expired") else sub.status
        sub.save(update_fields=["trial_ends_at", "status"])
        record("operator.trial_extended", sub.project, actor=request.user, days=days)
        return Response({"trial_ends_at": sub.trial_ends_at, "status": sub.status})


def _impersonation_url(user, actor):
    from accounts.impersonation import create_impersonation_code

    code = create_impersonation_code(user.pk)
    record("operator.impersonation_started", user, actor=actor)
    return {"url": f"{settings.FRONTEND_URL.rstrip('/')}/impersonate/{code}"}


class ProjectImpersonateView(_Base):
    """POST: a one-time link that signs the staff member in as the project's owner (recorded in the audit log)."""

    def post(self, request, project_id):
        from projects.models import Project

        project = get_object_or_404(Project.objects.alive().select_related("workspace__owner"), pk=project_id)
        owner = project.workspace.owner
        if owner.is_staff or owner.is_superuser:
            return _err("staff_owner", "The owner is staff. Sign in as them in the admin panel if you really need to.", 409)
        return Response(_impersonation_url(owner, request.user))


class UserDetailView(_Base):
    def get(self, request, user_id):
        from accounts.models import User

        return Response(operator.user_detail(get_object_or_404(User, pk=user_id)))


class UserImpersonateView(_Base):
    def post(self, request, user_id):
        from accounts.models import User

        user = get_object_or_404(User, pk=user_id)
        if user.is_staff or user.is_superuser:
            return _err("staff_user", "That account is staff. Sign in as them in the admin panel if you really need to.", 409)
        return Response(_impersonation_url(user, request.user))


class UserActiveView(_Base):
    """POST {active: true|false} -- turn an account on or off. Never yourself, never a superuser."""

    def post(self, request, user_id):
        from accounts.models import User

        user = get_object_or_404(User, pk=user_id)
        if user.pk == request.user.pk or user.is_superuser:
            return _err("not_allowed", "You cannot turn off yourself or a superuser here.", 409)
        user.is_active = bool(request.data.get("active"))
        user.save(update_fields=["is_active"])
        record("operator.user_active" if user.is_active else "operator.user_deactivated", user, actor=request.user)
        return Response({"is_active": user.is_active})


class PaymentsView(_Base):
    def get(self, request):
        return Response({"results": operator.payments(request.query_params.get("status", "pending"))})


class PaymentActionView(_Base):
    """POST approve, or reject with {note}. Same rules as the admin panel (billing/manual.py)."""

    def post(self, request, payment_id, action):
        from django.db import transaction

        from billing import manual
        from billing.models import ManualPayment

        payment = get_object_or_404(ManualPayment, pk=payment_id)
        try:
            with transaction.atomic():
                if action == "approve":
                    manual.approve(payment, request.user)
                elif action == "reject":
                    manual.reject(payment, request.user, str(request.data.get("note", "")))
                else:
                    return _err("bad_action", "Use approve or reject.")
        except manual.ManualPaymentError as exc:
            return _err("not_allowed", str(exc), 409)
        payment.refresh_from_db()
        return Response({"status": payment.status})
