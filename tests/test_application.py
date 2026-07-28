"""Tests for the minimal application flow."""

import logging
import socket

import pytest

from kent.application import run
from kent.config import AppConfig


def test_application_logs_startup(caplog: pytest.LogCaptureFixture) -> None:
    config = AppConfig(app_env="test", log_level="INFO")

    with caplog.at_level(logging.INFO):
        result = run(config)

    assert result is None
    assert "Kent application started (environment=test)" in caplog.messages


def test_application_makes_no_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("network access is not allowed in the foundation")

    monkeypatch.setattr(socket, "create_connection", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)

    run(AppConfig())
