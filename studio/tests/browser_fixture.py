"""Loopback browser test server. Only the upstream subscription is synthetic."""
from studio import sync
from studio.api import app

def fetch_fixture(url, *args, **kwargs):
    if url != "https://source.fixture.invalid/valid":
        raise TimeoutError("fixture source unavailable")
    return b"proxies:\n- {name: Probe, type: trojan, server: probe.invalid, port: 443, password: fixture}\n"

sync.fetch.get=fetch_fixture
