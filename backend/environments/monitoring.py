"""Uptime probes and customer alert rules."""

import logging
import time
from datetime import timedelta

import requests
from celery import shared_task
from django.utils import timezone

from deployment_engine.adapter import get_engine
from environments.models import AlertRule, Environment, MetricSample, UptimeCheck
from notifications.utils import notify_project

log = logging.getLogger(__name__)
KEEP_DAYS = 14
DEFAULT_DOWN_AFTER = 3


def _is_public_host(hostname: str) -> bool:
    """False if the name resolves to a private, loopback, link-local or otherwise non-public address.

    A customer chooses custom-domain names, so without this a domain pointed at 169.254.169.254 or
    an internal service would make the worker call into the platform's own network.
    """
    import ipaddress
    import socket

    try:
        infos = socket.getaddrinfo(hostname, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


def probe(url: str) -> dict:
    from urllib.parse import urlparse

    started = time.perf_counter()
    host = urlparse(url).hostname or ""
    if not _is_public_host(host):
        return {"ok": False, "status_code": None, "response_ms": 0, "error": "NotPublicAddress"}
    try:
        # No redirects: one could point inward. A redirect still proves the site answers, so it counts as up.
        res = requests.get(url, timeout=10, allow_redirects=False, headers={"User-Agent": "runcify-uptime/1"})
        return {"ok": res.status_code < 500, "status_code": res.status_code, "response_ms": int((time.perf_counter() - started) * 1000), "error": ""}
    except requests.RequestException as exc:
        return {"ok": False, "status_code": None, "response_ms": int((time.perf_counter() - started) * 1000), "error": type(exc).__name__}


def _fire(rule: AlertRule, title: str, message: str) -> None:
    if rule.firing:
        return
    AlertRule.objects.filter(pk=rule.pk).update(firing=True, last_fired_at=timezone.now())
    notify_project(rule.environment.project, "alert_triggered", title, message, severity="critical")


def _clear(rule: AlertRule, title: str) -> None:
    if rule.firing:
        AlertRule.objects.filter(pk=rule.pk).update(firing=False)
        notify_project(rule.environment.project, "alert_resolved", title, "", severity="info")


def _evaluate_down(env: Environment) -> None:
    rule = env.alert_rules.filter(metric="down", enabled=True).first()
    need = rule.threshold if rule else DEFAULT_DOWN_AFTER
    recent = list(UptimeCheck.objects.filter(environment=env).order_by("-created_at").values_list("ok", flat=True)[:need])
    if not rule:
        rule = AlertRule.objects.create(environment=env, metric="down", threshold=DEFAULT_DOWN_AFTER)
    label = f"{env.get_kind_display()} ({env.branch})"
    if len(recent) >= need and not any(recent):
        _fire(rule, f"{label} is down", f"{need} checks in a row failed.")
    elif recent and recent[0]:
        _clear(rule, f"{label} is back up")


def _evaluate_usage(env: Environment) -> None:
    rules = list(env.alert_rules.filter(metric__in=["cpu", "memory", "disk"], enabled=True))
    if not rules:
        return
    try:
        m = get_engine().get_metrics(env)
    except Exception:
        return
    values = {"cpu": m.cpu_percent, "memory": (m.ram_used_mb / m.ram_limit_mb * 100) if m.ram_limit_mb else 0,
              "disk": (m.disk_used_gb / m.disk_limit_gb * 100) if m.disk_limit_gb else 0}
    for rule in rules:
        label = f"{env.get_kind_display()} ({env.branch}) {rule.get_metric_display()}"
        if values[rule.metric] >= rule.threshold:
            _fire(rule, f"{label} is at {values[rule.metric]:.0f}%", f"It crossed your {rule.threshold}% limit.")
        elif values[rule.metric] < rule.threshold * 0.9:  # hysteresis, so it does not flap
            _clear(rule, f"{label} is back under {rule.threshold}%")


def _evaluate_response(env: Environment) -> None:
    rule = env.alert_rules.filter(metric="response", enabled=True).first()
    recent = list(UptimeCheck.objects.filter(environment=env, ok=True).order_by("-created_at").values_list("response_ms", flat=True)[:3]) if rule else []
    if len(recent) < 3:
        return
    average, label = sum(recent) // 3, f"{env.get_kind_display()} ({env.branch})"
    if average >= rule.threshold:
        _fire(rule, f"{label} answers slowly: {average} ms", f"The last 3 checks were above your {rule.threshold} ms limit on average.")
    elif average < rule.threshold * 0.9:
        _clear(rule, f"{label} answers in time again")


CERTIFICATE_WARNINGS = (14, 7, 3, 1)


def served_certificate_end(hostname: str):
    """When the certificate that visitors of this name get runs out. None when the name does not answer over HTTPS or is not public."""
    import socket
    import ssl

    from cryptography import x509

    if not _is_public_host(hostname):
        return None
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # an expired or wrong one is exactly what we want to read
    try:
        with socket.create_connection((hostname, 443), 8) as raw, context.wrap_socket(raw, server_hostname=hostname) as tls:
            return x509.load_der_x509_certificate(tls.getpeercert(True)).not_valid_after_utc
    except (OSError, ValueError):
        return None


def uploaded_certificate_end(pem: str):
    from cryptography import x509

    try:
        return x509.load_pem_x509_certificate(pem.encode()).not_valid_after_utc
    except ValueError:
        return None


@shared_task
def check_certificates() -> int:
    """Daily: read when each certificate runs out, and warn 14, 7, 3 and 1 day before. An uploaded one is the customer's to renew. A free one renews
    itself a month early, so when it is this close something blocks the renewal (usually changed DNS)."""
    from environments.models import Domain

    warned, now = 0, timezone.now()
    for domain in Domain.objects.exclude(environment__status__in=["deleting", "stopped"]).filter(environment__project__deleted_at__isnull=True).select_related("environment__project"):
        own = domain.ssl_source == "custom" and domain.custom_certificate_pem
        if not own and domain.kind != "custom":
            continue  # the free addresses are the platform's own business
        end = uploaded_certificate_end(domain.custom_certificate_pem) if own else served_certificate_end(domain.hostname)
        if end is None:
            continue
        left = (end - now).days
        step = next((d for d in reversed(CERTIFICATE_WARNINGS) if left <= d), None)
        if step is not None and domain.ssl_warned_days != step:
            title = f"The certificate of {domain.hostname} {'has run out' if end <= now else f'runs out in {left} day' + ('' if left == 1 else 's')}"
            advice = "Upload a new one on the Domains tab, or remove yours to use the free automatic one." if own else "It should have renewed by itself. Check on the Domains tab that the name still points here."
            notify_project(domain.environment.project, "certificate_expiring", title[:200], f"After that, browsers show visitors a warning. {advice}", severity="critical" if left <= 3 else "warning")
            warned += 1
        Domain.objects.filter(pk=domain.pk).update(ssl_expires_at=end, ssl_warned_days=step)
    return warned


@shared_task
def run_uptime_probes() -> int:
    """Probes every running environment that has a domain, records it, and evaluates alert rules."""
    done = 0
    for env in Environment.objects.filter(status="running").select_related("project").prefetch_related("domains"):
        domain = next(iter(env.domains.all()), None)
        if not domain:
            continue
        UptimeCheck.objects.create(environment=env, **probe(f"https://{domain.hostname}/"))
        _evaluate_down(env)
        _evaluate_usage(env)
        _evaluate_response(env)
        done += 1
    UptimeCheck.objects.filter(created_at__lt=timezone.now() - timedelta(days=KEEP_DAYS)).delete()
    return done


def summary(env: Environment, hours: int) -> dict:
    since = timezone.now() - timedelta(hours=hours)
    checks = list(UptimeCheck.objects.filter(environment=env, created_at__gte=since).order_by("created_at"))
    if not checks:
        return {"uptime_percent": None, "avg_response_ms": None, "checks": 0, "last_check": None, "buckets": []}
    ok = [c for c in checks if c.ok]
    bucket_count = min(48, len(checks))
    size = max(1, len(checks) // bucket_count)
    buckets = []
    for i in range(0, len(checks), size):
        chunk = checks[i:i + size]
        buckets.append({"at": chunk[0].created_at, "ok": all(c.ok for c in chunk), "ms": int(sum(c.response_ms for c in chunk) / len(chunk))})
    return {
        "uptime_percent": round(len(ok) / len(checks) * 100, 2),
        "avg_response_ms": int(sum(c.response_ms for c in ok) / len(ok)) if ok else None,
        "checks": len(checks),
        "last_check": {"at": checks[-1].created_at, "ok": checks[-1].ok, "status_code": checks[-1].status_code},
        "buckets": buckets,
    }


@shared_task
def collect_metric_samples() -> int:
    """Records CPU and memory for running environments, for the Monitor charts. Real engines only."""
    engine = get_engine()
    if not getattr(engine, "records_history", False):
        return 0
    done = 0
    for env in Environment.objects.filter(status="running").select_related("project", "server"):
        try:
            m = engine.get_metrics(env)
        except Exception:
            log.exception("sampling failed for %s", env.id)
            continue
        MetricSample.objects.create(environment=env, cpu_percent=m.cpu_percent, ram_used_mb=m.ram_used_mb)
        done += 1
    MetricSample.objects.filter(created_at__lt=timezone.now() - timedelta(days=KEEP_DAYS)).delete()
    return done


def history(env: Environment, hours: int, max_points: int = 120) -> list:
    """Samples for the window, averaged into at most `max_points` buckets."""
    from deployment_engine.adapter import MetricPoint

    rows = list(MetricSample.objects.filter(environment=env, created_at__gte=timezone.now() - timedelta(hours=hours)).order_by("created_at"))
    if not rows:
        return []
    from environments.accesslog import request_history

    traffic = request_history(env, hours)
    size = max(1, -(-len(rows) // max_points))
    points = []
    for i in range(0, len(rows), size):
        chunk = rows[i:i + size]
        end = chunk[-1].created_at
        per_min = sum(n for m, n in traffic.items() if chunk[0].created_at.replace(second=0, microsecond=0) <= m <= end) / max(1, len(chunk))
        points.append(MetricPoint(
            timestamp=chunk[0].created_at, cpu_percent=round(sum(r.cpu_percent for r in chunk) / len(chunk), 2),
            ram_used_mb=int(sum(r.ram_used_mb for r in chunk) / len(chunk)), requests_per_minute=round(per_min, 1), disk_read_kbps=0.0, disk_write_kbps=0.0,
        ))
    return points
