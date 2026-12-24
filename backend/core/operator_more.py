"""More staff-console features: broadcasts, backup requests, invoices (all customers), infrastructure and the support inbox."""
import csv
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response

from audit.models import record
from core.operator_views import _Base, _err


# ------------------------------------------------------------------ notifications (broadcasts)

def _audience(kind: str, emails: list[str]):
    from accounts.models import User

    users = User.objects.filter(is_active=True)
    if kind == "all":
        return users.filter(is_staff=False)
    if kind == "owners":
        return users.filter(owned_workspaces__projects__isnull=False, is_staff=False).distinct()
    if kind == "staff":
        return users.filter(is_staff=True)
    if kind == "people":
        return users.filter(email__in=[e.strip().lower() for e in emails if e.strip()])
    return users.none()


class NotifyView(_Base):
    """GET the log of what was sent. POST {audience, emails, title, message, level, link, send_email} to send."""

    def get(self, request):
        from notifications.models import Broadcast

        return Response({"results": [{"id": b.id, "title": b.title, "body": b.body, "level": b.level, "audience": b.audience, "people": b.people, "bells": b.bells,
                                      "emailed": b.emailed, "email_failed": b.email_failed, "when": b.created_at, "by": b.created_by.email if b.created_by_id else ""}
                                     for b in Broadcast.objects.select_related("created_by")[:50]]})

    def post(self, request):
        from branding.email_delivery import send_platform_email
        from notifications.models import Broadcast, Notification
        from projects.models import Project, ProjectMember

        d = request.data
        title, message = str(d.get("title", "")).strip(), str(d.get("message", "")).strip()
        level = str(d.get("level", "info"))
        link = str(d.get("link", "")).strip()[:300]
        audience = str(d.get("audience", "all"))
        if not title or len(title) > 200:
            return _err("bad_title", "Give the message a title of up to 200 characters.")
        if level not in ("info", "warning", "critical"):
            return _err("bad_level", "Importance must be info, warning or critical.")
        if link and not (link.startswith("/") or link.startswith("https://")):
            return _err("bad_link", "A link must start with / (a page of this site) or https://.")
        if audience not in dict(__import__("notifications.models", fromlist=["Broadcast"]).Broadcast.AUDIENCES):
            return _err("bad_audience", "Choose who it is for.")
        emails = d.get("emails") or []
        if isinstance(emails, str):
            emails = [e for e in emails.replace(";", ",").replace("\n", ",").split(",")]
        users = list(_audience(audience, emails))
        if not users:
            return _err("nobody", "Nobody matches that audience.", 409)
        body = message + (f"\n\n{link}" if link else "")
        # bell: one notification per project the people own or belong to (notifications belong to projects)
        project_ids = set(Project.objects.alive().filter(workspace__owner__in=users).values_list("id", flat=True)) | set(ProjectMember.objects.filter(user__in=users).values_list("project_id", flat=True))
        with transaction.atomic():
            Notification.objects.bulk_create([Notification(project_id=pid, kind="operator_message", severity=level, title=title, message=body) for pid in project_ids])
        emailed = failed = 0
        if d.get("send_email"):
            for u in users:
                try:
                    send_platform_email(u.email, title, body or title)
                    emailed += 1
                except Exception:  # noqa: BLE001
                    failed += 1
        b = Broadcast.objects.create(title=title, body=message, level=level, link=link, audience=audience, send_email=bool(d.get("send_email")), people=len(users), bells=len(project_ids), emailed=emailed, email_failed=failed, created_by=request.user)
        record("operator.broadcast", b.created_by or request.user, actor=request.user, title=title, audience=audience, people=len(users))
        return Response({"people": len(users), "bells": len(project_ids), "emailed": emailed, "email_failed": failed, "sent_to_projects": len(project_ids)})


# ------------------------------------------------------------------ backup requests

class BackupRequestsView(_Base):
    def get(self, request):
        from environments.models import BackupAccessRequest

        status = request.query_params.get("status", "pending")
        qs = BackupAccessRequest.objects.select_related("project", "requested_by", "handled_by").order_by("-created_at")
        if status:
            qs = qs.filter(status=status)
        return Response({"results": [{"id": str(r.id), "project": r.project.name, "project_id": str(r.project_id), "by": r.requested_by.email, "message": r.message, "status": r.status, "reply": r.reply,
                                      "when": r.created_at, "handled_by": r.handled_by.email if r.handled_by_id else ""} for r in qs[:100]]})


