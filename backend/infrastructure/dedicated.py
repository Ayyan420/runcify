"""
A plan with its own server buys that server by itself, after the customer paid (docs/dev/22-cloud-provisioning.md).

This spends the operator's money, so:
* it is off until Platform configuration, "Buy dedicated servers automatically" is ticked, and there is a limit on how many;
* only a paid, active subscription on a plan that costs something leads to a purchase, never a trial;
* one project never gets a second server while it has one, or while one is being made;
* staff hear about every purchase, failure and removal; after three failures nothing more is tried for that project.
"""
import logging
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from audit.models import record
from branding.alerts import alert_operator
from infrastructure.models import DeploymentRegion, Server, ServerProvisionRequest

logger = logging.getLogger(__name__)
OPEN = ("queued", "creating", "booting", "installing")
MAX_TRIES = 3
SYSTEM_MB = 768  # what Ubuntu, Docker and the web proxy need for themselves


def _config():
    from branding.models import PlatformConfig

    return PlatformConfig.objects.first()


def switched_on() -> bool:
    from django.conf import settings

    config = _config()
    return bool(settings.ALLOW_CLOUD_PROVISIONING and config and config.auto_buy_dedicated_servers)


def tell_staff(key: str, subject: str, body: str) -> None:
    """The same problem is reported once a day, not every hour."""
    if cache.add(f"dedicated:{key}", 1, timeout=24 * 3600):
        try:
            alert_operator(subject, body)
        except Exception:
            logger.exception("Could not e-mail staff: %s", subject)


def bought() -> int:
    return ServerProvisionRequest.objects.filter(project__isnull=False).exclude(status__in=["failed", "destroyed"]).count()


def needed_ram_mb(plan) -> int:
    return plan.production_ram_mb + plan.included_staging_count * plan.staging_ram_mb + SYSTEM_MB


def why_not(plan, region) -> str:
    """Why this plan cannot get a server in this region by itself. Empty = it can."""
    from billing.serializers import costs_money
    from infrastructure import cloud

    if not costs_money(plan):
        return "the plan is free"
    if plan.regions.exists() and not plan.regions.filter(pk=region.pk).exists():
        return "the plan is not sold there"
    account = region.provider_account
    if not account or not account.is_active or account.provider not in cloud.CLIENTS:
        return "the region has no active cloud account"
    if not region.provider_region:
        return "the region has no provider region"
    if not plan.server_sizes.filter(provider=account.provider).exists():
        return f"the plan has no server size for {account.get_provider_display()}"
    try:
        cloud.token_for(account)
    except cloud.ProvisioningError as exc:
        return str(exc)
    return ""


def sellable_region(plan, code: str | None = None):
    """The region where a server for this plan can be bought right now, or None."""
    if not plan.requires_dedicated_server or not switched_on():
        return None
    limit = _config().max_auto_servers
    if bought() >= limit:
        tell_staff("limit", "No more servers are bought automatically", f"The limit of {limit} is reached, so nobody can start on '{plan.name}'. Raise it in Platform configuration, Dedicated servers.")
        return None
    regions = DeploymentRegion.objects.filter(is_active=True).select_related("provider_account")
    if code:
        regions = regions.filter(code=code)
    return next((r for r in regions if not why_not(plan, r)), None)


def trial_allowed(plan) -> bool:
    """A server is only bought for somebody who paid."""
    return plan.allow_trial and not (plan.requires_dedicated_server and switched_on())


def server_for(workspace, project=None):
    """The dedicated server of this project: the one bought for it, the one it already uses, else one staff added for this customer."""
    servers = Server.objects.filter(is_dedicated=True, dedicated_to_workspace=workspace, status="active")
    if project:
        own = servers.filter(provision_request__project=project).first() or servers.filter(environments__project=project).exclude(environments__status="deleting").first()
        if own:
            return own
    added = servers.filter(provision_request__project__isnull=True)
    if switched_on():  # every project gets its own: do not squeeze a second one onto a server that is in use
        added = [s for s in added if not s.environments.exclude(status="deleting").filter(project__deleted_at__isnull=True).exists()]
        return added[0] if added else None
    return added.first()


