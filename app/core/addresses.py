"""Who is asking, by address group (ported from bizesor, its spec 0023).

An IPv4 address is one client. An IPv6 address is not: a home line or a rented server gets a whole
/64 block (2^64 addresses) and may use a new one for every request. A check that counts clients
(here the 2-second click repeat filter, spec 0002) therefore takes an IPv6 client by its /64
network, so changing the address inside it changes nothing.
"""

import ipaddress
from dataclasses import dataclass

from starlette.requests import HTTPConnection

IPV6_GROUP_PREFIX = 64


@dataclass(frozen=True)
class ClientAddress:
    """The address a request came from (Nginx sets it from Cloudflare's CF-Connecting-IP)."""

    ip: str

    @classmethod
    def of(cls, connection: HTTPConnection) -> ClientAddress:
        return cls(connection.client.host if connection.client else "")

    @property
    def group(self) -> str:
        """The key the limits count by: the IPv4 address itself, the /64 network of an IPv6
        address; anything that is not an address (tests, a missing peer) stays as it is."""
        try:
            parsed = ipaddress.ip_address(self.ip)
        except ValueError:
            return self.ip
        if isinstance(parsed, ipaddress.IPv4Address):
            return str(parsed)
        if parsed.ipv4_mapped is not None:  # ::ffff:1.2.3.4 is the IPv4 client 1.2.3.4
            return str(parsed.ipv4_mapped)
        network = ipaddress.ip_network(f"{parsed}/{IPV6_GROUP_PREFIX}", strict=False)
        return str(network)