class BackupRequestReplyView(_Base):
    """POST {action: grant|decline, reply}: grant gives the person every backup of the project for 30 days. They are told by bell and e-mail."""

    def post(self, request, request_id):
        from environments.admin import _tell_requester
        from environments.models import BackupAccessRequest, BackupGrant

        req = get_object_or_404(BackupAccessRequest.objects.select_related("project", "requested_by"), pk=request_id)
        action, reply = str(request.data.get("action", "")), str(request.data.get("reply", "")).strip()
        if req.status != "pending":
            return _err("done", f"This request is already {req.status}.", 409)
        if action == "grant":
            BackupGrant.objects.filter(project=req.project, user=req.requested_by, backup__isnull=True, revoked=False).update(revoked=True)
            BackupGrant.objects.create(project=req.project, user=req.requested_by, granted_by=request.user, note="Request answered", expires_at=timezone.now() + timedelta(days=30))
            req.status, req.reply = "granted", reply or "You now have access to all backups of this project for 30 days."
        elif action == "decline":
            if not reply:
                return _err("need_reply", "Say why, so the customer understands.")
            req.status, req.reply = "declined", reply
        else:
            return _err("bad_action", "Use grant or decline.")
        req.handled_by, req.handled_at = request.user, timezone.now()
        req.save()
        _tell_requester(req)
        record(f"operator.backup_request_{req.status}", req.project, actor=request.user)
        return Response({"status": req.status})


# ------------------------------------------------------------------ invoices (every customer)

def _days(request) -> int:
    value = str(request.query_params.get("days") or "0")
    return min(int(value), 36500) if value.isdecimal() else 0


