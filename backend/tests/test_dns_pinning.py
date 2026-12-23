import socket
from unittest.mock import patch

import httpcore
import pytest

from app.services.web_search import (
    PinnedPublicHTTPTransport,
    PinnedPublicNetworkBackend,
    SSRFBlockedError,
    is_safe_public_url,
    resolve_safe_public_ips,
)


class _RecordingBackend(httpcore.AsyncNetworkBackend):
    def __init__(self):
        self.calls = []

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        self.calls.append((host, port))
        return object()

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        self.calls.append(("unix:" + path, 0))
        return object()

    async def sleep(self, seconds):
        return None


def _addr(ip: str, port: int = 443, family=socket.AF_INET):
    return (family, socket.SOCK_STREAM, 6, "", (ip, port))


@pytest.mark.asyncio
async def test_pinned_backend_dials_validated_ip_literal_not_hostname():
    inner = _RecordingBackend()
    backend = PinnedPublicNetworkBackend(inner=inner)
    lookup_count = 0

    def fake_getaddrinfo(host, port, type=0):
        nonlocal lookup_count
        lookup_count += 1
        assert host == "example.com"
        return [_addr("93.184.216.34", port)]

    with patch("app.services.web_search.socket.getaddrinfo", side_effect=fake_getaddrinfo):
        await backend.connect_tcp("example.com", 443)

    assert lookup_count == 1
    assert inner.calls == [("93.184.216.34", 443)]


@pytest.mark.asyncio
async def test_dns_rebinding_second_lookup_to_loopback_blocked():
    inner = _RecordingBackend()
    backend = PinnedPublicNetworkBackend(inner=inner)
    responses = [
        [_addr("93.184.216.34", 443)],  # Lookup #1: looks public
        [_addr("127.0.0.1", 443)],      # Lookup #2: rebinds to loopback
    ]

    with patch("app.services.web_search.socket.getaddrinfo", side_effect=responses):
        assert is_safe_public_url("https://rebind.attacker.test/") is True
        with pytest.raises(SSRFBlockedError):
            await backend.connect_tcp("rebind.attacker.test", 443)

    assert inner.calls == []


@pytest.mark.asyncio
async def test_mixed_public_and_private_dns_records_rejected():
    inner = _RecordingBackend()
    backend = PinnedPublicNetworkBackend(inner=inner)

    mixed_private = [_addr("93.184.216.34"), _addr("10.0.0.5")]
    with patch("app.services.web_search.socket.getaddrinfo", return_value=mixed_private):
        assert resolve_safe_public_ips("dual.example.test", 443) == []
        with pytest.raises(SSRFBlockedError):
            await backend.connect_tcp("dual.example.test", 443)

    mixed_v4_mapped = [
        _addr("93.184.216.34"),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::ffff:127.0.0.1", 443, 0, 0)),
    ]
    with patch("app.services.web_search.socket.getaddrinfo", return_value=mixed_v4_mapped):
        assert resolve_safe_public_ips("mapped.example.test", 443) == []
        with pytest.raises(SSRFBlockedError):
            await backend.connect_tcp("mapped.example.test", 443)

    assert inner.calls == []


@pytest.mark.asyncio
async def test_nonstandard_ports_and_unix_sockets_blocked_at_transport():
    inner = _RecordingBackend()
    backend = PinnedPublicNetworkBackend(inner=inner)

    with pytest.raises(SSRFBlockedError):
        await backend.connect_tcp("example.com", 8080)
    with pytest.raises(SSRFBlockedError):
        await backend.connect_tcp("example.com", 22)
    with pytest.raises(SSRFBlockedError):
        await backend.connect_unix_socket("/var/run/docker.sock")

    assert inner.calls == []


def test_pinned_http_transport_installs_pinned_network_backend_on_pool():
    transport = PinnedPublicHTTPTransport()
    assert isinstance(transport._pool._network_backend, PinnedPublicNetworkBackend)
