#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""CLI EWC Hub: EWC Hub interaction items specific methods."""

import ipaddress
import os
import re
import shlex
import shutil
import socket
<<<<<<< HEAD
import json
import subprocess
import tempfile
=======
import sys
>>>>>>> b413540 (fix: keep sensitive item inputs out of JSON extra vars and mask them in logs (S-00))
import time
from pathlib import Path
from typing import Tuple, Optional, Dict

import requests
from openstack import connection

from ewccli.configuration import config as ewc_hub_config
from ewccli.utils import run_command_from_host
from ewccli.enums import Federee
from ewccli.commands.hub.hub_utils import github_repo_path_parts
from ewccli.commands.hub.hub_utils import replace_directory
from ewccli.commands.hub.hub_utils import validated_repo_path
from ewccli.backends.ansible.backend_ansible import AnsibleBackend
from ewccli.backends.ansible.backend_ansible import ansible_private_data_dir
from ewccli.logger import get_logger
from ewccli.secrets import build_safe_extra_vars
from ewccli.secrets import infer_secret_env_names

_LOGGER = get_logger(__name__)

ansible_backend = AnsibleBackend()

HUB_ENV_VARIABLES_MAP: Dict[str, Dict[str, str]] = {
    "os_network_name": {Federee.ECMWF.value: "", Federee.EUMETSAT.value: "private"},
    "os_subnet_name": {
        Federee.ECMWF.value: "",
        Federee.EUMETSAT.value: "private-subnet",
    },
    "os_subnet_cidr": {
        Federee.ECMWF.value: "192.168.1.0/24",
        Federee.EUMETSAT.value: "10.0.0.0/24",
    },
    "dns_domain": {
        Federee.ECMWF.value: "",
        Federee.EUMETSAT.value: "",
    },
}


def get_hub_item_env_variable_value(  # noqa: CCR001, C901
    hub_item_env_variables_map: Dict[str, Dict[str, str]],
    federee: str,
    tenant_name: str,
    variable_name: str,
    openstack_api: Optional[connection.Connection] = None,
) -> str:
    """
    Retrieve the value of a HUB_ENV_VARIABLES_MAP variable for a given federee.

    If the value is a string or list defined in HUB_ENV_VARIABLES_MAP, return it directly.
    If the value must be determined dynamically from the OpenStack client, query it.

    Args:
        hub_item_env_variables_map
        openstack_api: An authenticated OpenStack SDK client.
        federee (str): The federee key (e.g., Federee.ECMWF.value, Federee.EUMETSAT.value).
        tenant_name (str): tenant_name from config file created with ewc login.
        variable_name (str): The variable name to retrieve from HUB_ENV_VARIABLES_MAP.

    Returns:
        Any: The resolved value (string, list, etc.).

    Raises:
        KeyError: If the variable or federee entry does not exist.
        ValueError: If dynamic lookup fails.
    """
    os_network_name = "private"
    os_subnetwork_name = "private-subnet"

    # --- Handle dynamic lookups ---
    if variable_name == "os_network_name" and federee == Federee.ECMWF.value:
        if openstack_api:
            networks = list(openstack_api.network.networks())
            for net in networks:
                if "private" in net.name.lower():
                    os_network_name = net.name
            raise ValueError("No network containing 'private' found.")

    hub_item_env_variables_map["os_network_name"] = {
        Federee.ECMWF.value: os_network_name,
        Federee.EUMETSAT.value: "private",
    }

    if variable_name == "os_subnet_name" and federee == Federee.ECMWF.value:
        if openstack_api:
            networks = list(openstack_api.network.networks())
            for net in networks:
                if "private" in net.name.lower():
                    subnets = list(openstack_api.network.subnets(network_id=net.id))
                    if subnets:
                        os_subnetwork_name = subnets[0].name
            raise ValueError("No subnet found for network containing 'private'.")

    hub_item_env_variables_map["os_subnet_name"] = {
        Federee.ECMWF.value: os_subnetwork_name,
        Federee.EUMETSAT.value: "private-subnet",
    }

    if variable_name == "dns_domain":
        dns_domain = (
            f"{tenant_name}.{ewc_hub_config.FEDEREE_DNS_MAPPING[federee]}.ewcloud.host"
        )
        hub_item_env_variables_map["dns_domain"] = {
            federee: dns_domain,
        }

    # If not dynamic, return directly
    return hub_item_env_variables_map[variable_name][federee]