def _cell(value) -> str:
    """A spreadsheet runs a cell that starts like a formula, and customers choose their own project names."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _invoice_rows(status="", q="", days=0):
    from billing.models import CustomInvoice, Invoice

    now = timezone.now()
    since = now - timedelta(days=days) if days else None
    rows = []
    for i in Invoice.objects.select_related("subscription__project__workspace__owner", "subscription__plan").order_by("-created_at")[:500]:
        p = i.subscription.project if i.subscription_id else None
        rows.append({"id": str(i.id), "kind": "subscription", "number": i.provider_invoice_id or str(i.id)[:8], "customer": p.workspace.owner.email if p else "", "for": (f"{i.subscription.plan.name} · {p.name}" if p else ""),
                     "amount_cents": i.amount_cents, "status": i.status, "date": i.created_at, "paid_with": "bank transfer" if (i.provider_invoice_id or "").startswith("manual:") else "card"})
    for c in CustomInvoice.objects.select_related("workspace__owner").order_by("-created_at")[:500]:
        rows.append({"id": str(c.id), "kind": "custom", "number": c.number, "customer": c.workspace.owner.email, "for": c.title, "amount_cents": c.amount_cents, "status": c.status, "date": c.created_at, "paid_with": ""})
    if status:
        rows = [r for r in rows if r["status"] == status]
    if q:
        rows = [r for r in rows if q.lower() in f"{r['customer']} {r['for']} {r['number']}".lower()]
    if since:
        rows = [r for r in rows if r["date"] >= since]
    return sorted(rows, key=lambda r: r["date"], reverse=True)


class InvoicesView(_Base):
    """GET every invoice (card, bank transfer and the ones staff wrote). POST creates and sends one staff-written invoice."""

    def get(self, request):
        rows = _invoice_rows(request.query_params.get("status", ""), request.query_params.get("q", ""), _days(request))
        return Response({"results": rows, "paid_cents": sum(r["amount_cents"] for r in rows if r["status"] == "paid")})

    def post(self, request):
        from accounts.models import User
        from billing import custom_invoices
        from billing.models import CustomInvoice, CustomInvoiceLine

        d = request.data
        customer = User.objects.filter(email__iexact=str(d.get("customer", "")).strip()).first()
        ws = customer.owned_workspaces.first() if customer else None
        if not ws:
            return _err("no_customer", "No customer with that email owns a workspace.")
        title = str(d.get("title", "")).strip()
        lines = d.get("lines") or []
        if not title or not lines:
            return _err("incomplete", "Give the invoice a title and at least one line.")
        try:
            parsed = [(str(ln.get("description", "")).strip()[:200], Decimal(str(ln.get("quantity", 1))), Decimal(str(ln.get("unit_price", 0)))) for ln in lines]
        except (InvalidOperation, AttributeError):
            return _err("bad_line", "A line has a number that is not a number.")
        if any(not t or q <= 0 or p < 0 for t, q, p in parsed):
            return _err("bad_line", "Every line needs a description, a quantity above 0 and a price.")
        with transaction.atomic():
            inv = CustomInvoice.objects.create(workspace=ws, title=title[:140], note=str(d.get("note", ""))[:2000], due_date=d.get("due_date") or None, send_to_customer=bool(d.get("send", True)))
            for t, q, p in parsed:
                CustomInvoiceLine.objects.create(invoice=inv, description=t, quantity=q, unit_price=p)
            try:
                custom_invoices.issue_if_new(inv, request.user)
            except ValueError as exc:
                transaction.set_rollback(True)
                return _err("bad_total", str(exc))
        record("operator.invoice_created", ws, actor=request.user, number=inv.number)
        inv.refresh_from_db()
        return Response({"number": inv.number, "amount_cents": inv.amount_cents, "sent": bool(inv.sent_at)}, status=201)


class InvoicesCsvView(_Base):
    def get(self, request):
        rows = _invoice_rows(request.query_params.get("status", ""), request.query_params.get("q", ""), _days(request))
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = 'attachment; filename="invoices.csv"'
        w = csv.writer(resp)
        w.writerow(["number", "date", "customer", "for", "paid with", "amount", "status"])
        for r in rows:
            w.writerow([_cell(r["number"]), r["date"].date().isoformat(), _cell(r["customer"]), _cell(r["for"]), r["paid_with"], f"{r['amount_cents'] / 100:.2f}", r["status"]])
        return resp


# ------------------------------------------------------------------ infrastructure

class InfrastructureView(_Base):
    """Regions with who serves them and what runs there, cloud accounts, DNS, and per-server usage over time from the recorded samples."""

    RANGES = {"1h": 1, "6h": 6, "24h": 24, "3d": 72, "7d": 168}

    def get(self, request):
        from environments.models import Environment, MetricSample
        from infrastructure.models import BackupStorage, CloudProviderAccount, DeploymentRegion, DnsProvider, Server, ServerSample

        hours = self.RANGES.get(request.query_params.get("range", "24h"), 24)
        since = timezone.now() - timedelta(hours=hours)
        regions = []
        for r in DeploymentRegion.objects.select_related("provider_account").order_by("sort_order", "label"):
            servers = Server.objects.filter(region=r.code, status="active")
            regions.append({"code": r.code, "label": r.label, "active": r.is_active, "provider": r.provider_account.name if r.provider_account_id else "", "provider_region": r.provider_region,
                            "servers": servers.count(), "environments": Environment.objects.filter(server__in=servers).exclude(status__in=["stopped", "deleting"]).count(), "adjustment_cents": r.monthly_adjustment_cents,
                            "problem": "" if (r.provider_account_id and r.is_active) else ("Switched off: customers cannot pick it." if not r.is_active else "No cloud provider is set for this region.")})
        series = []
        for s in Server.objects.filter(status="active").order_by("name"):
            samples = list(MetricSample.objects.filter(environment__server=s, created_at__gte=since).order_by("created_at").values_list("created_at", "cpu_percent", "ram_used_mb"))
            # bucket into at most 48 points, summing apps that were sampled in the same bucket
            span = max((hours * 3600) // 48, 60)
            buckets = {}
            for ts, cpu, ram in samples:
                k = int(ts.timestamp() // span)
                b = buckets.setdefault(k, {"t": ts, "cpu": 0.0, "ram": 0, "n": 0})
                b["cpu"] += cpu
                b["ram"] += ram
                b["n"] += 1
            series.append({"id": str(s.id), "name": s.name, "cpus": float(s.total_cpu), "ram_mb": s.total_ram_mb, "points": [{"t": b["t"], "cpu": round(b["cpu"], 1), "ram_mb": b["ram"]} for _, b in sorted(buckets.items())]})
        load = {}
        for s in Server.objects.filter(status="active"):
            rows = list(ServerSample.objects.filter(server=s, created_at__gte=since).order_by("created_at").values_list("created_at", "cpu_percent", "ram_percent", "disk_percent"))
            step = max(len(rows) // 48, 1)
            load[str(s.id)] = [{"t": t, "cpu": c, "ram": r, "disk": d} for t, c, r, d in rows[::step]] + ([{"t": rows[-1][0], "cpu": rows[-1][1], "ram": rows[-1][2], "disk": rows[-1][3]}] if rows and (len(rows) - 1) % step else [])
        for item in series:
            item["load"] = load.get(item["id"], [])
        dns = DnsProvider.objects.first()
        return Response({
            "storages": [{"name": b.name, "kind": b.get_kind_display(), "active": b.is_active, "last_ok_at": b.last_ok_at, "last_error": b.last_error, "copies": b.copies.filter(copied_at__isnull=False).count()} for b in BackupStorage.objects.all()],
            "regions": regions, "series": series, "range": request.query_params.get("range", "24h"),
            "cloud_accounts": [{"name": a.name, "provider": a.get_provider_display(), "active": a.is_active, "has_token": bool(a.credential_secret_ref)} for a in CloudProviderAccount.objects.all()],
            "dns": {"provider": dns.get_provider_display(), "zone": dns.zone, "enabled": dns.enabled, "last_ok_at": dns.last_ok_at, "last_error": dns.last_error} if dns else None,
        })


# ------------------------------------------------------------------ support inbox

class TicketsView(_Base):
    def get(self, request):
        from support.models import Ticket

        status = request.query_params.get("status", "open")
        qs = Ticket.objects.select_related("user", "project").order_by("-updated_at")
        if status:
            qs = qs.filter(status=status)
        return Response({"results": [{"id": str(t.id), "subject": t.subject, "customer": t.user.email, "project": t.project.name if t.project_id else "", "status": t.status, "priority": t.priority,
                                      "rating": t.rating, "updated": t.updated_at, "messages": t.messages.count(),
                                      "assigned_to": t.assigned_to.email if t.assigned_to_id else ""} for t in qs.select_related("assigned_to")[:100]]})


class TicketDetailView(_Base):
    def get(self, request, ticket_id):
        from support.models import Ticket

        t = get_object_or_404(Ticket.objects.select_related("user", "project", "assigned_to"), pk=ticket_id)
        return Response({"id": str(t.id), "subject": t.subject, "customer": t.user.email, "project": t.project.name if t.project_id else "", "status": t.status, "priority": t.priority, "rating": t.rating, "rating_comment": t.rating_comment,
                         "assigned_to": t.assigned_to.email if t.assigned_to_id else "",
                         "messages": [{"from_staff": m.is_staff_reply, "internal": m.is_internal, "who": m.author.email if m.author_id else "", "body": m.body, "when": m.created_at} for m in t.messages.select_related("author")]})


class TicketReplyView(_Base):
    """POST {body, close}: answer a ticket. The customer is told by e-mail and bell."""

    def post(self, request, ticket_id):
        from branding.email_delivery import send_platform_email
        from branding.models import BrandConfig
        from django.conf import settings
        from support.models import Ticket, TicketMessage

        t = get_object_or_404(Ticket.objects.select_related("user"), pk=ticket_id)
        body = str(request.data.get("body", "")).strip()
        if not body or len(body) > 10000:
            return _err("bad_body", "Write a reply of up to 10,000 characters.")
        if request.data.get("internal"):
            # A note for the team: saved, never e-mailed, does not change the status.
            TicketMessage.objects.create(ticket=t, author=request.user, is_staff_reply=True, is_internal=True, body=body)
            record("operator.ticket_noted", t, actor=request.user)
            return Response({"status": t.status})
        TicketMessage.objects.create(ticket=t, author=request.user, is_staff_reply=True, body=body)
        t.status = "closed" if request.data.get("close") else "answered"
        t.save(update_fields=["status", "updated_at"])
        try:
            brand = BrandConfig.objects.first()
            send_platform_email(t.user.email, f"Re: {t.subject}", f"{body}\n\nSee the ticket and reply: {settings.FRONTEND_URL.rstrip('/')}/support", )
        except Exception:  # noqa: BLE001  (the reply is saved even if the e-mail fails)
            pass
        record("operator.ticket_replied", t, actor=request.user)
        return Response({"status": t.status})


class TicketAssignView(_Base):
    """POST {assigned_to}: an e-mail of a staff member, "me", or "" to unassign."""

    def post(self, request, ticket_id):
        from accounts.models import User
        from support.models import Ticket

        t = get_object_or_404(Ticket, pk=ticket_id)
        who = str(request.data.get("assigned_to", "")).strip()
        if not who:
            t.assigned_to = None
        elif who == "me":
            t.assigned_to = request.user
        else:
            user = User.objects.filter(email__iexact=who, is_staff=True, is_active=True).first()
            if not user:
                return _err("not_staff", "That person is not an active staff member.")
            t.assigned_to = user
        t.save(update_fields=["assigned_to", "updated_at"])
        record("operator.ticket_assigned", t, actor=request.user, to=t.assigned_to.email if t.assigned_to_id else "")
        return Response({"assigned_to": t.assigned_to.email if t.assigned_to_id else ""})


class TestEmailView(_Base):
    """POST: send a test message to the signed-in staff member and show the real error if sending fails."""

    def post(self, request):
        from branding.email_delivery import send_platform_email

        try:
            sent = send_platform_email(request.user.email, "Test message from your platform", "If you can read this, outgoing e-mail works.")
        except Exception as exc:  # noqa: BLE001
            return _err("send_failed", f"Sending failed: {str(exc)[:300]}", 502)
        if not sent:
            return Response({"sent": False, "message": "No e-mail provider is set up, so the message was only printed in the server log. Set it up under Email configuration."})
        return Response({"sent": True, "message": f"A test message is on its way to {request.user.email}."})


class ProjectVersionOverrideView(_Base):
    """POST {stack_version}: move a project to another version of its own stack (not Odoo: a database cannot just change major version)."""

    def post(self, request, project_id):
        from branding.models import StackConfig
        from projects.models import Project

        project = get_object_or_404(Project.objects.alive(), pk=project_id)
        if project.stack == "odoo":
            return _err("odoo", "An Odoo database cannot simply change major version. Use a migration request.", 409)
        version = str(request.data.get("stack_version", "")).strip()
        cfg = StackConfig.objects.filter(stack=project.stack).first()
        if not version or (cfg and cfg.versions and version not in cfg.versions):
            return _err("bad_version", "Choose one of the versions offered for this stack.")
        old, project.stack_version = project.stack_version, version
        project.save(update_fields=["stack_version"])
        record("operator.version_changed", project, actor=request.user, old=old, new=version)
        return Response({"version": version, "previous": old, "message": "Saved. It applies from the next deploy."})


STAFF_DELETE_PURPOSE = "staff_project_delete"


class ProjectDeleteRequestView(_Base):
    """POST: step 1 of deleting a customer's project. A code is e-mailed to the STAFF member asking, not to the customer."""

    def post(self, request, project_id):
        from branding.email_delivery import send_platform_email
        from core.otp import generate_otp
        from projects.models import Project

        if not request.user.is_superuser:
            return _err("forbidden", "Only a superuser can delete a customer's project.", 403)
        project = get_object_or_404(Project.objects.alive(), pk=project_id)
        code = generate_otp(STAFF_DELETE_PURPOSE, f"{project.id}:{request.user.id}")
        send_platform_email(request.user.email, f"Code to delete {project.name}",
                            f"You asked to permanently delete the customer project '{project.name}'.\n\nCode: {code}\n\nIt expires in 10 minutes.")
        record("operator.project_delete_requested", project, actor=request.user)
        return Response({"sent": True})


