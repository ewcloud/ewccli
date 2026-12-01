#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025, 2026 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Openstack backend methods."""

import re
import time
import sys
import os
from typing import Tuple, Optional, Any, Dict, List
from typing import Generator
from typing import cast

from collections import namedtuple
from pathlib import Path

import openstack
from openstack.network.v2.network import Network
from openstack.compute.v2.server import Server
from openstack.compute.v2.image import Image
from openstack.connection import Connection

from ewccli.logger import get_logger
from ewccli.enums import Federee
from ewccli.configuration import config as ewc_hub_config

_LOGGER = get_logger(__name__)

# Results.
# success   is True on success.
# changed   If successful, changed is True if the server was created,
#           and False if it already existed.
# failures  The number of server creation failures creating the server
ServerResult = namedtuple("ServerResult", "success changed failures")
KeyPairResult = namedtuple("KeyPairResult", "success changed")
ExtraVolumesResult = namedtuple("ExtraVolumesResult", "success changed")
AttachVolumesResult = namedtuple("AttachVolumesResult", "success changed")
DetachVolumesResult = namedtuple("DetachVolumesResult", "success changed")
ExternalIPResult = namedtuple("ExternalIPResult", "success changed")
NetworkResult = namedtuple("NetworkResult", "success changed")

_MAX_CHARACTERS_SERVER_NAME_OPENSTACK = 63