def check_github_repo_accessible(source: str) -> bool:
    """
    Check if a GitHub repository exists and is publicly accessible.

    Args:
        source (str): The full URL of the GitHub repository.

    Returns:
        bool: True if the repository is accessible, False otherwise.
    """
    parts = github_repo_path_parts(source)
    if parts is None:
        _LOGGER.error(f"❌ Not an HTTPS GitHub repository URL: [red]{source}[/red]")
        return False

    owner, repo = parts
    source = f"https://github.com/{owner}/{repo}"
    api_url = f"https://api.github.com/repos/{owner}/{repo}"

    try:
        response = requests.get(api_url, timeout=5)
        if response.status_code == 200:
            _LOGGER.info(f"✅ Repository is accessible: [blue]{source}[/blue]")
            return True
        elif response.status_code == 404:
            _LOGGER.error(f"❌ Repository not found: [red]{source}[/red]")
        else:
            _LOGGER.error(
                f"⚠️ Unexpected response ({response.status_code}) when checking: {source}"
            )
    except requests.RequestException as e:
        _LOGGER.error(f"🚨 Network error while accessing repository: {e}")

    return False


def _clone_repository(
    source: str,
    repo_name: str,
    command_path: str,
    repo_path: Path,
    force: bool,
    dry_run: bool,
) -> Tuple[int, str]:
    """Clone the item repository unless it already exists and force is False.

    :returns: Tuple of (return code, message).
    """
    if repo_path.exists() and not force:
        _LOGGER.info(
            f"📁 Main Repository {repo_name} already exists at {command_path}."
            " Skipping git clone."
        )
        return 0, ""

    _LOGGER.info(
        f"⬇️ Starting to clone the repository '{repo_name}' into {command_path}..."
    )
    git_command = ["git", "clone", "--", source, str(repo_path.resolve())]
    return run_command_from_host(
        description="git clone repository",
        command=git_command,
        cwd=command_path,
        dry_run=dry_run,
    )


def _checkout_ref(
    repo_path: Path,
    repo_name: str,
    ref: str,
    command_path: str,
    dry_run: bool,
) -> Tuple[int, str]:
    """Checkout the requested ref so the deployed code matches the item version.

    :returns: Tuple of (return code, message).
    """
    _LOGGER.info(f"🔒 Checking out ref '{ref}' for repository '{repo_name}'...")

    git_command = ["git", "-C", str(repo_path.resolve())]
    return_code, message = run_command_from_host(
        description="git fetch repository",
        command=git_command + ["fetch", "--tags", "--force", "origin"],
        cwd=command_path,
        dry_run=dry_run,
    )
    if return_code == 0:
        return_code, message = run_command_from_host(
            description=f"git checkout ref {ref}",
            command=git_command + ["checkout", "--force", ref, "--"],
            cwd=command_path,
            dry_run=dry_run,
        )

    if return_code != 0:
        return (
            return_code,
            f"Could not checkout ref '{ref}' for item repository"
            f" '{repo_name}'. Make sure the catalogue version matches a"
            f" tag, branch or commit of the repository.\n{message}",
        )

    return 0, f"🔒 Checked out ref '{ref}' for repository '{repo_name}'."


def _is_safe_git_ref(ref: Optional[str]) -> bool:
    """Check that a catalogue ref cannot be misread by Git.

    A leading dash would make Git parse the ref as a command-line option, and
    a NUL byte cannot be passed as a process argument. Git never allows ".."
    in a ref name (see git check-ref-format), and as a revision it denotes a
    range that cannot be checked out. A missing ref is safe, since nothing
    is checked out in that case.

    :param ref: Git ref (tag, branch or commit) taken from the catalogue.
    :returns: True if the ref is missing or can be safely passed to Git.
    """
    if not ref:
        return True
    return not ref.startswith("-") and "\x00" not in ref and ".." not in ref


