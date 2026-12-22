"""Project addresses (myapp.apps.example.com) at your DNS host.

One wildcard record (*.apps.example.com -> your main server) is enough while every project runs on that server. A project on another server (a
dedicated one, or a second shared one) needs its OWN record pointing there. This module creates and removes those records through the DNS
host's API (Cloudflare or Hostinger), so nobody types them by hand.

Safety rules:
  * only records this platform created are ever deleted (the ManagedDnsRecord table remembers them);
  * a write names one exact name and type, so the rest of your zone is never touched;
  * a DNS problem never fails a deploy: it is logged, shown in the admin and emailed to the operator at most once an hour.
"""
import ipaddress
import logging
import socket

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger("runcify.dns")
TTL = 300


class DnsError(Exception):
    """A problem a person can act on (bad token, unknown domain ...)."""


def config():
    from infrastructure.models import DnsProvider

    d = DnsProvider.get()
    return d if d.enabled and d.zone and d.has_token else None


def _http(method, url, token, what, json=None, params=None):
    try:
        r = requests.request(method, url, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json=json, params=params, timeout=20)
    except requests.RequestException as exc:
        raise DnsError(f"{what}: could not reach the DNS host ({exc.__class__.__name__}).") from exc
    if r.status_code in (401, 403):
        raise DnsError(f"{what} refused the API token, or it lacks permission to edit DNS. Create a new one and save it here.")
    if r.status_code == 429:
        raise DnsError(f"{what} says too many requests: try again in a minute.")
    if r.status_code >= 400:
        try:
            j = r.json()
            said = j.get("message") or "; ".join(str(e.get("message")) for e in (j.get("errors") or []) if isinstance(e, dict))
        except Exception:  # noqa: BLE001
            said = (r.text or "")[:200]
        raise DnsError(f"{what} returned {r.status_code}. {str(said)[:200]}".strip())
    return r.json() if r.content else {}


def short_name(fqdn: str, zone: str):
    """myapp.apps.example.com in zone example.com -> 'myapp.apps'. None when the name is not inside the zone."""
    fqdn, zone = fqdn.lower().rstrip("."), zone.lower().strip(".")
    if fqdn == zone or not fqdn.endswith("." + zone):
        return None
    return fqdn[: -(len(zone) + 1)]


class Hostinger:
    label = "Hostinger"
    URL = "https://developers.hostinger.com/api/dns/v1/zones"

    def __init__(self, zone, token):
        self.zone, self.token = zone, token

    def check(self):
        data = _http("GET", f"{self.URL}/{self.zone}", self.token, self.label)
        return len(data) if isinstance(data, list) else 0

    def upsert(self, fqdn, ip):
        _http("PUT", f"{self.URL}/{self.zone}", self.token, self.label,
              json={"overwrite": True, "zone": [{"name": short_name(fqdn, self.zone), "type": "A", "ttl": TTL, "records": [{"content": ip}]}]})

    def remove(self, fqdn):
        _http("DELETE", f"{self.URL}/{self.zone}", self.token, self.label, json={"filters": [{"name": short_name(fqdn, self.zone), "type": "A"}]})


class Cloudflare:
    """Token with Zone > DNS > Edit on this one domain. Records are DNS only (grey cloud), so your server's own certificate is used."""
    label = "Cloudflare"
    URL = "https://api.cloudflare.com/client/v4"

    def __init__(self, zone, token):
        self.zone, self.token, self._id = zone, token, ""

    def zone_id(self):
        if not self._id:
            data = _http("GET", f"{self.URL}/zones", self.token, self.label, params={"name": self.zone})
            rows = data.get("result") or []
            if not rows:
                raise DnsError(f"Cloudflare has no domain {self.zone} for this token. Check the domain, and that the token is allowed on it.")
            self._id = rows[0]["id"]
        return self._id

    def check(self):
        data = _http("GET", f"{self.URL}/zones/{self.zone_id()}/dns_records", self.token, self.label, params={"type": "A", "per_page": 1})
        return (data.get("result_info") or {}).get("total_count", 0)

    def _find(self, fqdn):
        data = _http("GET", f"{self.URL}/zones/{self.zone_id()}/dns_records", self.token, self.label, params={"type": "A", "name": fqdn})
        return data.get("result") or []

    def upsert(self, fqdn, ip):
        body = {"type": "A", "name": fqdn, "content": ip, "ttl": TTL, "proxied": False}
        found = self._find(fqdn)
        if found:
            _http("PUT", f"{self.URL}/zones/{self.zone_id()}/dns_records/{found[0]['id']}", self.token, self.label, json=body)
        else:
            _http("POST", f"{self.URL}/zones/{self.zone_id()}/dns_records", self.token, self.label, json=body)

    def remove(self, fqdn):
        for r in self._find(fqdn):
            _http("DELETE", f"{self.URL}/zones/{self.zone_id()}/dns_records/{r['id']}", self.token, self.label)