class ProjectDeleteView(_Base):
    """POST {project_name, code, reason}: step 2 and 3. The exact name, the e-mailed code and a written reason are all required."""

    def post(self, request, project_id):
        from branding.email_delivery import send_platform_email
        from core.otp import verify_otp
        from projects.models import Project
        from projects.views import delete_project

        if not request.user.is_superuser:
            return _err("forbidden", "Only a superuser can delete a customer's project.", 403)
        project = get_object_or_404(Project.objects.alive().select_related("workspace__owner"), pk=project_id)
        reason = str(request.data.get("reason", "")).strip()
        if len(reason) < 5:
            return _err("reason_required", "Write why this project is being deleted (at least 5 characters).")
        if str(request.data.get("project_name", "")).strip() != project.name.strip():
            return _err("name_mismatch", "Type the project's exact name to confirm.")
        if not verify_otp(STAFF_DELETE_PURPOSE, f"{project.id}:{request.user.id}", str(request.data.get("code", "")).strip()):
            return _err("invalid_code", "That code is invalid or has expired. Request a new one.")
        owner_email, name = project.workspace.owner.email, project.name
        delete_project(project, request.user, by_staff=True, reason=reason[:300])
        try:
            send_platform_email(owner_email, f"Your project {name} was deleted",
                                f"A member of our staff deleted the project '{name}'.\n\nReason given: {reason}\n\nIf you did not expect this, contact support.")
        except Exception:  # noqa: BLE001  (the project is gone either way)
            pass
        return Response({"deleted": True})


