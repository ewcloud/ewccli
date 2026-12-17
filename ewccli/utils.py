#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Utils."""

import subprocess
import secrets
import string
from datetime import datetime, timezone
from typing import Optional, Tuple, Sequence

import requests

from ewccli.configuration import config as ewc_hub_config
from ewccli.logger import get_logger

_LOGGER = get_logger(__name__)


def generate_random_id(length: int = 10) -> str:
    """Generate random ID."""
    characters = string.ascii_letters + string.digits
    random_part = "".join(secrets.choice(characters) for _ in range(length))
    date_part = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
    return f"{date_part}-{random_part}"


def _as_argv(command: Sequence[str]) -> list[str]:
    """Validate an argument list before it reaches subprocess.run.

    Raises:
        TypeError: if ``command`` is a plain string/bytes or a non-string
            element slipped in (the shape of a shell-style command).
        ValueError: if the list is empty.
    """
    if isinstance(command, (str, bytes)):
        raise TypeError(
            "command must be a sequence of arguments, not a single command string"
        )

    argv = list(command)
    if not argv:
        raise ValueError("command must contain at least one argument")
    if not all(isinstance(arg, str) for arg in argv):
        raise TypeError("all command arguments must be strings")
    return argv


def run_command_from_host(
    description: str,
    command: Sequence[str],
    timeout: Optional[int] = None,
    cwd: Optional[str] = None,
    env: Optional[dict[str, str]] = None,
    dry_run: bool = False,
) -> Tuple[int, str]:
    """Run an argv list with subprocess, without invoking a shell.

    ``command`` must be a sequence of arguments, e.g. ``["git", "clone", url]``.
    Catalogue- or user-provided values are passed as individual arguments, so
    shell metacharacters in them can never be interpreted by a shell. A single
    string is rejected to prevent accidental shell-style commands.

    :returns: Tuple of (return code, message). A missing executable yields
        exit code 127.
    """
    argv = _as_argv(command)

    _LOGGER.debug('"%s" -> exec argv %s with timeout %s', description, argv, timeout)

    if dry_run:
        return 0, "Dry run. No actions."

    return_code = 0
    message = ""
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,  # The output is decoded to a string
            shell=False,  # argv is executed directly; no shell interpolation
            check=True,  # raise CalledProcessError if non-zero exit code
            cwd=cwd,
            env=env,
        )
        return_code = result.returncode
        if result.stdout:
            message = f"📤 STDOUT:\n{result.stdout.strip()}"
    except subprocess.CalledProcessError as error:
        return_code = error.returncode
        if error.stderr:
            message = f"📥 STDERR:\n{error.stderr.strip()}"
    except FileNotFoundError as error:
        # Direct execution raises this; a shell would have exited 127.
        return_code = 127
        detail = error.filename or (command[0] if command else "command")
        message = f"📥 STDERR:\n{detail}: {error.strerror}"

    return return_code, message


def download_items(force: bool = False) -> None:
    """Download items for the community hub."""
    # URL of the YAML file
    url = ewc_hub_config.EWC_CLI_HUB_ITEMS_URL

    # Path to ~/.ewccli
    config_dir = ewc_hub_config.EWC_CLI_BASE_PATH
    config_dir.mkdir(parents=True, exist_ok=True)

    # Destination file
    item_file = ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH

    if item_file.exists() and not force:
        _LOGGER.debug(f"✅ Items file already exist at {item_file}. Skipping download.")
        return

    if force:
        _LOGGER.debug(
            f"✅ Items file already exist at {item_file}. Force enabled, redownloading it."
        )

    # Download the file
    try:
        # Add a timeout (e.g., 10 seconds)
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        item_file.write_text(response.text)
        _LOGGER.debug(f"Downloaded to: {item_file}")
        return
    except requests.Timeout:
        _LOGGER.error("⚠️ Request timed out.")
    except requests.RequestException as e:
        _LOGGER.error(f"❌ Failed to download file: {e}")
