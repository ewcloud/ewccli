#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025,2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""EWC CLI: VM interaction."""

from __future__ import annotations

import sys
import os
import time
from typing import Optional

from typing import Tuple, Dict, Any
from pydantic import BaseModel

import rich_click as click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box
from click import ClickException
from openstack import connection

from ewccli.configuration import config as ewc_hub_config
from ewccli.backends.openstack.backend_ostack import UNMANAGED_SERVER_DELETE_MESSAGE
from ewccli.backends.openstack.backend_ostack import OpenstackBackend
from ewccli.backends.openstack.backend_ostack import is_ewccli_managed
from ewccli.commands.commons import openstack_optional_options
from ewccli.commands.commons import openstack_error_hint
from ewccli.commands.commons import CommonBackendContext
from ewccli.commands.commons import login_options

from ewccli.commands.commons_infra import CreateServerInputs
from ewccli.commands.commons_infra import check_user_ssh_keys
from ewccli.commands.commons_infra import get_deployed_server_info, list_server_details
from ewccli.commands.commons_infra import create_server_command
from ewccli.commands.commons_infra import resolve_machine_ip
from ewccli.profile import ProfileStore
from ewccli.logger import get_logger

_LOGGER = get_logger(__name__)
_EWC_CLI_SLEEP_TIME = 30  # seconds

console = Console()

infra_context = click.make_pass_decorator(CommonBackendContext, ensure=True)


# Command Group
@click.group(name="infra")  # type: ignore[misc]
@infra_context  # type: ignore[misc]
@login_options
def ewc_infra_command(ctx: click.Context, profile: str) -> None:
    """EWC Infrastructure commands group."""
    store = ProfileStore()

    if profile:
        ctx.cli_profile = store.load(name=profile)
        _LOGGER.info(f"Using `{profile}` profile.")
    else:
        ctx.cli_profile = store.load(name=ewc_hub_config.EWC_CLI_DEFAULT_PROFILE_NAME)
        _LOGGER.info(f"Using `{ctx.cli_profile.profile}` profile.")

    federee = ctx.cli_profile.federee
    region = ctx.cli_profile.region
    application_credential_id = ctx.cli_profile.application_credential_id
    application_credential_secret = ctx.cli_profile.application_credential_secret
    ctx.openstack_backend = OpenstackBackend(
        application_credential_id=application_credential_id,
        application_credential_secret=application_credential_secret,
        auth_url=ewc_hub_config.EWC_CLI_SITE_MAP[federee][region],
    )


def list_server_table(servers: Dict[str, Any]) -> None:
    """List servers in a table with columns Name, Status, and Networks."""
    console = Console()

    table = Table(
        show_header=True,
        header_style="bold green",
        title="Openstack Servers",
        box=box.MINIMAL_DOUBLE_HEAD,
    )

    # Add columns
    table.add_column("Name", style="cyan", no_wrap=True)
    table.add_column("Status", style="magenta")
    table.add_column("Networks", style="yellow")
    table.add_column("Keypair", style="red")
    table.add_column("Flavor", style="yellow")

    # Add each server as a row
    for server_id, server_info in servers.items():
        name = str(server_info.get("name", ""))
        keypair = str(server_info.get("keypair", ""))
        status = str(server_info.get("status", ""))
        networks = str(server_info.get("networks", ""))
        flavor = str(server_info.get("flavor", ""))
        table.add_row(name, status, networks, keypair, flavor)

    console.print(table)


class ServerAuthConfig(BaseModel):  # type: ignore[misc]
    federee: Optional[str] = None
    region: Optional[str] = None
    auth_url: Optional[str] = None
    application_credential_id: Optional[str] = None
    application_credential_secret: Optional[str] = None


class ServerSSHConfig(BaseModel):  # type: ignore[misc]
    keypair_name: str
    ssh_public_key_path: Optional[str] = None
    ssh_private_key_path: Optional[str] = None


class ServerNetworkConfig(BaseModel):  # type: ignore[misc]
    external_ip: bool = False
    networks: Optional[Tuple[str, ...]] = None
    security_groups: Optional[Tuple[str, ...]] = None