class OpenstackBackend:
    """Openstack backend class."""

    def __init__(
        self,
        application_credential_id: Optional[str] = None,
        application_credential_secret: Optional[str] = None,
        auth_url: Optional[str] = None,
    ):
        """
        Initialize the OpenStack backend.

        :param application_credential_id: OpenStack application credential ID.
        :param application_credential_secret: OpenStack application credential secret.
        :param auth_url: Openstack Auth URL
        """
        # Try loading from parameters or fall back to env vars
        self.credential_id = application_credential_id or os.getenv(
            "OS_APPLICATION_CREDENTIAL_ID"
        )
        self.credential_secret = application_credential_secret or os.getenv(
            "OS_APPLICATION_CREDENTIAL_SECRET"
        )
        self.auth_url = auth_url

    def connect(
        self,
        auth_url: Optional[str] = None,
        application_credential_id: Optional[str] = None,
        application_credential_secret: Optional[str] = None,
        app_version: str = "3",
        auth_type: str = "v3applicationcredential",
    ) -> openstack.connect:
        """Create connection to Openstack.

        :param auth_url: Openstack authorization URL
        :param application_credential_id: OpenStack Application Credential ID
        :param application_credential_secret: OpenStack Application Credential Secret
        :param auth_type: OpenStack authentication type

        """
        os_app_credential_id = application_credential_id or self.credential_id
        os_app_credential_secret = (
            application_credential_secret or self.credential_secret
        )
        os_auth_url = auth_url or self.auth_url

        os_connection = Connection(
            auth={
                "auth_url": os_auth_url,
                "application_credential_id": os_app_credential_id,
                "application_credential_secret": os_app_credential_secret,
            },
            auth_type=auth_type,
            # app_version=app_version
        )

        return os_connection

    def create_server(  # noqa: C901, CCR001, CFQ004, CFQ001, CFQ002
        self,
        conn: openstack.connection.Connection,
        server_name: str,
        image_name: str,
        flavour_name: str,
        networks: Optional[Tuple[str, ...]],
        keypair_name: str,
        sec_groups: Optional[Tuple[str, ...]],
        attempts: int = 1,
        retry_delay_s: int = 30,
        wait_time_s: int = 600,
        root_volume: int = ewc_hub_config.ROOT_VOLUME_DEFAULT_SIZE,
        dry_run: bool = False,
    ) -> Tuple[ServerResult, Optional[str], Dict[str, Any]]:
        """Create an OpenStack server.

        Automatically deletes and retries the creation process until a server is available.
        Once the creation attempts have been exhausted the function returns False.

        The server creation can fail, that's fatal for us. If the
        'wait' fails then we created a server and it failed for some reason.
        We delete the server and try again under these circumstances.

        :param conn: The OpenStack connection
        :param server_name: The server name
        :param image_name: The server instance base image
        :param flavour_name: The server flavour (type), i.e. 'c2.large'
        :param networks: list of networks for the VM (tuple)
        :param keypair_name: The OpenStack SSH key-pair to use (this must exist)
        :param sec_groups: list of security groups for the VM (tuple)
        :param attempts: The number of create attempts. If the server fails
                        this function uses this value to decide whether to try
                        ans create it.
        :param retry_delay_s: The delay between creation attempts.
        :param wait_time_s: The maximum period to wait (for creation or deletion).
        :boot_from_volume: If root disk is required and flavour doesn't set one.
        :param dry_run: Dry run.
        """
        if len(server_name) > _MAX_CHARACTERS_SERVER_NAME_OPENSTACK:
            _LOGGER.error(
                f"server_name cannot exceed {_MAX_CHARACTERS_SERVER_NAME_OPENSTACK},"
                " please select a shorter name"
            )
            sys.exit(1)

        # Do nothing if the server appears to exist
        server_info = conn.get_server(name_or_id=server_name)

        if server_info:
            # Yes!
            # Success, unchanged
            return (
                ServerResult(True, False, 0),
                f"{server_name} VM already exists on Openstack. No VM will be created.",
                server_info,
            )

        if dry_run and not server_info:
            return (
                ServerResult(True, False, 0),
                "Dry run on. No actions will be performed",
                {},
            )

        _LOGGER.info("⏳ This could take a few minutes, grab a coffee ☕️ meanwhile...")
        openstack_image_name = image_name
        image = conn.compute.find_image(openstack_image_name)

        if not image:
            return ServerResult(False, False, 0), f"Unknown image ({image_name})", {}

        flavour = conn.compute.find_flavor(flavour_name)

        if not flavour:
            for flavor in conn.compute.flavors():
                _LOGGER.info(
                    f"Name: {flavor.name}, ID: {flavor.id}, VCPUs: {flavor.vcpus}, RAM: {flavor.ram} MB"
                )

            return (
                ServerResult(False, False, 0),
                f"Unknown flavour ({flavour_name}). Check list above.",
                {},
            )

        security_group_names = []

        # Normalize sec_groups to a list[str]
        normalized_sec_groups: list[str] = (
            list(sec_groups) if sec_groups is not None else []
        )

        for security_group_name in normalized_sec_groups:
            sec_group_name = conn.get_security_group(security_group_name)

            if not sec_group_name:
                for sg in conn.network.security_groups():
                    _LOGGER.info(
                        f"Name: {sg.name}, ID: {sg.id}, Description: {sg.description or 'No description'}"
                    )
                return (
                    ServerResult(False, False, 0),
                    f"Unknown security group ({security_group_name}). Check list above.",
                    {},
                )

            security_group_names.append({"name": sec_group_name.name})

        network_info = []

        if networks:
            for network_name in networks:
                network = conn.network.find_network(network_name)

                if not network:
                    _LOGGER.error(f"Unknown network ({network_name})")

                    for network in conn.network.networks():
                        _LOGGER.info(f"Name: {network.name}, ID: {network.id}")

                    return (
                        ServerResult(False, False, 0),
                        f"Unknown network ({network_name})",
                        {},
                    )

                network_info.append({"uuid": network.id})

        # The number of times we had to re-create this server instance.
        num_create_failures = 0

        attempt = 1
        success = False
        new_server: Server = {}
        error_message = ""

        while not success and attempt <= attempts:
            _LOGGER.info(f"Creating {server_name} (attempt n.{attempt}/{attempts})...")

            try:
                # name – Something to name the server.
                # image – Image dict, name or ID to boot with. image is required unless boot_volume is given.
                # flavor – Flavor dict, name or ID to boot onto.
                # auto_ip – Whether to take actions to find a routable IP for the server. (defaults to True)
                # ips – List of IPs to attach to the server (defaults to None)
                # ip_pool – Name of the network or floating IP pool to get an address from. (defaults to None)
                # root_volume – Name or ID of a volume to boot from (defaults to None - deprecated,
                #   use boot_volume)
                # boot_volume – Name or ID of a volume to boot from (defaults to None)
                # terminate_volume – If booting from a volume, whether it should be deleted
                #    when the server is destroyed. (defaults to False)
                # volumes – (optional) A list of volumes to attach to the server
                # metadata – (optional) A dict of arbitrary key/value metadata to store for this server.
                #   Both keys and values must be <=255 characters.
                # files – (optional, deprecated) A dict of files to overwrite on the server upon boot.
                #   Keys are file names (i.e. /etc/passwd) and values are the file contents
                #   (either as a string or as a file-like object). A maximum of five entries is allowed,
                #   and each file must be 10k or less.
                # reservation_id – a UUID for the set of servers being requested.
                # min_count – (optional extension) The minimum number of servers to launch.
                # max_count – (optional extension) The maximum number of servers to launch.
                # security_groups – A list of security group names
                # userdata – user data to pass to be exposed by the metadata server
                #   this can be a file type object as well or a string.
                # key_name – (optional extension) name of previously created keypair
                #   to inject into the instance.
                # availability_zone – Name of the availability zone for instance placement.
                # block_device_mapping – (optional) A dict of block device mappings for this server.
                # block_device_mapping_v2 – (optional) A dict of block device mappings for this server.
                # nics – (optional extension) an ordered list of nics to be added to this server,
                #   with information about connected networks, fixed IPs, port etc.
                # scheduler_hints – (optional extension) arbitrary key-value pairs
                #   specified by the client to help boot an instance
                # config_drive – (optional extension) value for config drive either boolean, or volume-id
                # disk_config – (optional extension) control how the disk is partitioned
                #   when the server is created. possible values are ‘AUTO’ or ‘MANUAL’.
                # admin_pass – (optional extension) add a user supplied admin password.
                # wait – (optional) Wait for the address to appear as assigned to the server.
                #   Defaults to False.
                # timeout – (optional) Seconds to wait, defaults to 60. See the wait parameter.
                # reuse_ips – (optional) Whether to attempt to reuse pre-existing floating ips
                #   should a floating IP be needed (defaults to True)
                # network – (optional) Network dict or name or ID to attach the server to.
                #   Mutually exclusive with the nics parameter. Can also be a list of network names
                #   or IDs or network dicts.
                # boot_from_volume – Whether to boot from volume. ‘boot_volume’ implies True,
                #   but boot_from_volume=True with no boot_volume is valid and will create a volume
                #   from the image and use that.
                # volume_size – When booting an image from volume, how big should the created volume be?
                #    Defaults to 50.
                # nat_destination – Which network should a created floating IP be attached to,
                #   if it’s not possible to infer from the cloud’s configuration. (Optional, defaults to None)
                # group – ServerGroup dict, name or id to boot the server in.
                #   If a group is provided in both scheduler_hints and in the group param,
                #   the group param will win.
                #   (Optional, defaults to None)

                # Always boot from volume
                server = conn.compute.create_server(
                    name=server_name,
                    image_id=image.id,
                    flavor_id=flavour.id,
                    security_groups=security_group_names,
                    key_name=keypair_name,
                    networks=network_info,
                    # This is the key part for disk=0 flavors
                    block_device_mapping_v2=[
                        {
                            "boot_index": 0,
                            "uuid": image.id,
                            "source_type": "image",
                            "destination_type": "volume",
                            "volume_size": root_volume,
                            "delete_on_termination": True,
                        }
                    ],
                    metadata={"deployed": "ewccli"},
                )

                time.sleep(5)

            except openstack.exceptions.HttpException as ex:
                # Something wrong creating the server.
                # Nothing we can do here.
                return (
                    ServerResult(False, False, 0),
                    f"HttpException ({server_name}): {ex}",
                    {},
                )

            try:
                _LOGGER.info(f"Waiting for {server_name}...")
                new_server = conn.compute.wait_for_server(server, wait=wait_time_s)

            except openstack.exceptions.ResourceFailure:
                error_message = f"ResourceFailure ({server_name})"
            except openstack.exceptions.ResourceTimeout:
                error_message = f"ResourceTimeout/create ({server_name})"

            if new_server:
                success = True
            else:
                # Failed to create a server.
                # Count it.
                num_create_failures += 1

                _LOGGER.error(f"Failed ({server_name}) attempt no {attempt}.")

                # Delete the instance
                # (unless this is our last attempt)
                if attempt < attempts:
                    _LOGGER.info(f"Deleting... ({server_name})")
                    # Delete the instance
                    # and wait for it...
                    conn.compute.delete_server(server)

                    try:
                        conn.compute.wait_for_delete(server, wait=wait_time_s)
                    except openstack.exceptions.ResourceTimeout:
                        error_message = f"ResourceTimeout/delete ({server_name})"

                    _LOGGER.info(f"Pausing {retry_delay_s} seconds before retrying...")
                    time.sleep(retry_delay_s)
                attempt += 1

        # Set 'changed'.
        # If not successful this is ignored.
        if success:
            return (
                ServerResult(success, True, num_create_failures),
                f"Successfully created server {server_name}.",
                new_server,
            )
        else:
            return (
                ServerResult(success, True, num_create_failures),
                error_message,
                new_server,
            )

    def create_volumes(  # noqa: C901, CCR001, CFQ002
        self,
        conn: openstack.connection.Connection,
        base_name: str,
        volume_sizes: tuple[int, ...],
        volume_type: str | None = None,
        attempts: int = 1,
        retry_delay_s: int = 30,
        wait_time_s: int = 600,
        dry_run: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> tuple[ExtraVolumesResult, list[openstack.block_storage.v3.volume.Volume], str]:
        """
        Create multiple Cinder volumes with retry and wait logic.

        :param conn: OpenStack connection
        :param base_name: Base name for volumes (e.g. server name)
        :param volume_sizes: Tuple of sizes in GB
        :param volume_type: Optional Cinder volume type
        :param attempts: Retry attempts
        :param retry_delay_s: Delay between attempts
        :param wait_time_s: Max wait time for volume creation
        :param dry_run: Do not create anything
        :return: (ExtraVolumesResult, list of created volumes, message)
        """
        if dry_run:
            _LOGGER.info(
                f"[Dry Run] Would create extra volumes with sizes: {volume_sizes}"
            )
            return (
                ExtraVolumesResult(True, False),
                [],
                f"[Dry Run] Would create extra volumes with sizes: {volume_sizes}",
            )

        safe_metadata: Dict[str, Any] = metadata or {}

        attempt = 1
        error_message = ""
        final_metadata = {
            "ewccli": "true",
            "server_name": base_name,
            **safe_metadata,
        }
        created_volumes: List[Any] = []

        while attempt <= attempts:
            _LOGGER.info(f"Creating volumes (attempt {attempt}/{attempts})")
            created_volumes = []

            try:
                # Create all volumes
                for idx, size in enumerate(volume_sizes):
                    suffix = int(time.time())
                    vol_name = f"{base_name}-vol-{idx + 1}-{suffix}"
                    _LOGGER.info(f"Creating volume {vol_name} ({size} GB)")

                    vol = conn.block_storage.create_volume(
                        size=size,
                        name=vol_name,
                        volume_type=volume_type,
                        metadata=final_metadata,
                    )
                    created_volumes.append(vol)

                # Wait for all volumes to become available
                ready_volumes = []
                for vol in created_volumes:
                    _LOGGER.info(f"Waiting for volume {vol.name} to become available")
                    vol = conn.block_storage.wait_for_status(
                        vol,
                        status="available",
                        failures=["error"],
                        wait=wait_time_s,
                    )
                    ready_volumes.append(vol)

                return (
                    ExtraVolumesResult(True, True),
                    ready_volumes,
                    "Successfully created volumes.",
                )

            except Exception as ex:
                error_message = f"Volume creation failed: {ex}"
                _LOGGER.error(error_message)

                # Cleanup failed volumes
                for vol in created_volumes:
                    try:
                        _LOGGER.warning(f"Deleting failed volume {vol.name}")
                        conn.block_storage.delete_volume(vol, ignore_missing=True)
                    except Exception as cleanup_ex:
                        _LOGGER.error(
                            f"Failed to delete volume {vol.name}: {cleanup_ex}"
                        )

                if attempt < attempts:
                    _LOGGER.info(f"Retrying in {retry_delay_s} seconds…")
                    time.sleep(retry_delay_s)
                attempt += 1

        return (
            ExtraVolumesResult(False, False),
            [],
            error_message,
        )

    def list_volumes(
        self,
        conn: openstack.connection.Connection,
        metadata: Optional[Dict[str, str]] = None,
        name: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Any]:
        """
        List Cinder volumes filtered by metadata (default: ewccli=true).

        :param conn: OpenStack connection
        :param metadata: Extra metadata filters
        :param name: Optional name filter
        :param status: Optional status filter
        :return: List of matching volumes
        """

        # Default metadata filter
        base_metadata = {"ewccli": "true"}

        # Merge user-provided metadata
        if metadata:
            base_metadata.update(metadata)

        filters: Dict[str, Any] = {}

        filters = {
            "metadata": base_metadata,
        }

        if name:
            filters["name"] = name

        if status:
            filters["status"] = status

        # Query volumes
        return list(conn.block_storage.volumes(details=True, **filters))

    def delete_volumes(  # noqa: CCR001, CFQ002
        self,
        conn: openstack.connection.Connection,
        base_name: str | None = None,
        metadata: dict[str, str] | None = None,
        attempts: int = 1,
        retry_delay_s: int = 30,
        wait_time_s: int = 600,
        dry_run: bool = False,
    ) -> tuple[ExtraVolumesResult, list[openstack.block_storage.v3.volume.Volume], str]:
        """
        Delete Cinder volumes filtered by metadata (default: ewccli=true).

        :param conn: OpenStack connection
        :param base_name: Optional base name (e.g. server name)
        :param metadata: Extra metadata filters
        :param attempts: Retry attempts
        :param retry_delay_s: Delay between attempts
        :param wait_time_s: Max wait time for deletion
        :param dry_run: Do not delete anything
        :return: (ExtraVolumesResult, list of deleted volumes, message)
        """
        # Default metadata filter
        base_metadata = {"ewccli": "true"}

        # Add server-name if provided
        if base_name:
            base_metadata["server_name"] = base_name

        # Merge user metadata
        if metadata:
            base_metadata.update(metadata)

        # Find volumes
        volumes = list(conn.block_storage.volumes(details=True, metadata=base_metadata))

        if not volumes:
            return (
                ExtraVolumesResult(True, False),
                [],
                "No volumes matched the filters.",
            )

        if dry_run:
            _LOGGER.info(
                f"[Dry Run] Would delete {len(volumes)} volumes: {[v.name for v in volumes]}"
            )
            return (
                ExtraVolumesResult(True, False),
                [],
                f"[Dry Run] Would delete {len(volumes)} volumes",
            )

        deleted = []
        errors = []

        for vol in volumes:
            for attempt in range(1, attempts + 1):
                try:
                    conn.block_storage.delete_volume(vol, ignore_missing=True)
                    conn.block_storage.wait_for_delete(vol, wait=wait_time_s)
                    deleted.append(vol)
                    break
                except Exception as exc:
                    _LOGGER.warning(
                        f"Failed to delete volume {vol.name} (attempt {attempt}/{attempts}): {exc}"
                    )
                    if attempt < attempts:
                        time.sleep(retry_delay_s)
                    else:
                        errors.append((vol, str(exc)))

        success = len(errors) == 0

        msg = (
            f"Deleted {len(deleted)} volumes"
            if success
            else f"Deleted {len(deleted)} volumes, {len(errors)} failed"
        )

        return (
            ExtraVolumesResult(True if success else False, True if success else False),
            deleted,
            msg,
        )

    def attach_volumes_to_server(  # noqa: C901, CCR001, CFQ002
        self,
        conn: openstack.connection.Connection,
        server_id: str,
        volumes: list[openstack.block_storage.v3.volume.Volume],
        attempts: int = 1,
        retry_delay_s: int = 30,
        wait_time_s: int = 600,
        dry_run: bool = False,
    ) -> Tuple[AttachVolumesResult, List[Any], str]:
        """
        Attach multiple volumes to a server with retry and wait logic.

        :return: (AttachVolumesResult, list of attachments, message)
        """

        if dry_run:
            _LOGGER.info(
                f"[Dry Run] Would attach {len(volumes)} volumes to server {server_id}"
            )
            return (
                AttachVolumesResult(True, False),
                [],
                f"[Dry Run] Would attach {len(volumes)} volumes to server {server_id}",
            )

        attempt = 1
        error_message = ""
        attachments: List[Any] = []

        while attempt <= attempts:
            _LOGGER.info(
                f"Attaching volumes to server {server_id} (attempt {attempt}/{attempts})"
            )
            attachments = []

            try:
                # Create attachments
                for vol in volumes:
                    _LOGGER.info(
                        f"Creating attachment for volume {vol.name} ({vol.id})"
                    )
                    attachment = conn.compute.create_volume_attachment(
                        server=server_id,
                        volumeId=vol.id,
                    )
                    attachments.append(attachment)

                # Wait for all volumes to become in-use
                for vol in volumes:
                    _LOGGER.info(f"Waiting for volume {vol.name} to become in-use")
                    conn.block_storage.wait_for_status(
                        vol,
                        status="in-use",
                        failures=["error"],
                        wait=wait_time_s,
                    )

                return (
                    AttachVolumesResult(True, True),
                    attachments,
                    f"Successfully attached {len(volumes)} volumes to server {server_id}.",
                )

            except Exception as ex:
                error_message = f"Volume attachment failed: {ex}"
                _LOGGER.error(error_message)

                # Cleanup attachments
                for attachment in attachments:
                    try:
                        _LOGGER.warning(
                            f"Deleting failed attachment {attachment.id} for server {server_id}"
                        )
                        conn.compute.delete_volume_attachment(
                            attachment=attachment.id,
                            server=server_id,
                            ignore_missing=True,
                        )
                    except Exception as cleanup_ex:
                        _LOGGER.error(
                            f"Failed to delete attachment {attachment.id}: {cleanup_ex}"
                        )

                if attempt < attempts:
                    _LOGGER.info(f"Retrying in {retry_delay_s} seconds…")
                    time.sleep(retry_delay_s)

                attempt += 1

        return (
            AttachVolumesResult(False, False),
            [],
            error_message,
        )

    def detach_volumes_from_server(  # noqa: CCR001, CFQ002
        self,
        conn: openstack.connection.Connection,
        server_id: str,
        volumes: list[openstack.block_storage.v3.volume.Volume],
        attempts: int = 1,
        retry_delay_s: int = 30,
        wait_time_s: int = 600,
        dry_run: bool = False,
    ) -> tuple[DetachVolumesResult, list[str], str]:
        """
        Detach volumes from a server and delete them, with retry and wait logic.

        :return: (DetachVolumesResult, list of deleted volume IDs, message)
        """

        if dry_run:
            _LOGGER.info(
                f"[Dry Run] Would detach and delete {len(volumes)} volumes from server {server_id}"
            )
            return (
                DetachVolumesResult(True, False),
                [],
                f"[Dry Run] Would detach and delete {len(volumes)} volumes from server {server_id}",
            )

        attempt = 1
        error_message = ""
        deleted_volume_ids: list[str] = []

        while attempt <= attempts:
            _LOGGER.info(
                f"Detaching volumes from server {server_id} (attempt {attempt}/{attempts})"
            )
            deleted_volume_ids = []

            try:
                # 1. DETACH
                for vol in volumes:
                    _LOGGER.info(
                        f"Detaching volume {vol.name} ({vol.id}) from server {server_id}"
                    )

                    # Find attachment
                    attachments = conn.compute.volume_attachments(server_id)
                    attachment = next(
                        (a for a in attachments if a.volume_id == vol.id), None
                    )

                    if attachment:
                        conn.compute.delete_volume_attachment(
                            server_id,
                            attachment.id,
                            ignore_missing=True,
                        )

                    # Wait for detachment
                    _LOGGER.info(
                        f"Waiting for volume {vol.name} to return to 'available'"
                    )
                    conn.block_storage.wait_for_status(
                        vol,
                        status="available",
                        failures=["error"],
                        wait=wait_time_s,
                    )

                # 2. DELETE
                for vol in volumes:
                    _LOGGER.info(f"Deleting volume {vol.name} ({vol.id})")
                    conn.block_storage.delete_volume(vol, ignore_missing=True)

                    # Wait for deletion
                    conn.block_storage.wait_for_delete(vol, wait=wait_time_s)
                    deleted_volume_ids.append(vol.id)

                return (
                    DetachVolumesResult(True, True),
                    deleted_volume_ids,
                    f"Successfully detached and deleted {len(deleted_volume_ids)} volumes.",
                )

            except Exception as ex:
                error_message = f"Volume detach/delete failed: {ex}"
                _LOGGER.error(error_message)

                if attempt < attempts:
                    _LOGGER.info(f"Retrying in {retry_delay_s} seconds…")
                    time.sleep(retry_delay_s)

                attempt += 1

        return (
            DetachVolumesResult(False, False),
            [],
            error_message,
        )

    def find_latest_image(  # noqa: C901, CCR001, CFQ004
        self,
        conn: openstack.connection.Connection,
        prefix: str,
        federee: str,
        region: str,
    ) -> Optional[str]:
        """
        Select the latest matching image.
        """

        timestamp_re = r"\d{14}"

        gpu_image = ewc_hub_config.EWC_CLI_OS_GPU_IMAGES_SITE_MAP.get(federee, {}).get(
            region
        )

        def match_cpu_rocky(prefix: str, name: str) -> bool:
            if prefix.lower().startswith("rocky-8"):
                return bool(
                    re.match(
                        rf"^Rocky-8\.\d+-{timestamp_re}$",
                        name,
                        re.IGNORECASE,
                    )
                )

            if prefix.lower().startswith("rocky-9"):
                return bool(
                    re.match(
                        rf"^Rocky-9\.\d+-{timestamp_re}$",
                        name,
                        re.IGNORECASE,
                    )
                )

            return False

        def match_gpu_rocky(name: str) -> bool:
            return bool(
                re.match(
                    rf"^Rocky-9\.\d+-GPU-{timestamp_re}$",
                    name,
                    re.IGNORECASE,
                )
            )

        def match_cpu_ubuntu(prefix: str, name: str) -> bool:
            if prefix.lower() == "ubuntu-22.04":
                return bool(
                    re.match(
                        rf"^Ubuntu-22\.04-{timestamp_re}$",
                        name,
                        re.IGNORECASE,
                    )
                )

            if prefix.lower() == "ubuntu-24.04":
                return bool(
                    re.match(
                        rf"^Ubuntu-24\.04-{timestamp_re}$",
                        name,
                        re.IGNORECASE,
                    )
                )

            return False

        def match_gpu_ubuntu(name: str) -> bool:
            return name == gpu_image

        def is_image_match(name: str, prefix: str, region: str) -> bool:  # noqa: CFQ004
            if not name:
                return False

            # GPU images
            if gpu_image and prefix == gpu_image:
                if gpu_image.lower().startswith("rocky"):
                    return match_gpu_rocky(name)

                return match_gpu_ubuntu(name)

            # CPU Ubuntu
            if prefix.lower() in {"ubuntu-22.04", "ubuntu-24.04"}:
                return match_cpu_ubuntu(prefix, name)

            # CPU Rocky
            if prefix.lower().startswith(("rocky-8", "rocky-9")):
                return match_cpu_rocky(prefix, name)

            return False

        matches: list[Image] = [
            img
            for img in conn.compute.images()
            if is_image_match(name=img.name, prefix=prefix, region=region)
        ]

        if not matches:
            return None

        matches.sort(key=lambda img: img.created_at, reverse=True)
        return cast(str, matches[0].name)

    def check_server_inputs(  # noqa: C901, CCR001, CFQ004, CFQ002
        self,
        conn: openstack.connection.Connection,
        federee: str,
        region: str,
        image_name: Optional[str] = None,
        flavour_name: Optional[str] = None,
        networks: Optional[Tuple[str, ...]] = None,
        security_groups: Optional[Tuple[str, ...]] = None,
    ) -> Tuple[bool, str]:
        """Check server inputs before creating the server."""
        image = conn.compute.find_image(image_name)

        if not image:
            # CPU images are already a list[str]
            cpu_images = ewc_hub_config.EWC_CLI_CPU_IMAGES

            # GPU image is a single string, not a dict
            gpu_image = ewc_hub_config.EWC_CLI_GPU_IMAGES_SITE_MAP[federee][region]

            total_images: list[str] = cpu_images + [gpu_image]
            error_message = (
                f"❌ Unsupported OS image for the EWC CLI: {image_name}\n\n"
                f"🖥️ EWC Supported images (short names): [bold green]{', '.join(total_images)}[/bold green]\n"
                "➡️ Please choose one of the supported OS images in short names or full name for similar OS.\n"
                "You can find the full names here: [link=https://confluence.ecmwf.int/display/EWCLOUDKB/EWC+Virtual+Images+Available]https://confluence.ecmwf.int/display/EWCLOUDKB/EWC+Virtual+Images+Available[/link]"  # noqa: E501
            )

            return False, error_message

        if flavour_name:
            flavour = conn.compute.find_flavor(flavour_name)

            if not flavour:
                available_flavours = ", ".join(
                    f"{flavor.name} (ID: {flavor.id}, VCPUs: {flavor.vcpus}, RAM: {flavor.ram} MB)"
                    for flavor in conn.compute.flavors()
                )

                return (
                    False,
                    f"❌ Unknown flavour ({flavour_name}).\n"
                    f"Available flavours: [bold green]{available_flavours}[/bold green]",
                )

        if security_groups is not None:
            for security_group_name in security_groups:
                sec_group_name = conn.get_security_group(security_group_name)

                if not sec_group_name:
                    for sg in conn.network.security_groups():
                        _LOGGER.info(
                            f"Name: {sg.name}, ID: {sg.id}, Description: {sg.description or 'No description'}"
                        )
                    return (
                        False,
                        f"Unknown security group ({security_group_name}). Check list above.",
                    )

        selected_networks = []

        if networks:
            for network in networks:
                selected_networks.append(network)

        for network_selected in selected_networks:
            network = conn.network.find_network(network_selected)

            if not network:
                _LOGGER.error(f"Unknown network ({network_selected})")

                for network in conn.network.networks():
                    _LOGGER.info(f"Name: {network.name}, ID: {network.id}")

                return False, f"Unknown network ({network_selected})"

        return True, ""

    def list_servers(  # noqa: CCR001, C901
        self,
        conn: openstack.connection.Connection,
        show_all: bool = False,
        federee: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List all OpenStack servers."""
        if show_all:
            _LOGGER.info("--show-all is enabled.")
        else:
            _LOGGER.info(
                "Listing only VMs created with EWC CLI. If you want to see all VMs, use --show-all flag."
            )

        # List all servers
        servers: Dict[str, Any] = {}

        # Build a dict of image IDs to image names
        image_map = {image.id: image.name for image in conn.compute.images()}

        for server in conn.compute.servers():
            if (
                not (
                    server.metadata.get("deployed")
                    and server.metadata.get("deployed") == "ewccli"
                )
                and not show_all
            ):
                continue

            image_id = server.image.get("id") if server.image else None
            image_name = image_map.get(image_id, "N/A") if image_id else "N/A"

            addresses = server.get("addresses") or {}
            network_ip = {}

            if federee == Federee.EUMETSAT.value:
                if "private" in addresses:
                    for c in addresses.get("private", []):
                        if c.get("OS-EXT-IPS:type"):
                            ip_type = c["OS-EXT-IPS:type"]
                            network_ip[f"private-{ip_type}"] = c.get("addr")

                if "manila-network" in addresses:
                    for c in addresses.get("manila-network", []):
                        network_ip["sfs-manila-network"] = c.get("addr")

            if federee == Federee.ECMWF.value:
                for address, address_v in addresses.items():
                    network_ip[f"{address}"] = [v.get("addr") for v in address_v]

            if federee:
                networks = "\n".join([f"{n} ({v})" for n, v in network_ip.items()])
            else:
                networks = "\n".join([n for n in server.addresses])  # noqa: C416

            sec_groups = getattr(server, "security_groups") or []

            servers[server.id] = {
                "name": server.name,
                "status": server.status,
                "flavor": server.flavor["original_name"],
                "image": image_name,
                "networks": networks,
                "security-groups": ",".join(sg.get("name") for sg in sec_groups),
                "keypair": server.key_name,
                "id": server.id,
            }

            _LOGGER.debug(f"{server.name} ({server.status}) - {server.id}")

        return servers

    def delete_server(  # noqa: CFQ004
        self,
        conn: openstack.connection.Connection,
        server_name: str,
        force: bool = False,
        wait_time_s: int = 600,
        dry_run: bool = False,
    ) -> Tuple[ServerResult, str]:
        """Delete an OpenStack server.

        :param conn: The OpenStack connection
        :param server_name: The server name
        :param force: if enabled, also machine not created with the CLI will be deleted.
        :param wait_time_s: The maximum period to wait (for creation or deletion).
        :returns: False on failure
        """
        if dry_run:
            _LOGGER.warning(f"Dry run enabled. {server_name} won't be deleted.")
            return (
                ServerResult(True, False, 0),
                f"Dry run enabled. {server_name} won't be deleted.",
            )

        if force:
            _LOGGER.info("--force is enabled.")

        _LOGGER.info(f"Deleting... ({server_name})")

        # Verify if the server exists
        server_info = conn.get_server(name_or_id=server_name)

        if not server_info:
            return (
                ServerResult(True, False, 0),
                f"{server_name} VM doesn't exist on Openstack! No VM to delete.",
            )

        if not server_info.metadata.get("deployed") and not force:
            return (
                ServerResult(True, False, 0),
                "The VM was not created with ewccli therefore is not deleted automatically with this command."
                " Use --force if you want to delete it anyway.",
            )

        # Delete the instance and wait for the deletion to complete.
        try:
            conn.compute.delete_server(server_info)
            conn.compute.wait_for_delete(server_info, wait=wait_time_s)
        except openstack.exceptions.ResourceTimeout:
            return (
                ServerResult(False, False, 1),
                f"ResourceTimeout/delete ({server_name})",
            )
        except openstack.exceptions.SDKException as ex:
            return (
                ServerResult(False, False, 1),
                f"Failed to delete ({server_name}) due to: {ex}",
            )

        return ServerResult(True, True, 0), f"({server_name}) deleted successfully."

    def remove_external_ip(
        self,
        conn: openstack.connection.Connection,
        server: Server,
        external_ip: str,
    ) -> Tuple[ExternalIPResult, str]:
        """Detach and release external IP from the machine."""
        try:
            ports = list(conn.network.ports(device_id=server.id))
            server_port = next((port for port in ports if port.id), None)
            if server_port is None:
                return (
                    ExternalIPResult(False, False),
                    f"No port found for server {server.name}.",
                )

            floating_ips = list(conn.network.ips(port_id=server_port.id))
            fip = (
                next(
                    (
                        ip
                        for ip in floating_ips
                        if ip.floating_ip_address == external_ip
                    ),
                    None,
                )
                if external_ip
                else next(iter(floating_ips), None)
            )
            if fip is None:
                return (
                    ExternalIPResult(False, False),
                    f"No floating IP ({external_ip}) found on port {server_port.id}.",
                )

            _LOGGER.debug(
                f"Found floating IP {fip.floating_ip_address} on port {server_port.id}"
            )

            # 1. Detach floating IP from the port
            conn.network.update_ip(fip, port_id=None)
            _LOGGER.info(
                f"Floating IP ({fip.floating_ip_address}) detached from the machine."
            )

            # 2. Release (delete) the floating IP
            conn.network.delete_ip(fip, ignore_missing=True)
            _LOGGER.info(
                f"Floating IP ({fip.floating_ip_address}) released back to the pool."
            )

        except openstack.exceptions.SDKException as e:
            error_msg = f"Floating IP ({external_ip}) not detached/released due to: {e}"
            _LOGGER.error(error_msg)
            return ExternalIPResult(False, False), error_msg

        return_value = (
            ExternalIPResult(True, True),
            f"Finished detaching {external_ip} successfully.",
        )
        return return_value

    def _resolve_external_network(
        self,
        conn: openstack.connection.Connection,
        federee: str,
    ) -> Network:
        """Resolve the network used to allocate floating IPs.

        The configured external network name is preferred. Tenant projects
        may expose additional external-marked networks (e.g. the manila/SFS
        network): those are never used because a floating IP allocated on
        them is not internet reachable (issue #194).

        :param conn: The OpenStack connection
        :param federee: The federee (e.g. "EUMETSAT", "ECMWF")
        :returns: The external Network to allocate floating IPs from
        """
        configured_name = ewc_hub_config.DEFAULT_EXTERNAL_NETWORK_MAP.get(federee)

        if configured_name:
            network = conn.network.find_network(configured_name)
            if network:
                return network

        candidates = [
            net
            for net in conn.network.networks(is_router_external=True)
            if not any(k in net.name.lower() for k in ("manila", "sfs"))
        ]

        if not candidates:
            raise openstack.exceptions.NotFoundException(
                f"No external network found for federee {federee} "
                f"(configured name: {configured_name})."
            )

        _LOGGER.warning(
            f"External network '{configured_name}' not found, "
            f"using external network '{candidates[0].name}' instead."
        )
        return candidates[0]

    def _get_server_port(
        self,
        conn: openstack.connection.Connection,
        server: Server,
        network_name: str,
    ) -> Any:
        """Return the server port attached to the given network.

        Servers can have several ports (e.g. the manila/SFS network):
        the floating IP must be attached to the port of the private
        network, not simply to the first port found (issue #194).

        :param conn: The OpenStack connection
        :param server: Server object
        :param network_name: Name of the network the port must belong to
        :returns: The matching Port
        :raises openstack.exceptions.NotFoundException: if the network or a
            port on that network cannot be found
        """
        ports = list(conn.network.ports(device_id=server.id))
        if not ports:
            raise openstack.exceptions.NotFoundException(
                f"No port found for server {server.name}."
            )

        network = conn.network.find_network(network_name)
        if not network:
            raise openstack.exceptions.NotFoundException(
                f"Network '{network_name}' not found for server {server.name}."
            )

        port = next((p for p in ports if p.network_id == network.id), None)
        if port is None:
            raise openstack.exceptions.NotFoundException(
                f"No port on network '{network_name}' found for server {server.name}."
            )
        return port

    def add_external_ip(  # noqa: CFQ004, CCR001, C901
        self,
        conn: openstack.connection.Connection,
        server: Server,
        federee: str,
        dry_run: bool = False,
    ) -> Tuple[ExternalIPResult, str, Optional[str]]:
        """Add external IP to the machine.

        :param conn: The OpenStack connection
        :param server: Server object
        """
        # Check if the VM has already a floating IP
        networks_ips = {}

        if dry_run:
            return ExternalIPResult(True, False), "Dru Run. No actions.", None

        _LOGGER.info(
            f"Adding Floating IP to {server.name} server. This can take some minutes ☕️..."
        )

        if "addresses" not in server:
            return (
                ExternalIPResult(False, False),
                "addresses key is missing in server_info.",
                None,
            )

        default_network = ewc_hub_config.DEFAULT_NETWORK_MAP.get(federee)
        if federee == Federee.ECMWF.value:
            private_network_name = next(
                (
                    network.name
                    for network in self.list_networks(conn=conn)
                    if default_network and default_network in (network.name or "")
                ),
                None,
            )
            if private_network_name is None:
                return (
                    ExternalIPResult(False, False),
                    f"No network matching '{default_network}' found for {federee}.",
                    None,
                )
        else:
            private_network_name = default_network

        if not private_network_name:
            return (
                ExternalIPResult(False, False),
                f"No default network configured for {federee}.",
                None,
            )

        addresses = server["addresses"].get(private_network_name, [])
        if not addresses:
            return (
                ExternalIPResult(False, False),
                f"No addresses found on network '{private_network_name}' for server {server.name}.",
                None,
            )

        for c in addresses:
            if c.get("OS-EXT-IPS:type"):
                networks_ips[c["OS-EXT-IPS:type"]] = c.get("addr")

        if "floating" in networks_ips:
            floating_ip = networks_ips["floating"]
            return (
                ExternalIPResult(True, False),
                f"{server.name} machine already has floating IP {floating_ip}.",
                floating_ip,
            )

        try:
            network = self._resolve_external_network(conn=conn, federee=federee)

            # Only reuse floating IPs allocated on the external network:
            # a DOWN floating IP on the manila/SFS network is not
            # internet reachable (issue #194).
            floating_ips = list(
                conn.network.ips(status="DOWN", floating_network_id=network.id)
            )

            floating_ip = next(iter(floating_ips), None) or conn.network.create_ip(
                floating_network_id=network.id
            )

            server_port = self._get_server_port(
                conn=conn, server=server, network_name=private_network_name
            )

            updated_fip = conn.network.update_ip(floating_ip, port_id=server_port.id)

            if not getattr(updated_fip, "port_id", None):
                raise openstack.exceptions.SDKException(
                    f"Floating IP {floating_ip.floating_ip_address} was not "
                    f"associated to any port of server {server.name}."
                )

        except openstack.exceptions.SDKException as e:
            return (
                ExternalIPResult(False, False),
                f"Floating IP was not attached to VM {server.name} due to: {e}",
                None,
            )

        return (
            ExternalIPResult(True, True),
            f"✅ Floating IP {floating_ip.floating_ip_address} assigned to server {server.name}",
            floating_ip,
        )

    def list_networks(
        self,
        conn: openstack.connection.Connection,
    ) -> Generator[Network, None, None]:
        """
        List all networks accessible via the OpenStack connection.
        """
        networks: Generator[Network] = (
            conn.network.networks()
        )  # returns a generator of Network objects
        return networks

    def remove_network(  # noqa: CFQ004
        self, conn: openstack.connection.Connection, server: Server, network_name: str
    ) -> NetworkResult:
        """Add network to the machine.

        :param conn: The OpenStack connection
        :param server: Server object
        :param network_name: name of the network
        """
        # Get the network object
        # List all interfaces (ports) attached to the server
        interfaces = list(conn.compute.server_interfaces(server))
        # Iterate over interfaces and detach the one you want
        detached = False

        for iface in interfaces:
            network = conn.network.get_network(iface.net_id)

            if network.name == network_name:
                try:
                    conn.compute.delete_server_interface(server, iface.port_id)
                    _LOGGER.debug(
                        f"✅ Detached network {network.name} from server {server.name}"
                    )
                    detached = True
                    return NetworkResult(True, True)

                except Exception as e:
                    _LOGGER.error(
                        f"Network {network_name} not attached to VM {server.name} due to: {e}"
                    )
                    return NetworkResult(False, False)

        if not detached:
            _LOGGER.warning(f"{network_name} not found for server {server.name}")
            return NetworkResult(True, False)

        return NetworkResult(False, False)

    @staticmethod
    def ssh_key_matches_openstack(public_key_path: str, keypair: Any) -> bool:
        """
        Check whether the local SSH public key matches the OpenStack keypair.

        Args:
            public_key_path: Path to the local SSH public key.
            keypair: keypair retrieved from OpenStack

        Returns:
            True if the keys match, False otherwise.
        """
        # Ensure local key exists
        pub_path = Path(public_key_path)
        if not pub_path.is_file():
            raise ValueError(f"SSH public key not found at: {public_key_path}")

        # Read local public key
        with open(public_key_path, "r") as f:
            local_key = " ".join(f.read().strip().split()[:2])

        # Retrieve keypair from OpenStack (dict access, not attribute access)
        openstack_key_raw = keypair.public_key
        if openstack_key_raw is None:
            raise ValueError("OpenStack keypair does not contain 'public_key'")

        openstack_key = " ".join(str(openstack_key_raw).strip().split()[:2])

        return local_key == openstack_key

    def create_keypair(  # noqa: CCR001, CFQ004
        self,
        conn: openstack.connection.Connection,
        keypair_name: str,
        public_key_path: str,
        dry_run: bool = False,
    ) -> Tuple[KeyPairResult, str]:
        """Create Keypair from SSH Public key.

        :param conn: The OpenStack connection
        :param keypair_name: The keypair name
        :param public_key_path: Path to the public_key_path
        """
        if dry_run:
            _LOGGER.debug(f"[Dry Run] Would create keypair '{keypair_name}'.")
            return (
                KeyPairResult(True, False),
                f"[Dry Run] Would create keypair '{keypair_name}'.",
            )

        # Step: Upload the public key
        with open(Path(public_key_path), "r") as key_file:
            public_key = key_file.read()

        # Check if the key already exists
        existing_key = conn.compute.find_keypair(keypair_name)

        if existing_key:
            match = self.ssh_key_matches_openstack(
                public_key_path=public_key_path, keypair=existing_key
            )

            if not match:
                return (
                    KeyPairResult(False, False),
                    f"keypair ({keypair_name}) selected from OpenStack doesn't match"
                    f" the SSH public key at: {public_key_path}."
                    "\nPlease make sure you have the correct SSH keys or you won't be"
                    " able to login to the VM."
                    "\nAlternatively, provide another name with the flag `--keypair-name`"
                    " to create a new key keypair."
                    f"\nOr use --force to remove the existing keypair {keypair_name}"
                    " and let the EWCCLI recreate it with the SSH keys you have.",
                )
            else:
                return (
                    KeyPairResult(True, False),
                    f"Keypair '{keypair_name}' already exists on Openstack."
                    " Using this key to deploy the VM.",
                )
        else:
            try:
                conn.compute.create_keypair(
                    name=keypair_name,
                    public_key=public_key,
                )
                return (
                    KeyPairResult(True, True),
                    f"Keypair '{keypair_name}' created successfully."
                    " This keypair will be used to deploy the VM.",
                )
            except openstack.exceptions.HttpException as ex:
                # Something wrong creating the keypair.
                # Nothing we can do here.
                return (
                    KeyPairResult(False, False),
                    f"Failed to create keypair ({keypair_name}) due to: {ex}",
                )

    def delete_keypair(  # noqa: CFQ004
        self,
        conn: openstack.connection.Connection,
        keypair_name: str,
        dry_run: bool = False,
    ) -> Tuple[KeyPairResult, str]:
        """
        Delete an existing keypair from OpenStack.

        :param conn: The OpenStack connection
        :param keypair_name: The name of the keypair to delete
        :param dry_run: If True, do not actually delete the keypair
        """
        if dry_run:
            _LOGGER.debug(f"[Dry Run] Would delete keypair '{keypair_name}'.")
            return (
                KeyPairResult(True, False),
                f"[Dry Run] Would delete keypair '{keypair_name}'.",
            )

        # Check if the keypair exists
        keypair = conn.compute.find_keypair(keypair_name)

        if not keypair:
            return (
                KeyPairResult(True, False),
                f"Keypair '{keypair_name}' not found. Nothing to delete.",
            )

        try:
            conn.compute.delete_keypair(keypair)
            return (
                KeyPairResult(True, True),
                f"Keypair '{keypair_name}' deleted successfully.",
            )
        except openstack.exceptions.HttpException as ex:
            return (
                KeyPairResult(False, False),
                f"Failed to delete keypair '{keypair_name}'. Due to: {ex}",
            )

    @staticmethod
    def get_project_id(conn: openstack.connection.Connection) -> Optional[str]:
        """Resolve the project (tenancy) ID for the current connection.

        :param conn: The OpenStack connection
        :returns: The project ID, or None when it cannot be determined.
        """
        # Invalid credentials make current_project_id raise HTTP errors here.
        try:
            project_id = cast(Optional[str], getattr(conn, "current_project_id", None))
        except (AttributeError, KeyError, TypeError, openstack.exceptions.SDKException) as ex:
            _LOGGER.warning(f"Could not resolve the current project ID: {ex}")
            project_id = None
        if project_id:
            return project_id

        # Fallback: read the project from the auth info.
        auth = getattr(getattr(conn, "authenticator", None), "auth", None) or {}
        return auth.get("project_id") or auth.get("project_domain_id")

    @staticmethod
    def _quota_result(limit: Any, used: Any) -> Dict[str, Any]:
        """Build a uniform quota result dict.

        :param limit: Quota limit (-1 means unlimited).
        :param used: Currently used amount (None when unavailable).
        :returns: Dict with limit, used, available and unlimited flag.
        """
        try:
            limit_i: Optional[int] = int(limit) if limit is not None else None
        except (TypeError, ValueError):
            limit_i = None
        try:
            used_i: Optional[int] = int(used) if used is not None else None
        except (TypeError, ValueError):
            used_i = None

        unlimited = limit_i is not None and limit_i < 0
        available: Optional[int] = None
        if limit_i is not None and used_i is not None and not unlimited:
            available = max(limit_i - used_i, 0)

        return {
            "limit": limit_i,
            "used": used_i,
            "available": available,
            "unlimited": unlimited,
        }

    def check_cpu_quota(
        self,
        conn: openstack.connection.Connection,
    ) -> Dict[str, Any]:
        """Check the vCPU (cores) quota for the current project.

        :param conn: The OpenStack connection
        :returns: Dict with limit/used/available (in vCPUs).
        """
        project_id = self.get_project_id(conn)
        if not project_id:
            _LOGGER.warning("Could not determine project ID for CPU quota check.")
            return self._quota_result(None, None)

        try:
            quota = conn.compute.get_quota_set(project_id, usage=True)
            result = self._quota_result(
                getattr(quota, "cores", None),
                self._usage_value(getattr(quota, "usage", None), "cores"),
            )
        except openstack.exceptions.HttpException as ex:
            _LOGGER.warning(f"Could not fetch CPU quota: {ex}")
            return self._quota_result(None, None)

        _LOGGER.debug(f"CPU quota: {result}")
        return result

    def check_ram_quota(
        self,
        conn: openstack.connection.Connection,
    ) -> Dict[str, Any]:
        """Check the RAM quota for the current project.

        :param conn: The OpenStack connection
        :returns: Dict with limit/used/available (in MB).
        """
        project_id = self.get_project_id(conn)
        if not project_id:
            _LOGGER.warning("Could not determine project ID for RAM quota check.")
            return self._quota_result(None, None)

        try:
            quota = conn.compute.get_quota_set(project_id, usage=True)
            result = self._quota_result(
                getattr(quota, "ram", None),
                self._usage_value(getattr(quota, "usage", None), "ram"),
            )
        except openstack.exceptions.HttpException as ex:
            _LOGGER.warning(f"Could not fetch RAM quota: {ex}")
            return self._quota_result(None, None)

        _LOGGER.debug(f"RAM quota: {result}")
        return result

    def check_block_storage_quota(
        self,
        conn: openstack.connection.Connection,
    ) -> Dict[str, Any]:
        """Check the block storage (volume gigabytes) quota for the current project.

        :param conn: The OpenStack connection
        :returns: Dict with limit/used/available (in GB).
        """
        project_id = self.get_project_id(conn)
        if not project_id:
            _LOGGER.warning(
                "Could not determine project ID for block storage quota check."
            )
            return self._quota_result(None, None)

        try:
            quota = conn.block_storage.get_quota_set(project_id, usage=True)
            result = self._quota_result(
                getattr(quota, "gigabytes", None),
                self._usage_value(getattr(quota, "usage", None), "gigabytes"),
            )
        except openstack.exceptions.HttpException as ex:
            _LOGGER.warning(f"Could not fetch block storage quota: {ex}")
            return self._quota_result(None, None)

        _LOGGER.debug(f"Block storage quota: {result}")
        return result

    def check_floating_ip_quota(
        self,
        conn: openstack.connection.Connection,
    ) -> Dict[str, Any]:
        """Check the floating IP quota for the current project.

        :param conn: The OpenStack connection
        :returns: Dict with limit/used/available (number of floating IPs).
        """
        project_id = self.get_project_id(conn)
        if not project_id:
            _LOGGER.warning(
                "Could not determine project ID for floating IP quota check."
            )
            return self._quota_result(None, None)

        try:
            # details=True returns per-field dicts: {"limit": N, "used": M, ...}
            quota = conn.network.get_quota(project_id, details=True)
            fip = getattr(quota, "floating_ips", None)
            if isinstance(fip, dict):
                result = self._quota_result(fip.get("limit"), fip.get("used"))
            else:
                result = self._quota_result(fip, None)
        except openstack.exceptions.HttpException as ex:
            _LOGGER.warning(f"Could not fetch floating IP quota: {ex}")
            return self._quota_result(None, None)

        _LOGGER.debug(f"Floating IP quota: {result}")
        return result

    def check_sfs_quota(
        self,
        conn: openstack.connection.Connection,
    ) -> Dict[str, Any]:
        """Check the shared file system (Manila share gigabytes) quota.

        :param conn: The OpenStack connection
        :returns: Dict with limit/used/available (in GB).
        """
        try:
            # Manila exposes absolute limits (max/used) via GET /limits.
            limits = list(conn.shared_file_system.limits())
        except Exception as ex:
            # The shared file system endpoint may be unavailable in some
            # regions, so any failure here is non-fatal.
            _LOGGER.warning(f"Could not fetch SFS quota: {ex}")
            return self._quota_result(None, None)

        if not limits:
            _LOGGER.warning("No SFS limits returned; SFS quota unknown.")
            return self._quota_result(None, None)

        limit = limits[0]
        result = self._quota_result(
            getattr(limit, "maxTotalShareGigabytes", None),
            getattr(limit, "totalShareGigabytesUsed", None),
        )

        _LOGGER.debug(f"SFS quota: {result}")
        return result

    @staticmethod
    def _usage_value(usage: Any, resource_name: str) -> Optional[int]:  # noqa: CFQ004
        """Extract the used value for a resource from a quota usage mapping.

        :param usage: The ``usage`` dict from a quota set, or None.
        :param resource_name: Key inside the usage mapping (e.g. 'cores').
        :returns: The used amount, or None when unavailable.
        """
        if not isinstance(usage, dict):
            return None
        entry = usage.get(resource_name)
        if isinstance(entry, dict):
            return entry.get("in_use")
        if isinstance(entry, (int, float)):
            return int(entry)
        return None