class ServerPowerView(_Base):
    """POST {on, force}: switch a cloud server on or off at the provider. Superusers only, and recorded."""

    def post(self, request, server_id):
        from infrastructure import cloud
        from infrastructure.models import Server
        from infrastructure.tasks import after_power_on

        if not request.user.is_superuser:
            return _err("forbidden", "Only a superuser can switch servers on and off.", 403)
        server = get_object_or_404(Server, pk=server_id)
        on = bool(request.data.get("on"))
        try:
            cloud.power(server, on, force=bool(request.data.get("force")))
        except cloud.ProvisioningError as exc:
            return _err("power_failed", str(exc), 409)
        if on:
            after_power_on.apply_async(args=[str(server.pk)], countdown=60)
        record("operator.server_power", server, actor=request.user, on=on, forced=bool(request.data.get("force")))
        return Response({"status": server.status})


class ServerActionView(_Base):
    """POST /servers/<id>/<drain|resume|clean|check>/: stop or allow new projects here, free disk space, or read its load now. Superusers only, and recorded."""

    def post(self, request, server_id, action):
        from infrastructure.models import Server
        from infrastructure.tasks import clean_server

        if not request.user.is_superuser:
            return _err("forbidden", "Only a superuser can change servers.", 403)
        server = get_object_or_404(Server, pk=server_id)
        if action in ("drain", "resume"):
            server.is_draining = action == "drain"
            server.save(update_fields=["is_draining"])
            message = "New projects go to other servers. What runs here stays." if server.is_draining else "New projects can come here again."
        elif action == "clean":
            clean_server.delay(str(server.pk))
            message = "Old images and build cache are being removed. The result is in the audit log."
        else:
            return _err("bad_action", "Use drain, resume or clean.")
        record(f"operator.server_{action}", server, actor=request.user)
        return Response({"draining": server.is_draining, "message": message})


