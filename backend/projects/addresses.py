"""The free address of an environment: <label>.<platform domain>.

    production   my-shop
    staging      my-shop-staging          (the word is the owner's choice: my-shop-uat)
    development  my-shop-<branch>

A name that is taken gets -2, -3 ... A project can never claim a name the platform needs (www, admin, api ...).
Addresses of environments that exist already are never changed here, except the staging ones when the owner picks a new word."""
import re

from django.core.exceptions import ValidationError

PREFIX_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,18}[a-z0-9])?$")
RESERVED = {"www", "console", "api", "admin", "mail", "app", "apps", "smtp", "ftp", "ns1", "ns2", "status", "support", "billing", "root", "traefik", "dashboard"}


def clean(text: str, limit: int = 30, default: str = "app") -> str:
    """Any text as a web address label: 'My App!' -> my-app, feature/Login -> feature-login."""
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:limit].strip("-") or default


def validate_staging_prefix(value: str) -> None:
    v = (value or "").strip()
    if not v:
        return
    if not PREFIX_RE.match(v):
        raise ValidationError("Use lowercase letters, numbers and dashes (1 to 20 characters, not starting or ending with a dash), for example uat or test.")
    if v in RESERVED:
        raise ValidationError(f'"{v}" is reserved. Choose another word.')


def prefix_of(project) -> str:
    return (getattr(project, "staging_prefix", "") or "").strip() or "staging"


def label_for(project, kind: str, branch: str = "", index: int = 1) -> str:
    base = clean(project.name)
    if kind == "production":
        label = base
    elif kind == "staging":
        word = prefix_of(project)
        label = f"{base}-{word}" if index <= 1 else f"{base}-{word}-{index}"
    else:
        label = f"{base}-{clean(branch, 30, 'branch')}"
    return label


def unique_hostname(label: str, base_domain: str, exclude_env_id=None) -> str:
    """label.base_domain, or label-2.base_domain ... when the name is taken (or reserved)."""
    from environments.models import Domain

    candidate, n = label, 1
    while True:
        host = f"{candidate}.{base_domain}"
        taken = Domain.objects.filter(hostname=host)
        if exclude_env_id:
            taken = taken.exclude(environment_id=exclude_env_id)
        if candidate not in RESERVED and not taken.exists():
            return host
        n += 1
        candidate = f"{label}-{n}"


def apply_staging_prefix(project) -> list[tuple[str, str, str]]:
    """The owner chose a new staging word: give every staging environment its new free address. The old address stops working.
    Returns [(branch, old, new)]."""
    from branding.domains import default_environment_domain

    base = default_environment_domain()
    out = []
    stagings = list(project.environments.filter(kind="staging").order_by("created_at"))
    for index, env in enumerate(stagings, start=1):
        d = env.domains.filter(kind="default_subdomain").first()
        new = unique_hostname(label_for(project, "staging", index=index), base, exclude_env_id=env.id)
        if d and d.hostname == new:
            continue
        old = d.hostname if d else ""
        if d:
            d.hostname, d.ssl_status = new, "pending"
            d.save(update_fields=["hostname", "ssl_status"])
        else:
            from environments.models import Domain

            Domain.objects.create(environment=env, hostname=new, kind="default_subdomain")
        out.append((env.branch, old, new))
        from environments import long_ops

        long_ops.routes_changed(env)
        try:
            from infrastructure import dns

            dns.release_environment(env.id)
            dns.sync_environment(env)
        except Exception:  # noqa: BLE001  (DNS trouble is reported by the DNS module itself)
            pass
    return out
