#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details

"""SEC-07 regression tests: literal log output and validated GitHub URLs."""

import io
import logging

import pytest
import requests
from rich.console import Console
from rich.logging import RichHandler

import ewccli.commands.hub.hub_backends as hub_backends
import ewccli.logger as logger_module
from ewccli.commands.hub.hub_backends import (
    build_github_api_url,
    check_github_repo_accessible,
)
from ewccli.logger import create_rich_handler


@pytest.fixture
def captured_logs(monkeypatch):
    """Capture the hub backend logger; it does not propagate to the root logger."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    monkeypatch.setattr(hub_backends._LOGGER, "handlers", [handler])
    monkeypatch.setattr(hub_backends._LOGGER, "level", logging.DEBUG)
    return stream


# ---------------------------------------------------------------------------
# Rich markup must never be interpreted in log messages
# ---------------------------------------------------------------------------


def test_shared_rich_handler_disables_markup():
    """The handler used by get_logger renders untrusted text literally."""
    handler = create_rich_handler()

    assert isinstance(handler, RichHandler)
    assert handler.markup is False


def test_get_logger_keeps_markup_disabled(monkeypatch):
    """A logger created through the public helper has the hardened handler."""
    # pytest attaches capture handlers to the root logger, so force creation
    # of a fresh handler for this uniquely named logger.
    monkeypatch.setattr(logging.Logger, "hasHandlers", lambda self: False)
    log = logger_module.get_logger("ewccli.sec07.logger")

    rich_handlers = [h for h in log.handlers if isinstance(h, RichHandler)]
    assert rich_handlers
    assert all(handler.markup is False for handler in rich_handlers)


@pytest.mark.parametrize(
    "level", ["debug", "info", "warning", "error", "exception"]
)
def test_markup_from_a_catalog_string_is_logged_literally(monkeypatch, level):
    """A `[bold]`-style payload is printed as text at every log level."""
    output = Console(record=True, width=200, no_color=True)
    monkeypatch.setattr(logger_module, "console", output)

    log = logging.getLogger(f"ewccli.sec07.markup.{level}")
    monkeypatch.setattr(log, "handlers", [create_rich_handler()])
    monkeypatch.setattr(log, "level", logging.DEBUG)
    monkeypatch.setattr(log, "propagate", False)

    payload = "[bold red]spoofed message[/bold red]"
    getattr(log, level)(f"catalog value: {payload}")

    rendered = output.export_text()
    assert payload in rendered


# ---------------------------------------------------------------------------
# GitHub repository URLs are parsed and allowlisted
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("https://github.com/org/repo", "https://api.github.com/repos/org/repo"),
        ("https://github.com/org/repo.git", "https://api.github.com/repos/org/repo"),
        ("https://github.com/org/repo/", "https://api.github.com/repos/org/repo"),
        ("https://github.com/org/repo.git/", "https://api.github.com/repos/org/repo"),
        (
            "https://api.github.com/repos/org/repo",
            "https://api.github.com/repos/org/repo",
        ),
        (
            "https://github.com/org/repo.with-dots_and_underscores",
            "https://api.github.com/repos/org/repo.with-dots_and_underscores",
        ),
    ],
)
def test_supported_github_sources_are_canonicalised(source, expected):
    """Only the validated owner/repo pair is used to build the API URL."""
    assert build_github_api_url(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "",
        None,
        "http://github.com/org/repo",
        "git@github.com:org/repo.git",
        "file:///tmp/repo",
        "https://gitlab.com/org/repo",
        "https://github.com.evil.example/org/repo",
        "https://evil.example/github.com/org/repo",
        "https://user:token@github.com/org/repo",
        "https://github.com/org/repo?access_token=secret",
        "https://github.com/org/repo#secret",
        "https://github.com:443/org/repo",
        "https://github.com/org",
        "https://github.com/org/repo/extra",
        "https://github.com/org/../repo",
        "https://github.com/org/repo;curl evil",
        "https://api.github.com/org/repo",
        "https://api.github.com/repos/org/repo/extra",
    ],
)
def test_unsupported_sources_are_rejected(source):
    """Non-GitHub hosts, bad path shapes and token-bearing URLs fail closed."""
    with pytest.raises(ValueError):
        build_github_api_url(source)


class FakeResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code):
        self.status_code = status_code


@pytest.mark.parametrize("status_code", [200, 404, 500])
def test_only_the_canonical_api_url_is_requested(monkeypatch, captured_logs, status_code):
    """The probe never sends the raw catalogue value to requests.get."""
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(status_code)

    monkeypatch.setattr(hub_backends.requests, "get", fake_get)

    result = check_github_repo_accessible("https://github.com/org/repo.git")

    assert result is (status_code == 200)
    assert calls == [("https://api.github.com/repos/org/repo", {"timeout": 5})]


@pytest.mark.parametrize(
    "source",
    [
        "https://gitlab.com/org/repo",
        "https://evil.example/github.com/org/repo",
        "https://user:token@github.com/org/repo",
        "file:///tmp/repo",
    ],
)
def test_non_github_source_never_triggers_a_request(monkeypatch, captured_logs, source):
    """Rejection happens before any HTTP call."""

    def forbidden_request(*args, **kwargs):
        pytest.fail("a non-GitHub source triggered an HTTP request")

    monkeypatch.setattr(hub_backends.requests, "get", forbidden_request)

    assert check_github_repo_accessible(source) is False
    assert "Refusing repository accessibility check" in captured_logs.getvalue()


def test_network_error_does_not_log_url_or_token(monkeypatch, captured_logs):
    """Exception text containing a URL/token is not written to the logs."""

    def failing_get(url, **kwargs):
        raise requests.ConnectionError(f"HTTPSConnectionPool({url}): token=s3cr3t")

    monkeypatch.setattr(hub_backends.requests, "get", failing_get)

    assert check_github_repo_accessible("https://github.com/org/repo") is False

    logs = captured_logs.getvalue()
    assert "s3cr3t" not in logs
    assert "https://" not in logs
    assert "ConnectionError" in logs


def test_accessibility_messages_have_no_rich_markup(monkeypatch, captured_logs):
    """Success/failure messages no longer carry Rich tags for the logger."""
    monkeypatch.setattr(
        hub_backends.requests, "get", lambda url, **kwargs: FakeResponse(200)
    )
    check_github_repo_accessible("https://github.com/org/repo")

    monkeypatch.setattr(
        hub_backends.requests, "get", lambda url, **kwargs: FakeResponse(404)
    )
    check_github_repo_accessible("https://github.com/org/repo")

    logs = captured_logs.getvalue()
    assert "[blue]" not in logs
    assert "[red]" not in logs