class ServerCreateOptions(BaseModel):  # type: ignore[misc]
    image_name: Optional[str] = None
    flavour_name: Optional[str] = None
    dry_run: bool = False
    force: bool = False


@ewc_infra_command.command("create", help="Create server in Openstack.")  # type: ignore[misc]
@infra_context  # type: ignore[misc]
@openstack_optional_options
@click.option(  # type: ignore[misc]
    "--dry-run",
    envvar="EWC_CLI_DRY_RUN",
    default=False,
    is_flag=True,
    help="Simulate deployment without running.",
)
@click.option(  # type: ignore[misc]
    "--force",
    envvar="EWC_CLI_FORCE",
    is_flag=True,
    default=False,
    help="Force item recreation operation.",
)
@click.argument("server_name")  # type: ignore[misc]
def create_cmd(  # noqa: CFQ001, CCR001, C901, CFQ002
    ctx: click.Context,
    server_name: str,
    dry_run: bool,
    force: bool,
    keypair_name: str,
    federee: Optional[str] = None,
    region: Optional[str] = None,
    image_name: Optional[str] = None,
    flavour_name: Optional[str] = None,
    external_ip: Optional[bool] = None,
    networks: Optional[Tuple[str, str]] = None,
    security_groups: Optional[Tuple[str, str]] = None,
    root_volume: int = ewc_hub_config.ROOT_VOLUME_DEFAULT_SIZE,
    extra_volume: Optional[Tuple[str, str]] = None,
) -> None:
    """Show Server from Openstack."""
    ssh = ServerSSHConfig(
        keypair_name=keypair_name,
        ssh_public_key_path=ctx.cli_profile.ssh_public_key_path,
        ssh_private_key_path=ctx.cli_profile.ssh_private_key_path,
    )

    # No hub catalog here: an unspecified flag (None) means False.
    net = ServerNetworkConfig(
        external_ip=bool(external_ip),
        networks=networks,
        security_groups=security_groups,
    )

    opts = ServerCreateOptions(
        image_name=image_name, flavour_name=flavour_name, dry_run=dry_run, force=force
    )

    if opts.dry_run:
        _LOGGER.info("Dry run enabled...")

    cli_profile = ctx.cli_profile
    federee = cli_profile.federee
    region = cli_profile.region

    allowed_regions = ewc_hub_config.allowed_regions(federee)
    if region not in allowed_regions:
        raise ClickException(
            f"Region {region} is not available on {federee} side."
            f" The following regions are available: {allowed_regions}"
        )

    site_map = ewc_hub_config.EWC_CLI_SITE_MAP.get(federee)
    if site_map is None:
        raise ClickException(f"[Infra] Unknown federee '{federee}'.")

    auth_url = site_map.get(region)
    if auth_url is None:
        raise ClickException(
            f"[Infra] Unknown region '{region}' for federee '{federee}'."
        )

    auth = ServerAuthConfig(
        federee=federee,
        region=region,
        auth_url=auth_url,
        application_credential_id=cli_profile.application_credential_id,
        application_credential_secret=cli_profile.application_credential_secret,
    )

    # SSH keys always come from the profile (set via `ewc login`)
    ssh_public_key_path = ssh.ssh_public_key_path
    ssh_private_key_path = ssh.ssh_private_key_path

    check_user_ssh_keys(
        ssh_public_key_path=ssh_public_key_path,
        ssh_private_key_path=ssh_private_key_path,
    )

    _LOGGER.info(
        f"The server will be deployed on {federee} ({region}) side of the EWC."
    )

    #####################################################################################
    # Authenticate to Openstack
    #####################################################################################

    if dry_run:
        console.print(
            Panel(
                "Dry run: skipping OpenStack connection and exiting.",
                title="Info",
                style="green",
            )
        )
        sys.exit(0)

    try:
        # Step 1: Authenticate and initialize the OpenStack connection
        openstack_api = ctx.openstack_backend.connect(
            auth_url=auth.auth_url,
            application_credential_id=auth.application_credential_id,
            application_credential_secret=auth.application_credential_secret,
        )
    except Exception as op_error:
        raise ClickException(
            f"Could not connect to Openstack due to the following error: {op_error}"
            f"{openstack_error_hint(op_error)}"
        )

    server_inputs = CreateServerInputs.safe_create(
        server_name=server_name,
        keypair_name=keypair_name,
        external_ip=bool(external_ip),
        is_gpu=False,
        image_name=image_name,
        flavour_name=flavour_name,
        networks=networks,
        security_groups=security_groups,
        root_volume=root_volume,
        extra_volume=extra_volume,
    )

    if ssh_public_key_path is None:
        raise ClickException("[Create server] Missing ssh_public_key_path.")

    if ssh_private_key_path is None:
        raise ClickException("[Create server] Missing ssh_private_key_path.")

    os_status_code, os_message, outputs = create_server_command(
        openstack_backend=ctx.openstack_backend,
        openstack_api=openstack_api,
        federee=federee,
        region=region,
        server_inputs=server_inputs,
        ssh_public_key_path=ssh_public_key_path,
        ssh_private_key_path=ssh_private_key_path,
        dry_run=opts.dry_run,
        force=opts.force,
    )

    internal_ip_machine = outputs["internal_ip_machine"]
    external_ip_machine = outputs["external_ip_machine"]
    normalized_image_name = outputs["normalized_image_name"]

    username: Optional[str] = ewc_hub_config.EWC_CLI_IMAGES_USER.get(
        normalized_image_name
    )

    # If missing the mapping in the configuration is missing, so configuration file needs to be checked.
    if not username:
        console.print(
            Panel(
                f"[Ansible Item] username for {normalized_image_name} could not be identified.",
                title="Error",
                style="red",
            )
        )
        # Exit with a non-zero status
        sys.exit(1)

    if os_status_code != 0:
        raise ClickException(os_message)
    else:
        # Build the message
        message = "[bold blue]🚀 Deployment Complete[/bold blue]\n"
        message += (
            f"[bold]{server_name}[/bold] server has been successfully deployed.\n\n"
        )

        if not net.external_ip:
            if not external_ip_machine:
                initial_message_ip = (
                    "[bold yellow]⚠️ No external IP requested[/bold yellow]\n"
                )
            else:
                initial_message_ip = (
                    "[bold yellow]External IP already present[/bold yellow]\n"
                )
            message += f"{initial_message_ip}"
            message += (
                "You can log into the VM from another machine in your tenancy with:\n\n"
            )
        else:
            message += (
                "[bold blue]🔐 VM Login Info[/bold blue]\n"
                "You can log into the VM using:\n\n"
            )

        message += (
            f"[bold green]ssh -i [underline]{ssh_private_key_path}[/underline]"
            f" {username}@{external_ip_machine if external_ip_machine else internal_ip_machine}[/bold green]\n\n"
        )
        console.print(message)


