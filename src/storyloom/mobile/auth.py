"""LAN client checks, pairing-token comparison, and refresh-domain mapping."""

from __future__ import annotations

import hmac
import ipaddress

# Only loopback, RFC 1918 private, IPv4 link-local and IPv6 ULA/link-local clients
# may talk to the mobile API.  Public addresses are rejected even with a token.
_ALLOWED_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# ``/api/mobile/ping`` is the only API that answers without a pairing token.
ANONYMOUS_API_PATHS = frozenset({"/api/mobile/ping"})

TOKEN_HEADER = "X-StoryLoom-Token"


def parse_ip(host: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse a client host as an IP address; hostnames and junk return ``None``."""
    text = (host or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if "%" in text:  # IPv6 scope id (fe80::1%wlan0)
        text = text.split("%", 1)[0]
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def is_private_client(host: str | None) -> bool:
    """Whether ``host`` is a loopback/private/link-local IP allowed to use the API."""
    address = parse_ip(host)
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        # Dual-stack sockets report IPv4 clients as ``::ffff:a.b.c.d``.
        address = address.ipv4_mapped
    return any(address in network for network in _ALLOWED_NETWORKS)


def is_loopback_client(host: str | None) -> bool:
    address = parse_ip(host)
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


def token_matches(expected: str | None, supplied: str | None) -> bool:
    """Constant-time comparison of the pairing token."""
    if not expected or not supplied:
        return False
    return hmac.compare_digest(str(expected).encode("utf-8"), str(supplied).encode("utf-8"))


def request_token(request) -> str:
    """Read the pairing token from the header or the ``token`` query parameter."""
    header = request.headers.get(TOKEN_HEADER) or ""
    if header.strip():
        return header.strip()
    return str(request.query_params.get("token") or "").strip()


def domain_for_path(method: str, path: str) -> str | None:
    """Map a successful write request to the desktop UI refresh domain it changes."""
    if method.upper() not in WRITE_METHODS or not path.startswith("/api/"):
        return None
    if path.startswith("/api/articles"):
        return "articles"
    if path.startswith("/api/characters"):
        if "/relations" in path:
            return "relations"
        return "characters"
    if path.startswith("/api/promptlab"):
        return "prompts"
    if path.startswith("/api/agent"):
        return "agent"
    if path.startswith("/api/mobile/llm"):
        if path.endswith("/test") or path.endswith("/models"):
            return None
        return "settings"
    if path.startswith("/api/mobile/lofter"):
        return "lofter"
    return None