class ServerRegionView(_Base):
    """POST {region}: which region customers see this server in."""

    def post(self, request, server_id):
        from infrastructure.models import DeploymentRegion, Server

        if not request.user.is_superuser:
            return _err("forbidden", "Only a superuser can change servers.", 403)
        server, code = get_object_or_404(Server, pk=server_id), str(request.data.get("region", "")).strip()
        if not DeploymentRegion.objects.filter(code=code).exists():
            return _err("bad_region", "Choose one of your regions.")
        old, server.region = server.region, code
        server.save(update_fields=["region"])
        record("operator.server_region", server, actor=request.user, old=old, new=code)
        return Response({"region": code})


class DnsView(_Base):
    """GET the records this platform made. POST {action: test|sync}."""

    def get(self, request):
        from environments.models import Environment
        from infrastructure.models import ManagedDnsRecord

        rows = list(ManagedDnsRecord.objects.order_by("fqdn")[:500])
        known = {str(e.pk): e.project.name for e in Environment.objects.filter(pk__in=[r.environment_id for r in rows if r.environment_id]).select_related("project")}
        return Response({"results": [{"name": r.fqdn, "ip": r.content, "project": known.get(str(r.environment_id), "")} for r in rows]})

    def post(self, request):
        from infrastructure import dns
        from infrastructure.tasks import sync_all_dns

        d = dns.config()
        if not d:
            return _err("dns_off", "No DNS provider is switched on. Set one under Admin, DNS provider.", 409)
        action = request.data.get("action")
        if action == "test":
            try:
                count = dns.check(d)
            except dns.DnsError as exc:
                return _err("dns_failed", str(exc), 502)
            return Response({"message": f"It works: {d.zone} has {count} address records."})
        if action == "sync":
            sync_all_dns.delay()
            record("operator.dns_sync", d, actor=request.user)
            return Response({"message": "Every project address is being compared with its server."})
        return _err("bad_action", "Use test or sync.")


