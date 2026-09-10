"""
docs/dev/13-infrastructure-and-placement.md: decides which Server a new
Environment's containers get scheduled onto. Called once, at project
creation (projects/serializers.py), before the first deploy is triggered --
never chosen by the customer.
"""

from infrastructure.models import Server


class NoCapacityAvailable(Exception):
    pass


def select_server_for_environment(workspace, plan, kind: str, region: str | None = None) -> Server:
    """
    kind is "production" or "staging" -- staging typically needs less RAM,
    so it's picked separately even though both usually land on the same
    shared server for MVP.
    """
    required_ram_mb = plan.production_ram_mb if kind == "production" else plan.staging_ram_mb

    if plan.requires_dedicated_server:
        server = Server.objects.filter(
            is_dedicated=True, dedicated_to_workspace=workspace, status="active"
        ).first()
        if not server:
            # docs/dev/13-infrastructure-and-placement.md: MVP does not
            # automate spinning up a new Linode/EC2 instance -- an
            # Enterprise-tier signup needs a dedicated Server row created
            # (and the real VM provisioned) by an operator first.
            raise NoCapacityAvailable(
                f"Plan '{plan.name}' requires a dedicated server, but no active dedicated "
                f"server is assigned to this workspace yet. An operator must provision one "
                f"(see docs/install/) and register it before this project can deploy."
            )
        return server

    candidates = Server.objects.filter(is_dedicated=False, status="active")
    if region:
        candidates = candidates.filter(region=region)
    best_server = None
    best_free_ram = -1
    for server in candidates:
        free_ram = server.free_ram_mb()
        if free_ram >= required_ram_mb and free_ram > best_free_ram:
            best_server = server
            best_free_ram = free_ram

    if not best_server:
        raise NoCapacityAvailable(
            "No shared server currently has enough free capacity for this plan. "
            "An operator needs to add server capacity -- see docs/dev/10-operations-runbook.md."
        )
    return best_server
