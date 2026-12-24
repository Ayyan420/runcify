"""Numbers and lists for the staff console and the admin home. Every figure is a real query."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone

ACTIVE_STATES = ("active", "trialing", "past_due", "grace")


def mrr_cents() -> int:
    """Monthly recurring revenue: active paid subscriptions at their plan's monthly price (annual plans divided by 12)."""
    from billing.models import Subscription

    total = Decimal(0)
    for sub in Subscription.objects.filter(status="active").select_related("plan"):
        total += Decimal(sub.plan.price_annual_cents) / 12 if sub.billing_period == "annual" else Decimal(sub.plan.price_monthly_cents)
    return int(total)


def overview() -> dict:
    from accounts.models import User
    from audit.models import AuditEvent
    from billing.models import Invoice, ManualPayment, Subscription
    from environments.models import Environment
    from infrastructure.models import Server
    from projects.models import Project
    from workspaces.models import Workspace

    now = timezone.now()
    projects = Project.objects.alive()
    subs = Subscription.objects.all()
    running = Environment.objects.filter(kind="production", status="running").count()
    prod = Environment.objects.filter(kind="production").exclude(status="deleting").count()
    failed = Environment.objects.filter(kind="production", status="failed").count()
    servers = Server.objects.filter(status="active")
    return {
        "users": {"total": User.objects.count(), "new_week": User.objects.filter(created_at__gte=now - timedelta(days=7)).count(), "staff": User.objects.filter(is_staff=True).count()},
        "projects": {"total": projects.count(), "workspaces": Workspace.objects.count()},
        "running": {"running": running, "total": prod, "failed": failed},
        "mrr_cents": mrr_cents(),
        "paid": subs.filter(status="active").count(),
        "trialing": subs.filter(status="trialing").count(),
        "trial_ending_3d": subs.filter(status="trialing", trial_ends_at__lte=now + timedelta(days=3)).count(),
        "payment_failed": subs.filter(status__in=["past_due", "grace"]).count(),
        "suspended": subs.filter(status="suspended").count(),
        "receipts_to_approve": ManualPayment.objects.filter(status="pending").count(),
        "servers": {"online": servers.count(), "total": Server.objects.count(), "containers": Environment.objects.filter(status="running").count()},
        "deleted_30d": AuditEvent.objects.filter(action="project.deleted", created_at__gte=now - timedelta(days=30)).count(),
        "collected_30d_cents": Invoice.objects.filter(status="paid", created_at__gte=now - timedelta(days=30)).aggregate(t=Sum("amount_cents"))["t"] or 0,
    }


def users(q: str = "", limit: int = 100) -> list[dict]:
    from accounts.models import User

    qs = User.objects.all().order_by("-created_at")
    if q:
        qs = qs.filter(email__icontains=q)
    rows = []
    for u in qs.annotate(n=Count("owned_workspaces__projects", distinct=True))[:limit]:
        ws = u.owned_workspaces.first()
        rows.append({"id": str(u.id), "email": u.email, "workspace": ws.name if ws else "", "projects": u.n, "joined": u.created_at, "last_login": u.last_login, "is_staff": u.is_staff, "is_active": u.is_active})
    return rows


def projects(status: str = "", q: str = "", limit: int = 100) -> list[dict]:
    from projects.models import Project

    qs = Project.objects.alive().select_related("workspace__owner", "subscription__plan").order_by("-created_at")
    if status:
        qs = qs.filter(subscription__status=status)
    if q:
        qs = qs.filter(name__icontains=q)
    out = []
    for p in qs[:limit]:
        sub = getattr(p, "subscription", None)
        prod = p.environments.filter(kind="production").select_related("server").first()
        out.append({"id": str(p.id), "name": p.name, "stack": p.stack, "version": p.stack_version, "edition": p.edition, "owner": p.workspace.owner.email,
                    "status": sub.status if sub else "", "plan": sub.plan.name if sub else "", "price_cents": sub.plan.price_monthly_cents if sub else 0,
                    "server": prod.server.name if prod and prod.server else "", "env_status": prod.status if prod else ""})
    return out


def billing() -> dict:
    from billing.models import Invoice, Subscription

    now = timezone.now()
    recent = Invoice.objects.select_related("subscription__project").order_by("-created_at")[:20]
    return {
        "mrr_cents": mrr_cents(), "arr_cents": mrr_cents() * 12,
        "collected_30d_cents": Invoice.objects.filter(status="paid", created_at__gte=now - timedelta(days=30)).aggregate(t=Sum("amount_cents"))["t"] or 0,
        "by_status": {r["status"]: r["n"] for r in Subscription.objects.values("status").annotate(n=Count("id"))},
        "invoices": [{"id": str(i.id), "project": i.subscription.project.name if i.subscription_id else "", "amount_cents": i.amount_cents, "status": i.status, "created": i.created_at} for i in recent],
    }


def servers() -> list[dict]:
    from environments.models import Environment
    from infrastructure.models import Server

    out = []
    for s in Server.objects.all().order_by("name"):
        total_ram = s.total_ram_mb or 1
        out.append({"id": str(s.id), "name": s.name, "provider": s.provider, "region": s.region, "status": s.status, "ip": s.hostname_or_ip, "dedicated": s.is_dedicated, "draining": s.is_draining,
                    "cpu": float(s.total_cpu), "ram_mb": s.total_ram_mb, "ram_used_pct": round(min(s.allocated_ram_mb() / total_ram, 1) * 100), "disk_gb": s.total_disk_gb,
                    "free_disk_gb": round(s.free_disk_gb(), 1), "cloud": bool(getattr(getattr(s, "provision_request", None), "instance_id", "")), "environments": Environment.objects.filter(server=s).exclude(status__in=["stopped", "deleting"]).count(), "monthly_cost_cents": s.monthly_cost_cents})
    return out