def _preflight_repo_path(ref: Optional[str], repo_path: Path) -> str:
    """Validate the catalogue ref and repository path before touching disk.

    The caller is expected to pass a path built by
    ``resolve_item_cache_paths``; the checks here are defence in depth.

    :param ref: Git ref (tag, branch or commit) taken from the catalogue.
    :param repo_path: Repository working copy inside its cache directory.
    :returns: An error message, or an empty string when both are valid.
    """
    if not _is_safe_git_ref(ref):
        return "Invalid Git ref: expected a tag, branch or commit."

    try:
        if ".." in repo_path.parts:
            raise ValueError(f"'{repo_path}' must not contain '..'.")
        validated_repo_path(repo_path.parent, repo_path.name, repo_path.parent)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Invalid repository deployment path: {exc}"
    return ""


def _source_access_error(source: str) -> str:
    """Check that the item repository can be cloned.

    :param source: Git repository URL to clone.
    :returns: An error message, or an empty string when it is accessible.
    """
    if check_github_repo_accessible(source):
        return ""
    return f"The repository {source} is not accessible or does not exist."


def _clone_into(
    source: str, clone_path: Path, repo_name: str, force: bool, ref: Optional[str]
) -> Tuple[int, str]:
    """Clone the item into a directory and checkout the ref.

    :param source: Git repository URL to clone.
    :param clone_path: Directory to clone into, inside the item cache directory.
    :param repo_name: Repository directory name, used in messages.
    :param force: When False, an existing clone is reused instead of cloned.
    :param ref: Git ref (tag, branch or commit) to checkout after cloning.
    :returns: Tuple of (return code, message).
    """
    command_path = str(clone_path.parent)
    return_code, message = _clone_repository(
        source=source,
        repo_name=repo_name,
        command_path=command_path,
        repo_path=clone_path,
        force=force,
        dry_run=False,
    )

    if return_code == 0 and ref:
        return_code, message = _checkout_ref(
            repo_path=clone_path,
            repo_name=repo_name,
            ref=ref,
            command_path=command_path,
            dry_run=False,
        )

    return return_code, message


def _replace_clone(source: str, repo_path: Path, ref: Optional[str]) -> Tuple[int, str]:
    """Re-clone an existing working copy without losing it on failure.

    The new clone is made in a temporary sibling directory and only swapped
    in once clone and checkout both succeeded. On any failure the temporary
    directory is removed and the previous working copy is left untouched.

    :param source: Git repository URL to clone.
    :param repo_path: Validated, existing repository working copy.
    :param ref: Git ref (tag, branch or commit) to checkout after cloning.
    :returns: Tuple of (return code, message).
    """
    repo_name = repo_path.name
    staging_path = Path(
        tempfile.mkdtemp(prefix=f".{repo_name}.tmp-", dir=repo_path.parent)
    )
    try:
        return_code, message = _clone_into(
            source=source,
            clone_path=staging_path,
            repo_name=repo_name,
            force=True,
            ref=ref,
        )
        if return_code != 0:
            return return_code, message

        try:
            replace_directory(staging_path, repo_path)
        except (OSError, ValueError) as exc:
            return 1, f"Could not replace the existing clone of '{repo_name}': {exc}"
        return return_code, message
    finally:
        # Gone already after a successful swap; removed here on any failure.
        shutil.rmtree(staging_path, ignore_errors=True)


def _clone_and_checkout(
    source: str, repo_path: Path, force: bool, ref: Optional[str]
) -> Tuple[int, str]:
    """Clone the item into its validated cache directory and checkout the ref.

    :param source: Git repository URL to clone.
    :param repo_path: Validated repository working copy.
    :param force: When True, re-clone an existing working copy. It is only
        replaced once the new clone and checkout succeeded.
    :param ref: Git ref (tag, branch or commit) to checkout after cloning.
    :returns: Tuple of (return code, message).
    """
    _LOGGER.info("Git clone item...")
    ########################################################################
    # Git clone item to the correct path
    ########################################################################
    repo_path.parent.mkdir(parents=True, exist_ok=True)

    if force and repo_path.exists():
        return _replace_clone(source=source, repo_path=repo_path, ref=ref)

    return _clone_into(
        source=source,
        clone_path=repo_path,
        repo_name=repo_path.name,
        force=force,
        ref=ref,
    )


