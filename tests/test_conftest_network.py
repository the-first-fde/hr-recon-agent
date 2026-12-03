"""Shared offline guard checks using synthetic addresses only."""
import socket

import pytest


def test_offline_allows_socketpair(no_external_network):
    left, right = socket.socketpair()
    try:
        left.sendall(b"synthetic")
        assert right.recv(9) == b"synthetic"
    finally:
        left.close()
        right.close()


@pytest.mark.parametrize("method", ["connect", "connect_ex", "create_connection"])
def test_offline_blocks_external_connections(no_external_network, method):
    with socket.socket() as client:
        connect = socket.create_connection if method == "create_connection" else getattr(client, method)
        with pytest.raises(pytest.fail.Exception, match="network forbidden"):
            connect(("192.0.2.1", 443))


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_offline_forwards_loopback_connect(monkeypatch, request, host):
    calls = []
    monkeypatch.setattr(socket.socket, "connect", lambda client, address: calls.append(address))
    request.getfixturevalue("no_external_network")
    address = (host, 12345)
    with socket.socket() as client:
        client.connect(address)
    assert calls == [address]


@pytest.mark.parametrize("method", ["connect_ex", "create_connection"])
def test_offline_blocks_loopback_shortcuts(no_external_network, method):
    with socket.socket() as client:
        connect = socket.create_connection if method == "create_connection" else getattr(client, method)
        with pytest.raises(pytest.fail.Exception, match="network forbidden"):
            connect(("127.0.0.1", 12345))
