import socket

import pytest


@pytest.fixture
def symlink_or_skip():
    def create(link, target, *, target_is_directory=False,
               skip_message="symlink 를 만들 권한이 없음"):
        try:
            link.symlink_to(target, target_is_directory=target_is_directory)
        except OSError:
            pytest.skip(skip_message)

    return create


@pytest.fixture
def no_external_network(monkeypatch):
    original_connect = socket.socket.connect

    def blocked(*args, **kwargs):
        pytest.fail("network forbidden")

    def loopback_only(client, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return original_connect(client, address)
        blocked()

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