@ewc_infra_command.command("show", help="Show Openstack server information.")  # type: ignore[misc]
@infra_context  # type: ignore[misc]
@click.argument("server_name")  # type: ignore[misc]
def show_cmd(  # noqa: CCR001, C901
    ctx: click.Context,
    server_name: str,
    federee: Optional[str] = None,
) -> None:
    """Show Server from Openstack."""
    federee = federee or ctx.cli_profile.federee

    try:
        # Step 1: Authenticate and initialize the OpenStack connection
        openstack_api = ctx.openstack_backend.connect()
    except Exception as op_error:
        raise ClickException(
            f"Could not connect to Openstack due to the following error: {op_error}"
            f"{openstack_error_hint(op_error)}"
        )

    try:
        # Find the server info by name
        server_info = openstack_api.get_server(name_or_id=server_name)
    except Exception as e:
        raise ClickException(
            f"Could not retrieve server {server_name} from Openstack due to: {e}"
            f"{openstack_error_hint(e)}"
        )

    if not server_info:
        click.echo(f"Server '{server_name}' not found.")
        return

    image = server_info.get("image") or {}
    image_id = image.get("id") if isinstance(image, dict) else None

    image_name: Optional[str] = None
    if image_id:
        try:
            image_info = openstack_api.image.find_image(image_id, ignore_missing=True)
            image_name = image_info.get("name") if image_info else None
        except Exception:
            _LOGGER.warning(
                f"Could not retrieve image {image_id} for server {server_name};"
                " continuing without image name."
            )
            image_name = None
    else:
        image_name = "N/A (booted from volume)"

    root_volume = None
    extra_volumes = []

    for att in server_info.attached_volumes:
        vol_id = att["id"]
        device = att.get("device") or "unknown"

        # # Skip root disk
        # if att.get("delete_on_termination", False):
        #     continue

        # Fetch real Cinder volume
        vol = openstack_api.block_storage.get_volume(vol_id)

        # Extract mount point from Cinder volume
        device = None
        if vol.attachments:
            device = vol.attachments[0].get("device") or "unknown"
        else:
            device = "unknown"

        is_root_nova = att.get("delete_on_termination", False)
        is_root_cinder = getattr(vol, "is_bootable", False)

        if is_root_nova and is_root_cinder:
            # Root disk
            root_volume = f"{vol.name or vol.id} [{vol.size}] (mount: {device})"
            continue

        extra_volumes.append(f"{vol.name or vol.id} [{vol.size}] (mount: {device})")

    vm_info = get_deployed_server_info(
        federee=federee,
        server_info=server_info,
        image_name=image_name,
        root_volume=root_volume,
        extra_volumes=extra_volumes,
    )

    list_server_details(vm_info)