def git_clone_item(
    source: str,
    repo_path: Path,
    dry_run: bool = False,
    force: bool = False,
    ref: Optional[str] = None,
) -> Tuple[int, str]:
    """Git clone item and checkout the requested ref.

    :param source: Git repository URL to clone.
    :param repo_path: Repository working copy, as validated by
        ``resolve_item_cache_paths``. Its parent is the item cache directory.
    :param dry_run: When True, only the ref and path are validated: nothing
        is cloned, deleted or fetched.
    :param force: When True, clone again even if a working copy exists. The
        new clone is made in a temporary sibling directory and replaces the
        existing one only once clone and checkout succeeded, so a failure
        keeps the previous working copy.
    :param ref: Git ref (tag, branch or commit) to checkout after cloning.
        When provided, the repository is always brought to this ref, even
        when the clone itself is skipped because it already exists, so that
        different users deploying the same item version run the same code.
    :returns: Tuple of (return code, message).
    """
    ########################################################################
    # Prepare input for items
    ########################################################################
    # Side-effect-free checks run in dry-run mode too, so that a dry run
    # rejects the same catalogue values as a real deployment.
    error_message = _preflight_repo_path(ref, repo_path)
    if dry_run and not error_message:
        return 0, "Dry run: skipping git clone..."

    # Check the source before touching disk, so that an unreachable
    # repository never costs the user their existing working copy.
    error_message = error_message or _source_access_error(source)
    if error_message:
        return 1, error_message

    return _clone_and_checkout(source=source, repo_path=repo_path, force=force, ref=ref)


def wait_for_ssh_ready(
    ip_machine: str,
    port: int = ewc_hub_config.SSH_PORT,
    timeout_seconds: int = ewc_hub_config.SSH_READY_TIMEOUT_SECONDS,
    poll_interval_seconds: int = ewc_hub_config.SSH_READY_POLL_INTERVAL_SECONDS,
) -> bool:
    """
    Wait until sshd on a newly provisioned VM starts accepting connections.

    Newly provisioned VMs may need some time after boot before sshd takes in
    traffic. Poll the SSH port silently instead of letting Ansible fail loudly
    with alarming UNREACHABLE errors on the first attempts.

    Args:
        ip_machine: IP address of the machine to probe.
        port: SSH port to probe.
        timeout_seconds: Business-defined SSH connection timeout.
        poll_interval_seconds: Delay between two probes.

    Returns:
        bool: True when the SSH port accepts connections, False on timeout
        or when no IP address is available.
    """
    if not ip_machine:
        return False

    _LOGGER.info(
        f"⏳ Waiting for SSH on {ip_machine}:{port} to become ready"
        f" (timeout: {timeout_seconds}s)..."
    )

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((ip_machine, port), timeout=5):
                _LOGGER.info(f"✅ SSH on {ip_machine}:{port} is ready.")
                return True
        except OSError:
            time.sleep(poll_interval_seconds)

    _LOGGER.error(
        f"❌ SSH on {ip_machine}:{port} did not accept connections"
        f" within {timeout_seconds} seconds."
    )
    return False


_HOSTNAME_LABEL_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def normalize_ssh_host(host: str) -> str:
    """Validate an IP address or hostname and return its canonical form.

    :param host: IP address or DNS hostname of an SSH endpoint.
    :returns: Canonical IP address, or hostname without a trailing dot.
    :raises ValueError: If ``host`` is neither a valid IP address nor hostname.
    """
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        hostname = host[:-1] if host.endswith(".") else host
        labels = hostname.split(".")
        if (
            not hostname
            or len(hostname) > 253
            or any(not _HOSTNAME_LABEL_PATTERN.fullmatch(label) for label in labels)
        ):
            raise ValueError(
                f"'{host}' is not a valid IP address or hostname."
            ) from None
        return hostname


