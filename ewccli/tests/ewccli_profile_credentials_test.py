#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""SEC-06 regression tests: profile credentials at rest."""

import io
import logging
import stat

import pytest
import rich_click as click

import ewccli.profile as profile_module
from ewccli.profile import ProfileData, ProfileStore


SECRET = "a-very-sensitive-application-credential-secret"


@pytest.fixture
def profile_logs(monkeypatch):
    """Capture warnings from the profile logger (it does not propagate)."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    monkeypatch.setattr(profile_module._LOGGER, "handlers", [handler])
    monkeypatch.setattr(profile_module._LOGGER, "level", logging.WARNING)
    return stream


def make_data(profile="sec06-profile"):
    """Build a profile containing credentials."""
    return ProfileData(
        profile=profile,
        federee="EUMETSAT",
        region="R1",
        tenant_name="team-one",
        ssh_private_key_path_to_save="/tmp/id_rsa",
        ssh_public_key_path_to_save="/tmp/id_rsa.pub",
        token="token-123",
        application_credential_id="app-id-123",
        application_credential_secret=SECRET,
    )


# ---------------------------------------------------------------------------
# File permissions and atomic writes
# ---------------------------------------------------------------------------


def test_new_profile_file_is_owner_only(tmp_path):
    profile_file = tmp_path / "profiles"
    store = ProfileStore(path=profile_file)

    store.save(make_data())

    assert profile_file.exists()
    assert stat.S_IMODE(profile_file.stat().st_mode) == 0o600


def test_save_is_atomic_and_leaves_no_temp_files(tmp_path, monkeypatch):
    profile_file = tmp_path / "profiles"
    profile_file.write_text("[old]\nfederee = EUMETSAT\n")
    original = profile_file.read_text()
    store = ProfileStore(path=profile_file)

    def fail_replace(*args, **kwargs):
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(profile_module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replacement failure"):
        store.save(make_data())

    assert profile_file.read_text() == original
    assert not list(tmp_path.glob(f".{profile_file.name}.*.tmp"))


def test_permissive_profile_warns_on_read_and_is_fixed_on_save(
    tmp_path, profile_logs
):
    profile_file = tmp_path / "profiles"
    profile_file.write_text(
        "[legacy]\n"
        "federee = EUMETSAT\n"
        "region = R1\n"
        "tenant_name = team-two\n"
        "ssh_private_key_path = /tmp/id_rsa\n"
        "ssh_public_key_path = /tmp/id_rsa.pub\n"
    )
    profile_file.chmod(0o644)

    store = ProfileStore(path=profile_file)
    store.load("legacy")

    assert "permissions 0644" in profile_logs.getvalue()
    assert "chmod 600" in profile_logs.getvalue()

    store.save(make_data())
    assert stat.S_IMODE(profile_file.stat().st_mode) == 0o600


def test_symlink_profile_triggers_warning(tmp_path, profile_logs):
    target = tmp_path / "real-profiles"
    target.touch()
    profile_file = tmp_path / "profiles"
    profile_file.symlink_to(target)

    ProfileStore(path=profile_file)

    assert "symlink" in profile_logs.getvalue()


# ---------------------------------------------------------------------------
# No credential echoes
# ---------------------------------------------------------------------------


def test_save_does_not_print_profile_name_or_credentials(tmp_path, capsys):
    store = ProfileStore(path=tmp_path / "profiles")

    store.save(make_data())

    output = capsys.readouterr()
    assert "sec06-profile" not in output.out
    assert SECRET not in output.out
    assert SECRET not in output.err


def test_validation_error_does_not_echo_credential(tmp_path):
    section = {
        "federee": 123,  # invalid type; Pydantic would include this value
        "region": "R1",
        "tenant_name": "team-one",
        "ssh_private_key_path": "/tmp/id_rsa",
        "ssh_public_key_path": "/tmp/id_rsa.pub",
        "application_credential_secret": SECRET,
    }

    with pytest.raises(click.ClickException) as exc_info:
        ProfileData.from_section("broken", section)

    assert SECRET not in str(exc_info.value)