@ewc_infra_command.command(name="list", help="List servers in Openstack.")  # type: ignore[misc]
@infra_context  # type: ignore[misc]
@click.option(  # type: ignore[misc]
    "--show-all",
    is_flag=True,
    default=False,
    envvar="EWC_CLI_INFRA_LIST_FORCE_ENABLED",
    show_default=True,
    help="List machines even if not created by the EWC CLI.",
)
def list_cmd(
    ctx: click.Context,
    federee: Optional[str] = None,
    show_all: bool = False,
) -> None:
    """List Servers from Openstack."""
    federee = federee or ctx.cli_profile.federee

    try:
        # Step 1: Authenticate and initialize the OpenStack connection
        openstack_api = ctx.openstack_backend.connect()
    except Exception as op_error:
        raise ClickException(
            f"Could not connect to Openstack due to the following error: {op_error}"
            f"{openstack_error_hint(op_error)}"
        )

    try:
        servers = ctx.openstack_backend.list_servers(
            conn=openstack_api, show_all=show_all, federee=federee
        )
    except Exception as e:
        raise ClickException(
            f"Could not retrieve server list from Openstack due to: {e}"
            f"{openstack_error_hint(e)}"
        )
    list_server_table(servers=servers)


class ServerDeleteOptions(BaseModel):  # type: ignore[misc]
    dry_run: bool = False
    force: bool = False


def _connect_for_delete(
    ctx: click.Context, auth: ServerAuthConfig
) -> connection.Connection:
    """Authenticate and open the OpenStack connection for a delete run."""
    try:
        return ctx.openstack_backend.connect(
            auth_url=auth.auth_url,
            application_credential_id=auth.application_credential_id,
            application_credential_secret=auth.application_credential_secret,
        )
    except Exception as op_error:
        raise ClickException(
            f"Could not connect to Openstack due to the following error: {op_error}"
            f"{openstack_error_hint(op_error)}"
        )


def _fetch_server_for_delete(
    openstack_api: connection.Connection, server_name: str
) -> Optional[Dict[str, Any]]:
    """Fetch the server to delete, or None when it does not exist."""
    try:
        server_info: Optional[Dict[str, Any]] = openstack_api.get_server(
            name_or_id=server_name
        )
        return server_info
    except Exception as e:
        raise ClickException(
            f"Could not retrieve server {server_name} due to: {e}"
            f"{openstack_error_hint(e)}"
        )