def _ssh_destination(username: str, ip_address: str) -> str:
    """Build an SSH user@host destination, bracketing IPv6 addresses.

    :param username: SSH user used for the connection.
    :param ip_address: IP address of the destination host.
    :returns: Destination string.
    :raises ValueError: If ``ip_address`` is not a valid IP address.
    """
    address = ipaddress.ip_address(ip_address)
    host = f"[{address}]" if address.version == 6 else str(address)
    return f"{username}@{host}"


def _proxy_jump_destination(username: str, jumphost: str) -> str:
    """Build the SSH ProxyJump destination for a jumphost.

    :param username: SSH user used on the jumphost.
    :param jumphost: IP address or hostname of the jumphost.
    :returns: Destination string, bracketing IPv6 addresses.
    :raises ValueError: If ``jumphost`` is not a valid IP address or hostname.
    """
    normalized = normalize_ssh_host(jumphost)
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        host = normalized
    else:
        host = f"[{address}]" if address.version == 6 else str(address)
    return f"{username}@{host}"


def _proxy_command(username: str, jumphost: str, ssh_private_key_path: str) -> str:
    """Build the SSH ProxyCommand that connects through a jumphost.

    OpenSSH does not forward the private key passed on the command line to
    the nested ssh process used by ProxyJump, so the key is passed explicitly.

    :param username: SSH user used on the jumphost.
    :param jumphost: IP address or hostname of the jumphost.
    :param ssh_private_key_path: Path of the SSH private key.
    :returns: ProxyCommand value reaching ``%h:%p`` through the jumphost.
    :raises ValueError: If ``jumphost`` is not a valid IP address or hostname.
    """
    destination = _proxy_jump_destination(username, jumphost)
    key = shlex.quote(ssh_private_key_path)
    return (
        f"ssh -i {key} -o BatchMode=yes"
        " -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"
        f" -W %h:%p {destination}"
    )


def ssh_command_via_jumphost(
    target_ip: str,
    jumphost: str,
    username: str,
    ssh_private_key_path: str,
) -> str:
    """Build an SSH login command reaching the VM through a jumphost.

    :param target_ip: IP address of the target VM.
    :param jumphost: IP address or hostname of the jumphost.
    :param username: SSH user used on the target VM and the jumphost.
    :param ssh_private_key_path: Path of the SSH private key.
    :returns: Shell-quoted SSH command using a ProxyCommand.
    :raises ValueError: If ``target_ip`` is not a valid IP address or
        ``jumphost`` is not a valid IP address or hostname.
    """
    proxy_command = _proxy_command(username, jumphost, ssh_private_key_path)
    destination = _ssh_destination(username, target_ip)
    return shlex.join(
        [
            "ssh",
            "-i",
            ssh_private_key_path,
            "-o",
            f"ProxyCommand={proxy_command}",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            destination,
        ]
    )


def _ssh_common_args(username: str, jumphost: str, ssh_private_key_path: str) -> str:
    """Build Ansible's SSH common arguments to jump through a jumphost.

    :param username: SSH user used on the jumphost.
    :param jumphost: IP address or hostname of the jumphost.
    :param ssh_private_key_path: Path of the SSH private key.
    :returns: Value for Ansible's ``ssh_common_args`` option.
    """
    proxy_command = _proxy_command(username, jumphost, ssh_private_key_path)
    return shlex.join(
        [
            "-o",
            f"ProxyCommand={proxy_command}",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
        ]
    )


