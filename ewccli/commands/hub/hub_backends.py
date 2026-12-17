#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""CLI EWC Hub: EWC Hub interaction items specific methods."""

import re
import shutil
import socket
import sys
import json
import time
from pathlib import Path
from typing import Tuple, Optional, Dict
from urllib.parse import ParseResult, urlparse

import requests
from openstack import connection

from ewccli.configuration import config as ewc_hub_config
from ewccli.utils import run_command_from_host
from ewccli.enums import Federee
from ewccli.backends.ansible.backend_ansible import AnsibleBackend
from ewccli.logger import get_logger

_LOGGER = get_logger(__name__)

ansible_backend = AnsibleBackend()

# The GitHub accessibility probe must only ever call the GitHub API. A
# catalogue-controlled source is parsed and rebuilt from validated components
# instead of being rewritten with str.replace (SEC-07).
_GITHUB_API_HOSTS = frozenset({"github.com", "api.github.com"})
# Owner/repo names: no leading '-' or '.', no '..' component traversal.
_GITHUB_REPO_COMPONENT = re.compile(r"^(?![-.])(?!.*\.\.)[A-Za-z0-9._-]+$")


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


def _validate_github_url(parsed: ParseResult) -> None:
    """Reject anything that is not a plain, credential-free HTTPS GitHub URL."""
    if parsed.scheme != "https":
        raise ValueError("repository source must use https")
    if parsed.hostname not in _GITHUB_API_HOSTS:
        raise ValueError("repository source must be hosted on github.com")
    if ":" in parsed.netloc or "@" in parsed.netloc:
        raise ValueError("repository source must not contain a port or credentials")
    if parsed.query or parsed.fragment or parsed.params:
        raise ValueError("repository source must not contain query or fragment")


def _github_repo_path(parsed: ParseResult) -> Tuple[str, str]:
    """Extract a validated ``(owner, repo)`` pair from a parsed GitHub URL."""
    parts = [part for part in parsed.path.split("/") if part]
    if parsed.hostname == "api.github.com":
        if parts[:1] != ["repos"]:
            raise ValueError("repository source must point to a GitHub repository")
        parts = parts[1:]

    if len(parts) != 2:
        raise ValueError("repository source must be https://github.com/<owner>/<repo>")
    if not all(_GITHUB_REPO_COMPONENT.fullmatch(part) for part in parts):
        raise ValueError("invalid GitHub owner or repository name")
    return parts[0], parts[1]


def build_github_api_url(source: str) -> str:
    """Validate a git source and return its canonical GitHub API URL.

    Only plain HTTPS repository URLs on ``github.com``
    (``<owner>/<repo>``) or ``api.github.com``
    (``/repos/<owner>/<repo>``) are accepted. The URL is rebuilt from the
    validated path components, so credentials, query strings, fragments and
    arbitrary hosts can never reach ``requests.get`` or the logs.

    Raises:
        ValueError: if the source is not a supported GitHub repository URL.
    """
    normalized = source.strip().rstrip("/") if isinstance(source, str) else ""
    if normalized.endswith(".git"):
        normalized = normalized[:-4]

    parsed = urlparse(normalized)
    _validate_github_url(parsed)
    owner, repo = _github_repo_path(parsed)
    return f"https://api.github.com/repos/{owner}/{repo}"


