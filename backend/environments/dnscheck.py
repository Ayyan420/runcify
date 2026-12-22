"""A real DNS check for a custom domain: does the name point at this platform?

It only asks the name system (no web request to the customer's domain), so there is nothing to abuse.
OK when the name is a CNAME to the environment's free address, or resolves to an address of that free address or of the server."""
import socket


def _ips(host: str) -> set[str]:
    try:
        return set(socket.gethostbyname_ex(host)[2])
    except OSError:
        return set()


def check(hostname: str, target: str, server_address: str = "") -> tuple[bool, str]:
    try:
        canonical, aliases, ips = socket.gethostbyname_ex(hostname)
    except OSError:
        return False, "That name does not exist in DNS yet. Add the record at your DNS provider, then wait a few minutes and press Verify again."
    if target and (canonical.lower() == target.lower() or target.lower() in [a.lower() for a in aliases]):
        return True, "The CNAME points at your free address."
    want = _ips(target) if target else set()
    if server_address:
        want |= _ips(server_address) or {server_address}
    if want and set(ips) & want:
        return True, "The name points at this platform's server."
    expected = target or server_address or "the address shown above"
    return False, f"The name points at {', '.join(sorted(ips)) or 'nothing we recognise'}, not at {expected}. Check the record, and on Cloudflare set it to DNS only (grey cloud) until the certificate is issued."