def _ansible_cmdline(
    hosts_file_path: str,
    username: str,
    ssh_private_key_path: str,
    main_file_path: str,
    jumphost: Optional[str],
) -> list[str]:
    """Build the ansible-playbook command line for an item playbook.

    :param hosts_file_path: Path of the generated Ansible inventory.
    :param username: SSH user used on the deployed VM.
    :param ssh_private_key_path: Path of the SSH private key.
    :param main_file_path: Path of the item's main playbook.
    :param jumphost: Optional jumphost IP or hostname to reach the VM through.
    :returns: Command line arguments for ``ansible-playbook``.
    """
    cmdline = [
        "ansible-playbook",
        "-i",
        hosts_file_path,
        "-u",
        username,
        "--private-key",
        ssh_private_key_path,
    ]
    if jumphost:
        cmdline.extend(
            [
                "--ssh-common-args",
                _ssh_common_args(username, jumphost, ssh_private_key_path),
            ]
        )
    cmdline.append(main_file_path)
    return cmdline


def _run_ansible_attempts(  # noqa: CFQ002
    item: str,
    server_name: str,
    username: str,
    hosts_file_path: str,
    ssh_private_key_path: str,
    main_file_path: str,
    working_directory_path: str,
    extra_vars: str,
    env: Dict[str, str],
    private_data_dir: str,
    jumphost: Optional[str] = None,
    secret_env_names: Optional[Dict[str, str]] = None,
) -> int:
    """Run the item playbook, retrying on failure."""
    cmdline = _ansible_cmdline(
        hosts_file_path=hosts_file_path,
        username=username,
        ssh_private_key_path=ssh_private_key_path,
        main_file_path=main_file_path,
        jumphost=jumphost,
    )

    max_attempts = 5
    delay_seconds = 10  # wait between attempts

    for attempt in range(1, max_attempts + 1):
        _LOGGER.info(f"Running attempt {attempt}/{max_attempts}...")

        return_code = ansible_backend.run_ansible_live(
            working_directory_path=f"{working_directory_path}",
            description=" ".join(cmdline),
            host=server_name,
            cmdline=cmdline,
            extra_vars=extra_vars,
            env=env,
            private_data_dir=private_data_dir,
            secret_env_names=secret_env_names,
        )

        if return_code == 0:
            # Success
            _LOGGER.info(f"Attempt {attempt}/{max_attempts} succeeded.")
            return 0

        _LOGGER.warning(f"Attempt {attempt}/{max_attempts} failed")
        if attempt < max_attempts:
            _LOGGER.info(f"Retrying in {delay_seconds} seconds...")
            time.sleep(delay_seconds)
        else:
            _LOGGER.error(
                f"All attempts failed. EWC CLI could not install {item} Ansible Playbook item."
            )

    return 1


