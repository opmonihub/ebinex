"""Real broker access requires a marked test and an explicit CLI opt-in."""

import ipaddress
import socket

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--run-integration", action="store_true", default=False)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not config.getoption("--run-integration"):
        for item in items:
            if item.get_closest_marker("integration") is not None:
                item.add_marker(pytest.mark.skip(reason="requires --run-integration"))


@pytest.fixture(autouse=True)
def prevent_unmarked_network(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    if (
        request.config.getoption("--run-integration")
        and request.node.get_closest_marker("integration") is not None
    ):
        return

    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_sendto = socket.socket.sendto

    def allow_local(address: object) -> None:
        # Windows implements asyncio's self-pipe with a loopback socket pair.
        # Permit only literal loopback addresses, without DNS resolution.
        if isinstance(address, tuple) and address and isinstance(address[0], str):
            try:
                if ipaddress.ip_address(address[0]).is_loopback:
                    return
            except ValueError:
                pass
        raise AssertionError("External network is disabled in the offline test suite.")

    def connect(sock: socket.socket, address: object) -> None:
        allow_local(address)
        return original_connect(sock, address)

    def connect_ex(sock: socket.socket, address: object) -> int:
        allow_local(address)
        return original_connect_ex(sock, address)

    def sendto(sock: socket.socket, *args: object) -> int:
        allow_local(args[-1])
        return original_sendto(sock, *args)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", sendto)