def _run_pre_delete_steps(
    openstack_backend: OpenstackBackend,
    openstack_api: connection.Connection,
    federee: Optional[str],
    server_name: str,
    server_info: Dict[str, Any],
    dry_run: bool,
) -> None:
    """Run pre-delete steps and abort the command when they fail."""
    try:
        if federee is None:
            raise ValueError("Missing federee in ServerAuthConfig")

        sc_pre, msg_pre = pre_delete_server(
            openstack_backend=openstack_backend,
            openstack_api=openstack_api,
            federee=federee,
            server_name=server_name,
            server_info=server_info,
            dry_run=dry_run,
        )
    except Exception as e:
        raise ClickException(
            f"Pre-delete steps failed for server {server_name} due to: {e}"
        )

    if sc_pre != 0:
        raise ClickException(msg_pre)

    _LOGGER.info(msg_pre)


def _delete_server_on_openstack(
    openstack_backend: OpenstackBackend,
    openstack_api: connection.Connection,
    server_name: str,
    opts: ServerDeleteOptions,
    server_info: Dict[str, Any],
) -> None:
    """Delete the server and log the backend result."""
    try:
        delete_result, delete_message = openstack_backend.delete_server(
            conn=openstack_api,
            server_name=server_name,
            force=opts.force,
            dry_run=opts.dry_run,
            server_info=server_info,
        )
    except Exception as e:
        raise ClickException(
            f"Could not delete server {server_name} from Openstack due to: {e}"
            f"{openstack_error_hint(e)}"
        )

    if not delete_result.success:
        raise ClickException(delete_message)

    _LOGGER.info(delete_message)


@ewc_infra_command.command(name="delete", help="Delete server in Openstack.")  # type: ignore[misc]
@click.option(  # type: ignore[misc]
    "--dry-run",
    is_flag=True,
    default=False,
    help="Simulate the operation without making any changes.",
)
@click.argument(  # type: ignore[misc]
    "server-name",
    type=str,
)
@click.option(  # type: ignore[misc]
    "--force",
    is_flag=True,
    default=False,
    envvar="EWC_CLI_INFRA_DELETE_FORCE_ENABLED",
    show_default=True,
    help="Force deletion of machines not created by the ewccli.",
)
@infra_context  # type: ignore[misc]
def delete_cmd(
    ctx: click.Context,
    server_name: str,
    dry_run: bool,
    force: bool,
    federee: Optional[str] = None,
    region: Optional[str] = None,
) -> None:
    """Delete VM from Openstack."""
    cli_profile = ctx.cli_profile
    federee = cli_profile.federee

    auth = ServerAuthConfig(
        federee=federee,
        region=region,
        auth_url=ctx.openstack_backend.auth_url,
        application_credential_id=cli_profile.application_credential_id,
        application_credential_secret=cli_profile.application_credential_secret,
    )

    opts = ServerDeleteOptions(dry_run=dry_run, force=force)

    # Step 1: Authenticate and initialize the OpenStack connection
    openstack_api = _connect_for_delete(ctx, auth)

    server_name = os.getenv("EWC_CLI_OS_SERVER_NAME") or server_name

    # Step 2: Fetch server_info
    server_info = _fetch_server_for_delete(openstack_api, server_name)

    # get_server returns None (without raising) when the server does not
    # exist. Without this guard, pre_delete_server would crash with
    # "'NoneType' object has no attribute 'get'" (e.g. CI cleanup after a
    # failed deploy that never created the VM).
    if not server_info:
        _LOGGER.warning(
            f"Server '{server_name}' not found in Openstack; nothing to delete."
        )
        return

    if not is_ewccli_managed(server_info) and not opts.force:
        raise ClickException(UNMANAGED_SERVER_DELETE_MESSAGE)

    # Step 3: Run pre-delete steps
    _run_pre_delete_steps(
        openstack_backend=ctx.openstack_backend,
        openstack_api=openstack_api,
        federee=auth.federee,
        server_name=server_name,
        server_info=server_info,
        dry_run=opts.dry_run,
    )

    # Step 4: Delete server
    _delete_server_on_openstack(
        openstack_backend=ctx.openstack_backend,
        openstack_api=openstack_api,
        server_name=server_name,
        opts=opts,
        server_info=server_info,
    )