def check_github_repo_accessible(source: str) -> bool:
    """
    Check if a GitHub repository exists and is publicly accessible.

    Args:
        source (str): The full URL of the GitHub repository.

    Returns:
        bool: True if the repository is accessible, False otherwise.
    """
    # Validate before any network I/O: a non-GitHub source is never requested.
    try:
        api_url = build_github_api_url(source)
    except ValueError:
        _LOGGER.error(
            "Refusing repository accessibility check: source is not a"
            " supported GitHub repository URL"
        )
        return False

    accessible = False
    try:
        response = requests.get(api_url, timeout=5)
    except requests.RequestException as exc:
        # Exception text usually repeats the request URL; log only its type.
        _LOGGER.error(
            "Network error while checking GitHub repository (%s)",
            type(exc).__name__,
        )
    else:
        if response.status_code == 200:
            _LOGGER.info("✅ Repository is accessible: %s", api_url)
            accessible = True
        elif response.status_code == 404:
            _LOGGER.error("❌ Repository not found: %s", api_url)
        else:
            _LOGGER.error(
                "⚠️ Unexpected response (%s) when checking GitHub repository",
                response.status_code,
            )
    return accessible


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
    a NUL byte cannot be passed as a process argument. A missing ref is safe,
    since nothing is checked out in that case.

    :param ref: Git ref (tag, branch or commit) taken from the catalogue.
    :returns: True if the ref is missing or can be safely passed to Git.
    """
    if not ref:
        return True
    return not ref.startswith("-") and "\x00" not in ref


def git_clone_item(
    source: str,
    repo_name: str,
    command_path: str,
    dry_run: bool = False,
    force: bool = False,
    ref: Optional[str] = None,
) -> Tuple[int, str]:
    """Git clone item and checkout the requested ref.

    :param source: Git repository URL to clone.
    :param repo_name: Name of the repository directory inside command_path.
    :param command_path: Directory the repository is cloned into.
    :param dry_run: When True, no action is performed.
    :param force: When True, delete an existing clone before cloning again.
    :param ref: Git ref (tag, branch or commit) to checkout after cloning.
        When provided, the repository is always brought to this ref, even
        when the clone itself is skipped because it already exists, so that
        different users deploying the same item version run the same code.
    :returns: Tuple of (return code, message).
    """
    ########################################################################
    # Prepare input for items
    ########################################################################
    if dry_run:
        return 0, "Dry run: skipping git clone..."

    if not _is_safe_git_ref(ref):
        return 1, "Invalid Git ref: expected a tag, branch or commit."

    _LOGGER.info("Git clone item...")
    ########################################################################
    # Git clone item to the correct path
    ########################################################################

    # Define the directory path for outputs
    dir_path = Path(command_path)

    # Create the directory if it doesn't exist
    dir_path.mkdir(parents=True, exist_ok=True)

    repo_path = Path(f"{command_path}/{repo_name}")

    if force and repo_path.exists():
        # Delete the folder and all its contents
        shutil.rmtree(repo_path)

    if not check_github_repo_accessible(source):
        _LOGGER.error("The repository is not accessible or does not exist.")
        sys.exit(1)

    return_code, message = _clone_repository(
        source=source,
        repo_name=repo_name,
        command_path=command_path,
        repo_path=repo_path,
        force=force,
        dry_run=dry_run,
    )

    if return_code == 0 and ref:
        return_code, message = _checkout_ref(
            repo_path=repo_path,
            repo_name=repo_name,
            ref=ref,
            command_path=command_path,
            dry_run=dry_run,
        )

    return return_code, message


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
) -> int:
    """Run the item playbook, retrying on failure."""
    ansible_command = [
        f"ansible-playbook -i {hosts_file_path} -u {username}"
        f" --private-key {ssh_private_key_path} {main_file_path}"
    ]

    max_attempts = 5
    delay_seconds = 10  # wait between attempts

    for attempt in range(1, max_attempts + 1):
        _LOGGER.info(f"Running attempt {attempt}/{max_attempts}...")

        return_code = ansible_backend.run_ansible_live(
            working_directory_path=f"{working_directory_path}",
            description=ansible_command[0],
            host=server_name,
            cmdline=[
                "ansible-playbook",
                "-i",
                hosts_file_path,
                "-u",
                username,
                "--private-key",
                ssh_private_key_path,
                main_file_path,
            ],
            extra_vars=extra_vars,
            env=env,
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
) -> int:
    """Run item based on Ansible Playbook."""
    if dry_run:
        return 0

    # Install roles
    ansible_backend.install_ansible_roles(
        requirements_path=requirements_file_path, dry_run=dry_run
    )

    # Create inventory file
    if not ip_machine:
        machine_ips = [""]
    else:
        machine_ips = [ip_machine]

    hosts_file_name = f"hosts-{item}.ini"
    hosts_file_path = f"{working_directory_path}/{hosts_file_name}"
    _LOGGER.debug(f"Saving {hosts_file_name} file to {hosts_file_path}")

    inventory_content = f"[{server_name}]\n"
    inventory_content += "\n".join(machine_ips) + "\n\n"
    _LOGGER.debug(f"Inventory content {inventory_content}")

    with open(hosts_file_path, "w") as f:
        f.write(inventory_content)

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

    _LOGGER.info(f"Deploying Ansible Playbook item {item}...")
    _LOGGER.info("⏳ This could take a few minutes, grab a beverage meanwhile...")

    if item_inputs:
        extra_vars = json.dumps(item_inputs)
    else:
        extra_vars = ""

    # A freshly provisioned VM may need some time before sshd starts taking in
    # traffic. Wait for it silently instead of letting Ansible fail loudly on
    # the first attempts. An error is raised only when the business-defined
    # SSH connection timeout is reached.
    if ip_machine and not wait_for_ssh_ready(ip_machine):
        _LOGGER.error(
            f"❌ Could not reach {ip_machine}:{ewc_hub_config.SSH_PORT} within"
            f" {ewc_hub_config.SSH_READY_TIMEOUT_SECONDS} seconds."
            f" EWC CLI could not install {item} Ansible Playbook item."
        )
        return 1

    return _run_ansible_attempts(
        item=item,
        server_name=server_name,
        username=username,
        hosts_file_path=hosts_file_path,
        ssh_private_key_path=ssh_private_key_path,
        main_file_path=main_file_path,
        working_directory_path=working_directory_path,
        extra_vars=extra_vars,
        env=env,
    )


def run_post_ansible_operations(
    item: str,
    command_path: str,
    repo_name: str,
    server_name: str,
    internal_ip_machine: str,
) -> None:
    """Run post ansible operation if something goes wrong."""
    hosts_file_name = f"hosts-{item}.ini"
    hosts_file_path = f"{command_path}/{repo_name}/{hosts_file_name}"

    inventory_content = f"[{server_name}]\n"
    inventory_content += "\n".join([internal_ip_machine]) + "\n\n"

    _LOGGER.debug(f"Post run inventory content {inventory_content}")

    with open(hosts_file_path, "w") as f:
        f.write(inventory_content)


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
    )

    if ansible_return_code != 0:
        return ansible_return_code, "⚠️ Ansible execution failed. Check errors above."

    return 0, "Ansible run successfully"