def _may_buy(project) -> bool:
    from billing.serializers import costs_money

    sub = getattr(project, "subscription", None)
    return bool(sub and not project.deleted_at and sub.status == "active" and sub.plan.requires_dedicated_server and costs_money(sub.plan))


def ensure_server(project) -> None:
    """The project is paid: use its server, or buy one. Safe to call again and again."""
    from environments.views import _project_region
    from projects.models import Project

    with transaction.atomic():
        project = Project.objects.select_for_update().get(pk=project.pk)  # two payment messages at once must not buy two servers
        if not _may_buy(project):
            return
        plan = project.subscription.plan
        server = server_for(project.workspace, project)
        if server:
            transaction.on_commit(lambda: place(project, server))
            return
        requests = ServerProvisionRequest.objects.filter(project=project)
        if not switched_on() or requests.filter(status__in=OPEN).exists():
            return
        failed = requests.filter(status="failed").count()
        if failed >= MAX_TRIES:
            tell_staff(f"gave-up:{project.pk}", f"{project.name} is paid but has no server", f"Buying a server failed {failed} times. Add one by hand (Servers, dedicated to this customer) and it starts by itself. See Server requests for the reasons.")
            return
        region = sellable_region(plan, _project_region(project))
        if not region:
            tell_staff(f"cannot:{project.pk}", f"{project.name} is paid but no server can be bought", "Look at Platform configuration, Dedicated servers: it says what is missing. It is tried again every hour.")
            return
        size = plan.server_sizes.get(provider=region.provider_account.provider).size
        req = ServerProvisionRequest.objects.create(
            account=region.provider_account, project=project, region=region.provider_region, region_code=region.code, plan_type=size,
            name=f"ded-{str(project.pk).replace('-', '')[:12]}-{requests.count() + 1}",
        )
        record("dedicated.server_ordered", project, size=size, region=region.code)

    from infrastructure.tasks import provision_server

    transaction.on_commit(lambda: provision_server.delay(str(req.pk)))
    tell_staff(f"bought:{req.pk}", f"A server is being bought for {project.name}", f"{size} at {region.provider_account} in {region.label}, because {project.name} on '{plan.name}' was paid.")


def place(project, server) -> None:
    """Put the project on its server: start what never ran, move what runs elsewhere."""
    from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server
    from environments.models import Deployment

    waiting = []
    for env in project.environments.exclude(status="deleting"):
        if env.server_id == server.pk:
            continue
        if env.server_id and Deployment.objects.filter(environment=env, status="succeeded").exists():
            migrate_environment_to_dedicated_server.delay(str(env.pk), str(server.pk))
            continue
        env.server = server
        env.save(update_fields=["server"])
        waiting.append(env.pk)
    if waiting:
        from billing.tasks import redeploy_project_environments

        redeploy_project_environments(project.subscription, only=waiting)


def server_ready(req) -> None:
    project = req.project
    project.refresh_from_db()
    if project.deleted_at:  # deleted while its server was being made
        release(project)
        return
    from infrastructure import dns

    record("dedicated.server_ready", project, server=req.server.name)
    need, notes = needed_ram_mb(project.subscription.plan), ""
    if req.server.total_ram_mb < need:
        notes += f" It has {req.server.total_ram_mb} MB of memory; the plan needs about {need} MB. Choose a bigger size on the plan."
    if not dns.config():
        notes += f" DNS is not automatic: point the project's addresses at {req.server.hostname_or_ip} yourself, or fill in DNS settings."
    tell_staff(f"ready:{req.pk}", f"The server for {project.name} is ready", f"{req.name} at {req.server.hostname_or_ip}.{notes}")
    if _may_buy(project):
        place(project, req.server)


def server_failed(req) -> None:
    from notifications.utils import notify_project

    project = req.project
    record("dedicated.server_failed", project, error=req.detail[:300])
    tell_staff(f"failed:{req.pk}", f"Buying a server for {project.name} failed", f"{req.detail}\nThe customer has paid. It is tried again every hour, {MAX_TRIES} times in all.")
    if not project.deleted_at and ServerProvisionRequest.objects.filter(project=project, status="failed").count() == 1:
        notify_project(project, "operator_message", "Your server needs a little longer", "Preparing it did not work the first time. We were told and it is tried again. You do not need to do anything.", severity="warning")


