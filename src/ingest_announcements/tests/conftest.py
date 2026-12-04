import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test reaches a site or Gemini, even when a guard regresses: any connection fails."""

    def refuse(*args, **kwargs):
        raise RuntimeError("a test tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