def audit(q: str = "", limit: int = 80) -> list[dict]:
    from audit.models import AuditEvent

    qs = AuditEvent.objects.select_related("actor_user").order_by("-created_at")
    if q:
        qs = qs.filter(action__icontains=q)
    return [{"id": str(e.id), "action": e.action, "actor": e.actor_user.email if e.actor_user_id else "", "target": e.target_type, "when": e.created_at} for e in qs[:limit]]


# ---------------------------------------------------------------- detail views (the "Manage" and "Open" panels)

def project_detail(project) -> dict:
    from audit.models import AuditEvent
    from environments.models import BackupRecord, Deployment

    sub = getattr(project, "subscription", None)
    envs = []
    for e in project.environments.select_related("server").prefetch_related("domains").order_by("kind", "branch"):
        d = e.domains.filter(kind="default_subdomain").first() or e.domains.first()
        last = Deployment.objects.filter(environment=e).order_by("-created_at").first()
        envs.append({
            "id": str(e.id), "kind": e.kind, "branch": e.branch, "status": e.status, "url": d.hostname if d else "", "ram_mb": e.ram_mb_override, "cpu": str(e.cpu_override or ""),
            "server": {"name": e.server.name, "provider": e.server.provider, "region": e.server.region} if e.server_id else None,
            "last_deploy": {"status": last.status, "sha": last.git_commit_sha[:7], "message": last.commit_message, "author": last.commit_author, "created": last.created_at} if last else None,
            "backups": BackupRecord.objects.filter(environment=e).count(),
        })
    plan = sub.plan if sub else None
    gh = getattr(project, "github_installation", None)
    return {
        "id": str(project.id), "name": project.name, "stack": project.stack, "version": project.stack_version, "edition": project.edition, "database": project.database,
        "owner": {"email": project.workspace.owner.email, "workspace": project.workspace.name, "id": str(project.workspace.owner_id)},
        "repo": gh.repo_full_name if gh else "", "backups_open": project.backups_open,
        "subscription": {"status": sub.status, "plan": plan.name, "period": sub.billing_period, "trial_ends_at": sub.trial_ends_at, "current_period_end": sub.current_period_end,
                         "price_cents": plan.price_monthly_cents, "extra_ram_gb": sub.extra_ram_gb, "extra_storage_gb": sub.extra_storage_gb, "extra_staging": sub.extra_staging_count} if sub else None,
        "environments": envs,
        "members": [{"email": m.user.email, "role": m.custom_role.name if m.custom_role_id else m.role, "github": m.github_username} for m in project.members.select_related("user", "custom_role")],
        "activity": [{"action": a.action, "when": a.created_at, "actor": a.actor_user.email if a.actor_user_id else ""} for a in AuditEvent.objects.filter(target_id=project.id).select_related("actor_user").order_by("-created_at")[:25]],
    }


def user_detail(user) -> dict:
    from accounts.models import KnownDevice
    from accounts import twofactor
    from projects.models import ProjectMember
    from support.models import Ticket

    ws = user.owned_workspaces.first()
    owned = list(ws.projects.filter(deleted_at__isnull=True).values("id", "name", "stack")) if ws else []
    member_of = list(ProjectMember.objects.filter(user=user).exclude(project__workspace__owner=user).select_related("project").values("project__id", "project__name", "role"))
    return {
        "id": str(user.id), "email": user.email, "is_staff": user.is_staff, "is_superuser": user.is_superuser, "is_active": user.is_active,
        "joined": user.created_at, "last_login": user.last_login, "email_verified": bool(getattr(user, "email_verified_at", None) or getattr(user, "email_verified", False)),
        "two_factor": bool(twofactor.has_two_factor(user)),
        "workspace": ws.name if ws else "", "projects": [{"id": str(p["id"]), "name": p["name"], "stack": p["stack"]} for p in owned],
        "member_of": [{"id": str(m["project__id"]), "name": m["project__name"], "role": m["role"]} for m in member_of],
        "devices": [{"label": d.label, "first_seen": d.first_seen, "last_seen": d.last_seen} for d in KnownDevice.objects.filter(user=user)[:10]],
        "tickets_open": Ticket.objects.filter(user=user, status="open").count(),
    }


def payments(status: str = "pending", limit: int = 100) -> list[dict]:
    from billing.models import ManualPayment

    qs = ManualPayment.objects.select_related("subscription__project", "submitted_by", "method").order_by("-created_at")
    if status:
        qs = qs.filter(status=status)
    return [{"id": str(p.id), "project": p.subscription.project.name, "by": p.submitted_by.email if p.submitted_by_id else "", "months": p.months, "amount_cents": p.amount_cents,
             "reference": p.reference, "method": p.method.title, "status": p.status, "note": p.reviewer_note, "sent": p.created_at,
             "receipt_url": f"/api/billing/manual/payments/{p.id}/receipt/"} for p in qs[:limit]]