def wait_for_ssh_ready_via_jumphost(
    ip_machine: str,
    jumphost: str,
    username: str,
    ssh_private_key_path: str,
    timeout_seconds: int = ewc_hub_config.SSH_READY_TIMEOUT_SECONDS,
) -> bool:
    """Wait until the target VM SSH port is reachable through a jumphost.

    :param ip_machine: IP address of the target VM.
    :param jumphost: IP address or hostname of the jumphost.
    :param username: SSH user used on the target VM and the jumphost.
    :param ssh_private_key_path: Path of the SSH private key.
    :param timeout_seconds: How long to wait for the target SSH endpoint.
    :returns: True when SSH through the jumphost succeeds, False on timeout.
    """
    if not ip_machine or not jumphost:
        return False

    port = ewc_hub_config.SSH_PORT
    _LOGGER.info(
        f"⏳ Waiting for SSH on {ip_machine}:{port} through jumphost {jumphost}"
        f" (timeout: {timeout_seconds}s)..."
    )

    proxy_command = _proxy_command(username, jumphost, ssh_private_key_path)
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ProxyCommand={proxy_command}",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        f"Port={port}",
        "-i",
        ssh_private_key_path,
        "-l",
        username,
        ip_machine,
        "true",
    ]

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=10, check=False
            )
            if result.returncode == 0:
                _LOGGER.info(
                    f"✅ SSH on {ip_machine}:{port} through jumphost"
                    f" {jumphost} is ready."
                )
                return True
            _LOGGER.debug(
                f"SSH probe through jumphost {jumphost} failed: {result.stderr.strip()}"
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            _LOGGER.debug(f"SSH probe through jumphost {jumphost} failed: {error}")
        time.sleep(ewc_hub_config.SSH_READY_POLL_INTERVAL_SECONDS)

    _LOGGER.error(
        f"❌ SSH on {ip_machine}:{port} through jumphost {jumphost} did not"
        f" accept connections within {timeout_seconds} seconds."
    )
    return False


def _wait_for_ansible_ssh(
    item: str,
    ip_machine: str,
    jumphost: Optional[str],
    username: str,
    ssh_private_key_path: str,
) -> bool:
    """Wait until the SSH endpoint used by Ansible accepts connections.

    With a jumphost, both the jumphost and the target VM reached through it
    must be ready, since the VM's internal address is not directly reachable
    from the machine running ewccli.

    :param item: Item name used in the error message.
    :param ip_machine: IP address of the deployed VM.
    :param jumphost: Optional IP address or hostname of the jumphost.
    :param username: SSH user used on the target VM and the jumphost.
    :param ssh_private_key_path: Path of the SSH private key.
    :returns: True when the endpoint is reachable, False on timeout.
    """
    if jumphost:
        ready = wait_for_ssh_ready(jumphost)
        if not ready:
            _LOGGER.error(
                f"❌ Could not reach jumphost {jumphost}:"
                f"{ewc_hub_config.SSH_PORT} within"
                f" {ewc_hub_config.SSH_READY_TIMEOUT_SECONDS} seconds."
                f" EWC CLI could not install {item} Ansible Playbook item."
            )
        elif not wait_for_ssh_ready_via_jumphost(
            ip_machine, jumphost, username, ssh_private_key_path
        ):
            ready = False
            _LOGGER.error(
                f"❌ Could not reach target VM {ip_machine} through jumphost"
                f" {jumphost} within"
                f" {ewc_hub_config.SSH_READY_TIMEOUT_SECONDS} seconds."
                f" EWC CLI could not install {item} Ansible Playbook item."
            )
        return ready

    if not ip_machine or wait_for_ssh_ready(ip_machine):
        return True

    _LOGGER.error(
        f"❌ Could not reach target VM {ip_machine}:"
        f"{ewc_hub_config.SSH_PORT} within"
        f" {ewc_hub_config.SSH_READY_TIMEOUT_SECONDS} seconds."
        f" EWC CLI could not install {item} Ansible Playbook item."
    )
    return False


def _write_inventory(private_data_dir: str, server_name: str, ip_machine: str) -> str:
    """Write the Ansible inventory of the item VM.

    :param private_data_dir: Private ansible-runner directory owned by ewccli.
    :param server_name: Inventory group name (the VM name).
    :param ip_machine: IP address of the VM.
    :returns: Absolute path of the inventory file.
    """
    hosts_file_path = os.path.join(private_data_dir, "hosts.ini")
    inventory_content = f"[{server_name}]\n{ip_machine or ''}\n\n"
    _LOGGER.debug(f"Saving inventory to {hosts_file_path}:\n{inventory_content}")

    with open(hosts_file_path, "w") as f:
        f.write(inventory_content)
    return hosts_file_path


def run_ansible_item(  # noqa: CFQ002
    item: str,
    item_inputs: Optional[Dict[str, str]],
    server_name: str,
    ip_machine: str,
    username: str,
    main_file_path: str,
    requirements_file_path: str,
    working_directory_path: str,
    ssh_private_key_path: str,
    dry_run: bool = False,
    jumphost: Optional[str] = None,
    secret_env_names: Optional[Dict[str, str]] = None,
) -> int:
    """Run item based on Ansible Playbook."""
    if dry_run:
        return 0

    # Install roles
    ansible_backend.install_ansible_roles(
        requirements_path=requirements_file_path, dry_run=dry_run
    )

    # ansible_command = [
    #     f"ANSIBLE_HOST_KEY_CHECKING=False ansible-playbook -i {hosts_file_path} -u {username}"
    #     f" --private-key {ssh_private_key_path} {main_file_path}"
    # ]
    # return_code = ansible_backend.run_ansible(
    #     description="run ansible",
    #     command=ansible_command,
    #     cwd=f"{working_directory_path}",
    #     dry_run=dry_run
    # )

    env = {
        # "ANSIBLE_PRIVATE_KEY_FILE": ssh_private_key_path,
        "ANSIBLE_HOST_KEY_CHECKING": "False",  # Optional, disables host key prompt,
        "ANSIBLE_PORT": "2222",  # <- Set SSH port globally
        "ANSIBLE_PYTHON_INTERPRETER": "/usr/bin/python3",
        # "ANSIBLE_SSH_ARGS": "-o UserKnownHostsFile=/dev/null -o StrictHostKeyChecking=no",
    }
    if jumphost:
        env["ANSIBLE_SSH_COMMON_ARGS"] = _ssh_common_args(
            username, jumphost, ssh_private_key_path
        )

    _LOGGER.info(f"Deploying Ansible Playbook item {item}...")
    _LOGGER.info("⏳ This could take a few minutes, grab a beverage meanwhile...")

    # Sensitive inputs stay in the process environment. Only a lookup
    # expression is forwarded to Ansible, so the secret never appears in the
    # command line, the ansible-runner `args` file or the CLI logs.
    effective_secret_env_names = {
        **infer_secret_env_names(item_inputs),
        **(secret_env_names or {}),
    }
    extra_vars = build_safe_extra_vars(item_inputs, effective_secret_env_names)
    # Secret values already live in os.environ (where ansible-runner inherits
    # them). Do NOT copy them into `env`: ansible-runner writes `envvars` to a
    # plaintext file in its private data directory.

    # A freshly provisioned VM may need some time before sshd starts taking in
    # traffic. Wait for it silently instead of letting Ansible fail loudly on
    # the first attempts. An error is raised only when the business-defined
    # SSH connection timeout is reached.
    if not _wait_for_ansible_ssh(
        item, ip_machine, jumphost, username, ssh_private_key_path
    ):
        return 1

    # Runner files and the inventory live in a private directory owned by
    # ewccli; the item directory (possibly the user's own local source) is
    # only read.
    runner_parent = (
        ewc_hub_config.EWC_CLI_DEFAULT_PATH_OUTPUTS
        / ewc_hub_config.EWC_CLI_ANSIBLE_RUNNER_DIR_NAME
    )
    with ansible_private_data_dir(runner_parent) as private_data_dir:
        return _run_ansible_attempts(
            item=item,
            server_name=server_name,
            username=username,
            hosts_file_path=_write_inventory(private_data_dir, server_name, ip_machine),
            ssh_private_key_path=ssh_private_key_path,
            main_file_path=main_file_path,
            working_directory_path=working_directory_path,
            extra_vars=extra_vars,
            env=env,
            private_data_dir=private_data_dir,
            jumphost=jumphost,
            secret_env_names=effective_secret_env_names,
        )


def run_ansible_playbook_item(  # noqa: CFQ002
    item: str,
    server_name: str,
    username: str,
    main_file_path: str,
    requirements_file_path: str,
    working_directory_path: str,
    ip_machine: str,
    ssh_private_key_path: str,
    item_inputs: Optional[Dict[str, str]],
    dry_run: bool = False,
    jumphost: Optional[str] = None,
    secret_env_names: Optional[Dict[str, str]] = None,
) -> Tuple[int, str]:
    """Deploy Ansible item."""
    ansible_return_code = run_ansible_item(
        item=item,
        item_inputs=item_inputs,
        server_name=server_name,
        ip_machine=ip_machine,
        username=username,
        main_file_path=main_file_path,
        requirements_file_path=requirements_file_path,
        working_directory_path=working_directory_path,
        ssh_private_key_path=ssh_private_key_path,
        dry_run=dry_run,
        jumphost=jumphost,
        secret_env_names=secret_env_names,
    )

    if ansible_return_code != 0:
        return ansible_return_code, "⚠️ Ansible execution failed. Check errors above."

    return 0, "Ansible run successfully"