def release(project) -> None:
    """The project is deleted: remove the server that was bought for it, or it is charged for ever."""
    from infrastructure import cloud

    for req in ServerProvisionRequest.objects.filter(project=project, status="ready").select_related("server", "account"):
        try:
            cloud.destroy(req)
        except Exception as exc:  # noqa: BLE001  (tried again every hour)
            tell_staff(f"release:{req.pk}", f"The server of deleted project {project.name} still costs money", f"{req.name} could not be removed: {str(exc)[:300]}. It is tried again every hour. You can also delete it at your provider.")
        else:
            from infrastructure import dns

            for env_id in project.environments.values_list("pk", flat=True):
                dns.release_environment(env_id)  # the provider gives the address to somebody else: nothing of ours may point at it
            record("dedicated.server_removed", project, server=req.name)
            tell_staff(f"removed:{req.pk}", f"The server of {project.name} was removed", f"{req.name} was deleted at the provider because its project was deleted.")


def check() -> None:
    """Every hour: finish what a restart, a lost message or a provider problem left undone."""
    from infrastructure.tasks import provision_server
    from projects.models import Project

    now = timezone.now()
    for req in ServerProvisionRequest.objects.filter(status__in=OPEN, project__isnull=False).select_related("project"):
        if req.status == "queued":
            if req.updated_at < now - timedelta(minutes=30):
                provision_server.delay(str(req.pk))  # only the first worker that takes it goes on
        elif req.updated_at < now - timedelta(hours=1):  # the worker stopped half way
            _give_up_on(req)
    for project in Project.objects.filter(deleted_at__isnull=False, server_requests__status="ready").distinct():
        release(project)
    for project in Project.objects.filter(deleted_at__isnull=True, subscription__status="active", subscription__plan__requires_dedicated_server=True).select_related("subscription__plan"):
        if project.environments.filter(server__isnull=True).exclude(status="deleting").exists() or project.server_requests.filter(status="failed").exists():
            ensure_server(project)


def _give_up_on(req) -> None:
    from infrastructure import cloud

    where = cloud.LABELS.get(req.account.provider, "your provider")
    if req.instance_id:
        try:
            cloud.destroy(req)
            detail = "The worker stopped while the server was being made. The machine was deleted."
        except Exception as exc:  # noqa: BLE001
            detail = f"The worker stopped while the server was being made. WARNING: machine {req.instance_id} could not be deleted ({str(exc)[:200]}). Delete it at {where}."
    else:
        detail = f"The worker stopped while the server was being ordered. Look at {where} for a machine called {req.name} and delete it if it exists."
    req.set_status("failed", detail)
    server_failed(req)


def progress(project) -> str:
    """What the customer sees: "" (nothing to wait for), "preparing" or "delayed"."""
    if not _may_buy(project) or not project.environments.filter(server__isnull=True).exclude(status="deleting").exists():
        return ""
    return "delayed" if project.server_requests.filter(status="failed").exists() else "preparing"


def checklist() -> list[str]:
    """For the admin: what is ready, and what is still missing, in plain words."""
    from django.conf import settings

    from billing.models import Plan
    from infrastructure import dns

    config, out = _config(), []
    if not settings.ALLOW_CLOUD_PROVISIONING:
        out.append("Missing: ALLOW_CLOUD_PROVISIONING=True in backend/.env, then restart.")
    if not (config and config.auto_buy_dedicated_servers):
        out.append("Missing: tick the switch above and save.")
    if not dns.config():
        out.append("Advice: fill in DNS settings. Otherwise you point the address of every new server's project by hand.")
    plans = Plan.objects.filter(is_active=True, requires_dedicated_server=True)
    if not plans:
        out.append("Missing: a plan with 'Requires dedicated server'.")
    for plan in plans:
        for region in DeploymentRegion.objects.filter(is_active=True).select_related("provider_account"):
            problem = why_not(plan, region)
            out.append(f"{plan.name} in {region.label}: {'Missing: ' + problem if problem else 'ready'}.")
    if config:
        out.append(f"Servers bought and running: {bought()} of {config.max_auto_servers} allowed.")
    return out
