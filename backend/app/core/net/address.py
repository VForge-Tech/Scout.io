"""Resolve a name and refuse anything that is not on the public internet."""

import ipaddress
import socket

from app.core.config import get_settings

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class OutboundError(ValueError):
    """The address, or what it returned, is not acceptable. Retrying will not help."""


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        # IPv6 forms that carry an IPv4 address: judge the address inside.
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is None and ip in _NAT64:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            return is_public(str(embedded))
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def resolve_public(host: str, port: int) -> list[str]:
    """The addresses of ``host``. Connect to one of these, not to the name again."""
    host = host.strip("[]").rstrip(".").lower()
    if not host:
        raise OutboundError("The address has no host name")
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise OutboundError(f"The host name {host} could not be resolved") from exc
    addresses = list(dict.fromkeys(str(info[4][0]) for info in found))
    if host in {name.lower() for name in get_settings().outbound_allow_private_hosts}:
        return addresses
    # One bad address is enough: the name must not lead inside on a retry.
    if not addresses or not all(is_public(address) for address in addresses):
        raise OutboundError(f"The host {host} is not on the public internet")
    return addresses