def pre_delete_server(  # noqa: C901, CCR001, CFQ004, CFQ001
    openstack_backend: OpenstackBackend,
    openstack_api: connection.Connection,
    federee: str,
    server_name: str,
    server_info: Dict[str, Any],
    dry_run: bool = False,
) -> Tuple[int, str]:
    """Pre delete server steps:

    - detach floating IP
    - detach and delete extra volumes
    """
    if dry_run:
        return 0, "[Dry Run] skipping pre delete server steps..."

    _LOGGER.info("Pre delete server steps starting...")

    ############################################################
    # Resolve machine IPs
    ############################################################

    # Servers in ERROR state (or not yet booted) have no addresses:
    # there is no floating IP to detach, so skip IP resolution and
    # continue with the rest of the pre-delete steps (issue: VM in
    # ERROR state cannot be deleted).
    if not server_info.get("addresses"):
        _LOGGER.warning(
            f"Server {server_name} has no network addresses "
            "(it may be in ERROR state): skipping external IP detach."
        )
        external_ip_machine = None
    else:
        sc_resolve_ip, resolve_ip_message, resolve_ip_outputs = resolve_machine_ip(
            federee=federee, server_info=server_info
        )
        if sc_resolve_ip != 0:
            return 1, resolve_ip_message

        if resolve_ip_outputs is None:
            return 1, "[Pre delete server] No IPs identified."

        external_ip_machine = resolve_ip_outputs.get("external_ip_machine")
        internal_ip_machine = resolve_ip_outputs.get("internal_ip_machine")

        if not internal_ip_machine:
            return (
                1,
                f"[Pre delete server] internal_ip_machine {internal_ip_machine} is missing or empty",
            )

    ############################################################
    # Detach and release external IP (if present)
    ############################################################

    if external_ip_machine:
        _LOGGER.info(
            f"Detaching external IP {external_ip_machine} from server {server_name}"
        )

        detach_status, message = openstack_backend.remove_external_ip(
            conn=openstack_api, server=server_info, external_ip=external_ip_machine
        )

        time.sleep(_EWC_CLI_SLEEP_TIME - 15)

        if not detach_status[0]:
            return 1, message

        _LOGGER.info(message)

    ############################################################
    # Detach and delete extra volumes on the vm
    ############################################################

    # Get attached volumes from server_info
    attached_volumes = server_info.get("attached_volumes") or []
    attached_volume_ids = [v["id"] for v in attached_volumes]

    if not attached_volume_ids:
        _LOGGER.info("No volumes attached to this server.")
    else:
        _LOGGER.info(f"Server has {len(attached_volume_ids)} attached volumes.")

        volumes_to_process = []

        # Fetch each volume object and filter by metadata
        for vol_id in attached_volume_ids:
            vol = openstack_api.block_storage.get_volume(vol_id)

            if vol.metadata and vol.metadata.get("ewccli") == "true":
                if vol.metadata.get("server_name") == server_name:
                    volumes_to_process.append(vol)

        if volumes_to_process:
            _LOGGER.info(
                f"Found {len(volumes_to_process)} ewccli volumes to detach/delete"
            )

            server_id = server_info.get("id")
            if server_id is None:
                raise ValueError("server_info['id'] is missing")

            detach_result, deleted_ids, msg = (
                openstack_backend.detach_volumes_from_server(
                    conn=openstack_api,
                    server_id=server_id,
                    volumes=volumes_to_process,
                    attempts=2,
                    retry_delay_s=30,
                    wait_time_s=600,
                    dry_run=dry_run,
                )
            )

            if not detach_result.success:
                return 1, f"[Pre delete] Volume detach/delete failed: {msg}"

            _LOGGER.info(msg)

        else:
            _LOGGER.info("No ewccli volumes found for this server.")

    return 0, "Pre delete server steps finished successfully"