PROVIDERS = {"HOSTINGER": Hostinger, "CLOUDFLARE": Cloudflare}


def client(d):
    return PROVIDERS[d.provider](d.zone, d.get_token())


def check(d) -> int:
    return client(d).check()


def wildcard_ip(base: str) -> str:
    """Where every address without its own record points (the wildcard), or '' when it cannot be looked up."""
    try:
        return socket.gethostbyname(f"runcify-dns-probe.{base}")
    except OSError:
        return ""


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _tell(problem: str):
    if cache.add("dns-problem-told", 1, 3600):
        from branding.alerts import alert_operator
        alert_operator("DNS addresses could not be updated", problem)


def _ok(d):
    from django.utils import timezone
    d.last_ok_at, d.last_error = timezone.now(), ""
    d.save(update_fields=["last_ok_at", "last_error"])


def _failed(d, exc):
    d.last_error = str(exc)[:300]
    d.save(update_fields=["last_error"])
    logger.warning("dns: %s", exc)
    _tell(str(exc))


def _platform_hosts(env, zone):
    base = getattr(settings, "DEFAULT_ENVIRONMENT_DOMAIN", "")
    return [h for h in env.domains.filter(kind="default_subdomain").values_list("hostname", flat=True) if base and h.endswith("." + base) and short_name(h, zone)]


def _needs_own_record(env, wild: str) -> bool:
    server = env.server
    if not server or not _is_ip(server.hostname_or_ip) or server.hostname_or_ip in ("127.0.0.1", "0.0.0.0"):
        return False
    return server.hostname_or_ip != wild if wild else server.is_dedicated


def sync_environment(env) -> None:
    """Make the records of this environment's platform addresses match the server it runs on. Never raises."""
    from infrastructure.models import ManagedDnsRecord

    d = config()
    if not d:
        return
    try:
        api = client(d)
        want = _needs_own_record(env, wildcard_ip(getattr(settings, "DEFAULT_ENVIRONMENT_DOMAIN", "")))
        for fqdn in _platform_hosts(env, d.zone):
            row = ManagedDnsRecord.objects.filter(fqdn=fqdn).first()
            if want:
                ip = env.server.hostname_or_ip
                if row and row.content == ip:
                    continue
                api.upsert(fqdn, ip)
                ManagedDnsRecord.objects.update_or_create(fqdn=fqdn, defaults={"content": ip, "environment_id": env.pk})
            elif row:
                api.remove(fqdn)  # back on the wildcard's server: our own record is no longer needed
                row.delete()
        _ok(d)
    except DnsError as exc:
        _failed(d, exc)
    except Exception as exc:  # noqa: BLE001  (DNS must never fail a deploy)
        logger.exception("dns sync failed for %s", getattr(env, "pk", "?"))
        _failed(d, DnsError(f"Unexpected problem: {exc.__class__.__name__}"))


def release_environment(env_id) -> None:
    """The environment is gone: remove the records this platform made for it. Never raises."""
    from infrastructure.models import ManagedDnsRecord

    d = config()
    rows = list(ManagedDnsRecord.objects.filter(environment_id=env_id))
    if not rows:
        return
    try:
        api = client(d) if d else None
        for row in rows:
            if api:
                api.remove(row.fqdn)
            row.delete()
    except DnsError as exc:
        if d:
            _failed(d, exc)
    except Exception:  # noqa: BLE001
        logger.exception("dns release failed for %s", env_id)