class EnvironmentSizeView(_Base):
    """POST {ram_mb, cpu}: give one environment its own size. Empty values go back to the plan's. It applies from the next deploy."""

    def post(self, request, project_id, env_id):
        from environments.models import Environment

        if not request.user.is_superuser:
            return _err("forbidden", "Only a superuser can change sizes.", 403)
        env = get_object_or_404(Environment.objects.select_related("server"), pk=env_id, project_id=project_id)
        try:
            ram = int(request.data.get("ram_mb") or 0) or None
            cpu = Decimal(str(request.data.get("cpu") or 0)) or None
        except (ValueError, InvalidOperation):
            return _err("bad_size", "Memory is a whole number of MB, CPU a number such as 0.5 or 2.")
        if (ram and not 128 <= ram <= 1048576) or (cpu and not (cpu.is_finite() and Decimal("0.1") <= cpu <= 64)):
            return _err("bad_size", "Memory: 128 MB or more. CPU: 0.1 to 64.")
        if env.server_id and ram and ram > env.server.total_ram_mb:
            return _err("too_big", f"{env.server.name} has {env.server.total_ram_mb} MB in total.", 409)
        env.ram_mb_override, env.cpu_override = ram, cpu.quantize(Decimal("0.01")) if cpu else None
        env.save(update_fields=["ram_mb_override", "cpu_override"])
        record("operator.environment_size", env, actor=request.user, ram_mb=ram, cpu=str(cpu or ""))
        return Response({"ram_mb": ram, "cpu": str(env.cpu_override or ""), "message": "Saved. Redeploy it to apply."})


class PlatformLogsView(_Base):
    """GET ?process=&level=&q=: the platform's own newest log lines. Superusers only."""

    def get(self, request):
        from core import platform_logs

        if not request.user.is_superuser:
            return _err("forbidden", "Only a superuser can read the platform's logs.", 403)
        g = request.query_params
        try:
            return Response({"results": platform_logs.read(g.get("process", ""), g.get("level", ""), g.get("q", "")[:100])})
        except Exception as exc:  # noqa: BLE001
            return _err("logs_unavailable", f"The log store did not answer ({type(exc).__name__}).", 503)


class ContactMessagesView(_Base):
    """GET messages from the website form. POST /<id>/ {body} answers by e-mail, {handled: true} only files it."""

    def get(self, request):
        from branding.models import ContactMessage

        rows = ContactMessage.objects.all()
        if request.query_params.get("status", "open") == "open":
            rows = rows.filter(handled_at__isnull=True)
        return Response({"results": [{"id": str(m.id), "name": m.name, "email": m.email, "message": m.message, "when": m.created_at, "handled_at": m.handled_at} for m in rows[:100]]})

    def post(self, request, message_id):
        from branding.email_delivery import send_platform_email
        from branding.models import ContactMessage

        message = get_object_or_404(ContactMessage, pk=message_id)
        body = str(request.data.get("body", "")).strip()
        if not body and not request.data.get("handled"):
            return _err("bad_body", "Write an answer.")
        if len(body) > 10000:
            return _err("bad_body", "Write up to 10,000 characters.")
        if body:
            quoted = "\n".join(f"> {line}" for line in message.message.splitlines())
            try:
                sent = send_platform_email(message.email, "Re: your message", f"{body}\n\nYou wrote:\n{quoted}")
            except Exception as exc:  # noqa: BLE001
                return _err("send_failed", f"The e-mail could not be sent: {str(exc)[:200]}", 502)
            if not sent:
                return _err("no_email", "No e-mail provider is set up, so nothing was sent.", 409)
        message.handled_at = timezone.now()
        message.save(update_fields=["handled_at"])
        record("operator.contact_answered" if body else "operator.contact_filed", message, actor=request.user)
        return Response({"handled_at": message.handled_at})
