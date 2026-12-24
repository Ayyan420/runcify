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


def _why_user_stays(user, actor) -> list[str]:
    """Why this account cannot be deleted. Nothing of value may go with it: projects and payment records stay."""
    from billing.models import CustomInvoice
    from projects.models import Project

    why = []
    if user.pk == actor.pk:
        why.append("You cannot delete your own account.")
    if user.is_staff or user.is_superuser:
        why.append("Staff accounts are changed in the admin panel.")
    projects = Project.objects.filter(workspace__owner=user)
    live = list(projects.filter(deleted_at__isnull=True).values_list("name", flat=True)[:5])
    if live:
        why.append(f"They own projects ({', '.join(live)}). Delete those first.")
    if projects.filter(deleted_at__isnull=False).exists():
        why.append("Deleted projects and their payment records are kept under this account. Turn the account off instead.")
    if CustomInvoice.objects.filter(workspace__owner=user).exists():
        why.append("Invoices were written for this customer and must be kept. Turn the account off instead.")
    return why


class UserDeleteView(_Base):
    """GET says why an account cannot be deleted (empty = it can). POST {email} deletes it: an account that never had a project or an invoice."""

    def get(self, request, user_id):
        from accounts.models import User

        return Response({"blockers": _why_user_stays(get_object_or_404(User, pk=user_id), request.user)})

    def post(self, request, user_id):
        from django.db import transaction
        from django.db.models import ProtectedError

        from accounts.models import User
        from projects.models import ProjectInvitation

        with transaction.atomic():
            user = get_object_or_404(User.objects.select_for_update(), pk=user_id)
            why = _why_user_stays(user, request.user)
            if why:
                return _err("not_allowed", " ".join(why), 409)
            if str(request.data.get("email", "")).strip().lower() != user.email.lower():
                return _err("confirm_required", "Type the e-mail address of the account to confirm.")
            record("operator.user_deleted", user, actor=request.user, email=user.email)
            for invite in ProjectInvitation.objects.filter(invited_by=user).select_related("project__workspace"):  # sent for somebody else's project: they stay valid
                invite.invited_by_id = invite.project.workspace.owner_id
                invite.save(update_fields=["invited_by"])
            try:
                with transaction.atomic():
                    user.owned_workspaces.all().delete()
                    user.delete()
            except ProtectedError:
                transaction.set_rollback(True)
                return _err("not_allowed", "Other records still belong to this account. Turn it off instead.", 409)
        return Response({"deleted": True})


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
