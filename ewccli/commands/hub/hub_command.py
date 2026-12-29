#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""CLI EWC Hub: EWC Hub interaction."""

import os
import sys
import yaml
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
import rich_click as click
from rich.console import Console
from rich.panel import Panel
from click import ClickException, Context, Parameter
from pydantic import ValidationError

from ewccli.configuration import config as ewc_hub_config
from ewccli.utils import download_items
from ewccli.commands.hub.hub_utils import verify_item_is_deployable
from ewccli.commands.hub.hub_utils import extract_annotations
from ewccli.commands.hub.hub_utils import prepare_missing_inputs_error_message
from ewccli.commands.hub.hub_utils import classify_source
from ewccli.commands.hub.hub_utils import resolve_item_cache_paths
from ewccli.commands.hub.hub_utils import resolve_ansible_item_files
from ewccli.commands.hub.hub_catalog_types import CatalogTypeError
from ewccli.commands.hub.hub_catalog_types import SUPPORTED_TYPES_HINT
from ewccli.commands.hub.hub_catalog_types import build_input_model
from ewccli.commands.hub.hub_catalog_types import parse_output_spec_types
from ewccli.commands.commons import openstack_optional_options
from ewccli.commands.commons import list_items_table
from ewccli.commands.commons import is_ewccli_compatible
from ewccli.commands.commons import show_item_table
from ewccli.commands.commons import default_username
from ewccli.commands.commons import openstack_error_hint
from ewccli.commands.commons import build_dns_record_name
from ewccli.commands.commons import wait_for_dns_record
from ewccli.commands.commons import load_hub_items
from ewccli.commands.commons_infra import create_server_command
from ewccli.commands.commons_infra import check_user_ssh_keys
from ewccli.commands.commons_infra import CreateServerInputs
from ewccli.commands.hub.hub_backends import git_clone_item
from ewccli.commands.hub.hub_backends import run_ansible_playbook_item
from ewccli.commands.hub.hub_backends import get_hub_item_env_variable_value
from ewccli.commands.hub.hub_backends import HUB_ENV_VARIABLES_MAP
from ewccli.backends.openstack.backend_ostack import OpenstackBackend
from ewccli.enums import HubItemTechnologyAnnotation
from ewccli.enums import HubItemCategoryAnnotation
from ewccli.enums import HubItemCLIKeys
from ewccli.enums import HubItemOherAnnotation
from ewccli.logger import get_logger
from ewccli.profile import ProfileStore

_LOGGER = get_logger(__name__)

console = Console()


@click.group(name="hub")  # type: ignore[misc]
@click.option(  # type: ignore[misc]
    "--path-to-catalog",
    is_flag=False,
    required=False,
    type=click.Path(path_type=Path),
    default=ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH,
    envvar="EWC_CLI_PATH_TO_CATALOGUE",
    show_default=True,
    help="EWC CLI path to catalogue.",
)
@click.pass_context  # type: ignore[misc]
def ewc_hub_command(  # noqa: CCR001
    ctx: click.Context,
    path_to_catalog: Path | None,
) -> None:
    """EWC Community Hub commands group."""
    # Refresh the catalogue on every hub invocation (any subcommand) so
    # newly indexed item versions are always visible. Previously the
    # download was skipped when the file existed, and `list --force`
    # re-downloaded only AFTER ctx.obj["items"] had been loaded, so a
    # forced run showed stale versions and only the next run picked them up.
    is_default_catalog = path_to_catalog is None or Path(path_to_catalog) == (
        ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH
    )
    if is_default_catalog:
        download_items(force=True)

    # Create the dict if not existing
    ctx.ensure_object(dict)

    if path_to_catalog:
        if not path_to_catalog.exists():
            raise click.ClickException(
                f"Catalog file doesn't exist at this path: {path_to_catalog}"
            )

        # Check directory:
        if path_to_catalog.is_dir():
            raise click.ClickException(
                f"Catalog path must be a file not a directory: {path_to_catalog}"
            )

        items = load_hub_items(path_to_catalog=path_to_catalog)

    else:
        items = load_hub_items()

    # Store the option to make it available to all subcommands
    ctx.obj["items"] = items
    ctx.obj["path_to_catalog"] = path_to_catalog

    ctx.obj["cli_profile"] = None


def categorize_item_inputs(  # noqa CCR001
    item_info_input_spec: List[Dict[str, str]],
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Categorize item inputs into default and mandatory."""
    default_inputs: List[Dict[str, str]] = []
    required_inputs: List[Dict[str, str]] = []

    # if no inputs exist for the item, no inputs are requested from the user
    if not item_info_input_spec:
        return required_inputs, default_inputs

    for item_input in item_info_input_spec:
        # If there is a default, the item is part of the default inputs -> not required by the user
        if "default" in item_input:
            # default value exists
            default_inputs.append(item_input)

        # If the item input has no default, it should be mandatory, but if the variable is known by the ewccli,
        # because it's related to the infrastructure or it's very specific to EWC,
        #  then the default will be applied by the EWCCLI
        # TODO: Change once we have the new variable specific to ewccli default parameters
        # (e.g. tenant_name, network_name)
        elif item_input.get("name", "") in HUB_ENV_VARIABLES_MAP:
            default_inputs.append(item_input)
        else:
            # In other case, the input is mandatory and it needs to be provided by the user.
            required_inputs.append(item_input)

    return required_inputs, default_inputs


def check_missing_required_inputs(
    parsed_inputs: Optional[Dict[str, str]], required_item_inputs: List[Dict[str, str]]
) -> Optional[List[Any]]:
    """
    Verify that all required inputs are provided.

    :param parsed_inputs: dict of user-provided inputs
    :param required_item_inputs: list of dicts defining required inputs
    :return: list of missing required input names
    """
    if not required_item_inputs:
        return []

    # Extract required keys from the required_item_inputs definitions
    required_keys = [item_input.get("name") for item_input in required_item_inputs]

    # Determine which required keys are missing from user inputs
    missing_keys = [
        key for key in required_keys if not parsed_inputs or key not in parsed_inputs
    ]

    return missing_keys


def check_item_type_declarations(
    item: str, item_values: Dict[str, Any], path_to_catalog: Path
) -> None:
    """Fail early when an item declares input or output types that are not supported.

    :raises ClickException: naming the item, the catalogue and the invalid entry.
    """
    try:
        build_input_model(item_values.get(HubItemCLIKeys.INPUT_SPEC.value, []))
        parse_output_spec_types(item_values.get(HubItemCLIKeys.OUTPUT_SPEC.value, []))
    except CatalogTypeError as error:
        raise ClickException(
            f"❌ Invalid catalogue entry for item '{item}' in {path_to_catalog}: {error}.\n"
            f"{SUPPORTED_TYPES_HINT}"
        ) from None


def _format_input_errors(error: ValidationError, expected_types: Dict[str, str]) -> str:
    """Describe each invalid input together with its declared type."""
    error_lines = []
    for err in error.errors():
        loc = ".".join(str(x) for x in err["loc"])
        expected_type = expected_types.get(str(err["loc"][0]), "Unknown")
        error_lines.append(f"{loc}: {err['msg']} (expected type: {expected_type})")
    return "Invalid input types:\n  " + "\n  ".join(error_lines)


def validate_item_input_types(
    parsed_inputs: Optional[Dict[str, Any]],
    item_info_input_spec: Optional[List[Dict[str, Any]]],
) -> str:
    """
    Validate parsed_inputs against the types declared in the catalogue, using Pydantic.

    schema example:
    [
        {"name": "foo", "type": "str"},
        {"name": "bar", "type": "List[int]"},
        {"name": "baz", "type": "Optional[str]"},
        {"name": "qux", "type": "Union[str, int]"},
    ]

    Returns:
        "" if all inputs are valid, otherwise a string describing invalid inputs.

    Raises:
        CatalogTypeError: if the schema itself is invalid, e.g. declares an unsupported type.
    """
    if not item_info_input_spec or not parsed_inputs:
        return ""

    dynamic_inputs = build_input_model(item_info_input_spec)

    try:
        dynamic_inputs(**parsed_inputs)
    except ValidationError as error:
        expected_types = {
            entry["name"]: str(entry["type"]) for entry in item_info_input_spec
        }
        return _format_input_errors(error, expected_types)
    return ""


def _is_chunk_separator(char: str, depth: int) -> bool:
    """Return True when ``char`` separates two top-level chunks."""
    return depth == 0 and (char.isspace() or char == ",")


def _update_depth_and_quote(
    char: str, depth: int, quote: Optional[str]
) -> Tuple[int, Optional[str]]:
    """Track bracket nesting and quote state while scanning ``char``."""
    if char in "\"'":
        return depth, char
    if char in "[{(":
        depth += 1
    elif char in "]})":
        depth = max(0, depth - 1)
    return depth, quote


def _consume_quoted_char(char: str, current: List[str], quote: str) -> Optional[str]:
    """Append ``char`` to ``current`` and close the quote when it matches."""
    current.append(char)
    if char == quote:
        return None
    return quote


def _flush_chunk(current: List[str], chunks: List[str]) -> None:
    """Move the pending chunk, if any, into ``chunks``."""
    if current:
        chunks.append("".join(current))
        current.clear()


def _split_top_level_chunks(rv: str) -> List[str]:
    """Split ``rv`` on top-level whitespace/commas, honouring quotes/brackets."""
    chunks: List[str] = []
    current: List[str] = []
    depth = 0
    quote: Optional[str] = None

    for char in rv or "":
        if quote:
            quote = _consume_quoted_char(char, current, quote)
            continue
        if _is_chunk_separator(char, depth):
            _flush_chunk(current, chunks)
            continue
        depth, quote = _update_depth_and_quote(char, depth, quote)
        current.append(char)

    _flush_chunk(current, chunks)
    return chunks


class KeyValueType(click.ParamType):  # type: ignore[misc]
    """Class for key=value pairs."""

    name = "key=value"

    def split_envvar_value(self, rv: str) -> List[str]:
        """Split an EWC_CLI_ITEM_INPUTS value into key=value chunks.

        Click's default splits on whitespace only, which breaks the
        documented list syntax (``names="['a', 'b']"``) because the list
        itself contains spaces: the chunk ``'b']`` then fails the
        key=value check. This splitter honours both separators (whitespace
        and commas) but only at the top level: commas and spaces inside
        brackets ``[...]``/``{...}``/``(...)`` or inside quotes are kept
        as part of the same chunk, so YAML list/dict literals survive.
        """
        return [chunk for chunk in _split_top_level_chunks(rv) if chunk]

    def convert(
        self,
        value: str,
        param: click.Parameter | None,
        ctx: click.Context | None,
    ) -> Tuple[str, str]:
        """Split key=value inputs, keeping the value as the raw string.

        Values are decoded later by ``_decode_item_inputs``, once the item's
        declared input types are known.
        """
        if "=" not in value:
            self.fail(f"'{value}' is not in key=value format", param, ctx)

        key, raw_value = value.split("=", 1)
        key = key.strip()
        raw_value = raw_value.strip()
        _LOGGER.debug(f"Input name: {key}")
        return key, raw_value


def _decode_item_inputs(
    raw_inputs: Dict[str, str], item_info_input_spec: List[Dict[str, str]]
) -> Dict[str, Any]:
    """Decode raw item input strings, reading inputs declared as ``str`` literally.

    Values are parsed with YAML syntax, except that an input declared as ``str``
    keeps the raw string when YAML would read it as another type
    (e.g. ``8080`` or ``no``).
    """
    str_inputs = {
        entry.get("name")
        for entry in item_info_input_spec or []
        if str(entry.get("type", "")).strip() == "str"
    }
    decoded: Dict[str, Any] = {}
    for key, raw_value in raw_inputs.items():
        try:
            parsed_value: Any = yaml.safe_load(raw_value)
        except Exception:
            parsed_value = raw_value  # fallback to string
        if key in str_inputs and not isinstance(parsed_value, str):
            parsed_value = raw_value
        decoded[key] = parsed_value
    return decoded


_ITEM_INPUT_MESSAGE = (
    "Provide item input as key=value. "
    "May be passed multiple times.\n\n"
    "Examples:\n"
    "  --item-inputs key1=value1\n"
    "  --item-inputs retries=3\n"
    "  --item-inputs names=\"['a', 'b']\"\n\n"
    "Note:\n"
    "  When passing lists or dictionaries, the syntax used to parse inputs is same as yaml.\n\n"
    "Via environment variable (comma-separated):\n"
    "  EWC_CLI_ITEM_INPUTS=\"key1=value1,retries=3,names=['a', 'b']\"\n"
)


def _validate_item_inputs_format(
    ctx: click.Context,
    param: click.Parameter,
    values: List[Tuple[str, Any]] | None,
) -> Dict[str, Any]:
    """Validate and normalize key=value item inputs."""
    if not values:
        return {}

    parsed: Dict[str, Any] = {}

    for key, val in values:
        parsed[key] = val

    return parsed


def _validate_item(ctx: Context, param: Parameter, value: str) -> str:
    """Validate that the provided item exists in the Hub and is EWC CLI compatible."""
    obj: Dict[str, Any] = ctx.obj or {}
    hub_items: Dict[str, Any] = obj.get("items", {})

    # Item does not exist
    if value not in hub_items:
        list_items_table(hub_items=hub_items)
        raise ClickException(
            f"'{value}' is not available in the EWC Hub. Please select an item from the list above."
        )

    item_info = hub_items[value]

    # Item exists but is not annotated as EWCCLI-compatible
    if not is_ewccli_compatible(item_info):
        list_items_table(hub_items=hub_items)
        raise ClickException(
            f"'{value}' is not compatible with the EWC CLI.\n"
            f"Only items annotated with `{HubItemOherAnnotation.EWCCLI_COMPATIBLE.value}` "
            "in the Hub catalog can be deployed.\n"
            "Please select an item from the list above."
        )

    # Item exists but is not deployable
    if not verify_item_is_deployable(item_info):
        raise ClickException(f"❌ Item {value} is not deployable. Exiting.")

    return value


def _floating_ip_address(floating_ip: Any) -> Optional[str]:
    """Return the address of a floating IP object or value."""
    if isinstance(floating_ip, str):
        return floating_ip
    return getattr(floating_ip, "floating_ip_address", None)


def _attach_temporary_external_ip(
    openstack_backend: OpenstackBackend,
    openstack_api: Any,
    federee: str,
    server_info: Any,
) -> Tuple[int, str, Optional[str], bool]:
    """Attach a floating IP for the Ansible run.

    :param openstack_backend: The OpenStack backend.
    :param openstack_api: Authenticated OpenStack connection.
    :param federee: Target federee.
    :param server_info: Server object to attach the floating IP to.
    :returns: Status code, message, floating IP address and whether this call
        attached the address (so it must be removed afterwards).
    """
    status, message, floating_ip = openstack_backend.add_external_ip(
        conn=openstack_api, server=server_info, federee=federee
    )
    address = _floating_ip_address(floating_ip)
    if not status.success:
        return 1, message, None, False
    if not address:
        return (
            1,
            "Temporary external IP was attached but its address could not be resolved.",
            None,
            False,
        )
    return 0, message, address, bool(status.changed)


def _remove_temporary_external_ip(
    openstack_backend: OpenstackBackend,
    openstack_api: Any,
    server_info: Any,
    external_ip: str,
) -> Tuple[bool, str]:
    """Detach and release a temporary floating IP.

    :param openstack_backend: The OpenStack backend.
    :param openstack_api: Authenticated OpenStack connection.
    :param server_info: Server object the floating IP is attached to.
    :param external_ip: Floating IP address to remove.
    :returns: Tuple of success flag and message.
    """
    status, message = openstack_backend.remove_external_ip(
        conn=openstack_api, server=server_info, external_ip=external_ip
    )
    return bool(status.success), message


@ewc_hub_command.command("deploy")  # type: ignore[misc]
@openstack_optional_options(hub_item=True)
@click.option(  # type: ignore[misc]
    "--server-name",
    is_flag=False,
    required=False,
    default=None,
    envvar="EWC_CLI_SERVER_NAME",
    show_default=False,
    help="Select a name for the server. (or set env var EWC_CLI_SERVER_NAME)",
)
@click.option(  # type: ignore[misc]
    "--item-inputs",
    "-iu",
    envvar="EWC_CLI_ITEM_INPUTS",
    type=KeyValueType(),
    multiple=True,
    help=f"{_ITEM_INPUT_MESSAGE}",
    callback=_validate_item_inputs_format,
)
@click.option(  # type: ignore[misc]
    "--dry-run",
    envvar="EWC_CLI_DRY_RUN",
    default=False,
    is_flag=True,
    help="Simulate deployment without running.",
)
@click.option(  # type: ignore[misc]
    "--profile",
    envvar="EWC_CLI_LOGIN_PROFILE",
    required=False,
    help="EWC CLI profile name",
)
@click.option(  # type: ignore[misc]
    "--force",
    envvar="EWC_CLI_FORCE",
    is_flag=True,
    default=False,
    help="Force item recreation operation.",
)
@click.option(  # type: ignore[misc]
    "--temporary-external-ip",
    envvar="EWC_CLI_TEMPORARY_EXTERNAL_IP",
    is_flag=True,
    default=False,
    help=(
        "Attach a floating IP only while Ansible runs and remove it afterwards. "
        "Useful when your machine cannot reach the VM's private IP and the VM "
        "does not need a permanent external IP. Cannot be combined with --external-ip."
    ),
)
@click.argument(  # type: ignore[misc]
    "item",
    type=str,
    callback=_validate_item,
)
@click.pass_context  # type: ignore[misc]
def deploy_cmd(  # noqa: CFQ002, CFQ001, CCR001, C901
    ctx: click.Context,
    item: str,
    dry_run: bool,
    force: bool,
    keypair_name: str,
    server_name: Optional[str] = None,
    profile: Optional[str] = None,
    item_inputs: Optional[Any] = None,
    image_name: Optional[str] = None,
    flavour_name: Optional[str] = None,
    external_ip: Optional[bool] = None,
    temporary_external_ip: bool = False,
    networks: Optional[Tuple[str, str]] = None,
    security_groups: Optional[Tuple[str, str]] = None,
    root_volume: int = ewc_hub_config.ROOT_VOLUME_DEFAULT_SIZE,
    extra_volume: Optional[Tuple[str, str]] = None,
) -> None:
    """Deploy EWC Hub item.

    ewc hub deploy <item>

    where <item> is taken from ewc hub list command (under Item column)
    """
    if temporary_external_ip and external_ip:
        raise click.UsageError(
            "--temporary-external-ip cannot be combined with --external-ip."
        )

    if dry_run:
        _LOGGER.info("Dry run enabled...")

    store = ProfileStore()

    if profile:
        cli_profile = store.load(name=profile)
    else:
        # Use default profile if exists
        cli_profile = store.load(name=ewc_hub_config.EWC_CLI_DEFAULT_PROFILE_NAME)

    _LOGGER.info(f"Using `{cli_profile.profile}` profile.")

    tenant_name: str = cli_profile.tenant_name
    federee: str = cli_profile.federee
    region: str = cli_profile.region

    allowed_regions = ewc_hub_config.allowed_regions(federee)
    if region not in allowed_regions:
        raise ClickException(
            f"Region {region} is not available on {federee} side."
            f" The following regions are available: {allowed_regions}"
        )

    # SSH keys always come from the profile (set via `ewc login`)
    ssh_public_key_path = cli_profile.ssh_public_key_path
    ssh_private_key_path = cli_profile.ssh_private_key_path

    check_user_ssh_keys(
        ssh_public_key_path=ssh_public_key_path,
        ssh_private_key_path=ssh_private_key_path,
        dry_run=dry_run,
    )

    # Take item information
    _LOGGER.info(f"The item will be deployed on {federee} ({region}) side of the EWC.")

    #################################################################################
    # Retrieve item and item info
    #################################################################################
    item = os.getenv("EWC_CLI_HUB_ITEM") or item
    console.print(f"You selected {item} item from the EWC Community Hub.")

    item_info = ctx.obj["items"][item]

    # Retrieve item inputs of the selected item from the catalogue
    item_info_values = item_info.get(HubItemCLIKeys.VALUES.value, {})
    item_info_ewccli = item_info.get(HubItemCLIKeys.EWCCLI.value, {})
    item_info_input_spec = item_info_values.get(HubItemCLIKeys.INPUT_SPEC.value, [])
    check_item_type_declarations(item, item_info_values, ctx.obj.get("path_to_catalog"))

    # Categorize items inputs from the item info in the catalog (Required and Default)
    required_item_inputs, default_item_inputs = categorize_item_inputs(
        item_info_input_spec=item_info_input_spec
    )

    # If no item inputs provided by the user, make default as empty dictionary
    if item_inputs is None:
        item_inputs = {}
    item_inputs.update(_decode_item_inputs(item_inputs, item_info_input_spec))

    ###################################
    # Check missing required parameters
    ###################################

    missing_keys = check_missing_required_inputs(
        parsed_inputs=item_inputs, required_item_inputs=required_item_inputs
    )

    if missing_keys:
        message = prepare_missing_inputs_error_message(missing_keys)
        raise click.UsageError(f"{message}\n\n{_ITEM_INPUT_MESSAGE}")

    #####################################################################################
    # Prepare item parameters
    #####################################################################################
    sources = item_info.get("sources")
    if not sources:
        raise ClickException(f"{item} item doesn't contain any sources.")

    # Consider annotations
    annotations = item_info.get("annotations")
    annotations_category, annotations_technology = extract_annotations(
        annotations=annotations
    )

    # Give name to the server
    # TODO: add -state to terraform items, add -charts to helm chart items
    if not server_name:
        server_name = item

    # Consider first element in the list!
    source = sources[0]
    version = item_info.get("version")

    is_source = classify_source(source=source)

    _LOGGER.info(f"📦 Classified source '{source}' as: [blue]{is_source}[/blue]")

    working_directory_path = None

    if is_source == "directory":
        #################################################################################
        # Use local item (code is still local not available in any public git repository)
        #################################################################################
        working_directory_path = source

    if is_source == "github":
        #############################################################################
        # Git clone item to be deployed (public repository available in the internet)
        #############################################################################
        # Validate the clone location before any filesystem change.
        cache_paths = resolve_item_cache_paths(
            item=item,
            version=version,
            source=source,
            output_root=ewc_hub_config.EWC_CLI_DEFAULT_PATH_OUTPUTS,
        )
        working_directory_path = str(cache_paths.repo_path)

        git_clone_return_code, git_clone_message = git_clone_item(
            source=source,
            repo_path=cache_paths.repo_path,
            dry_run=dry_run,
            force=force,
            ref=version,
        )

        if git_clone_return_code == 0:
            _LOGGER.debug("✅ Command executed successfully.")

            if git_clone_message:
                _LOGGER.info(git_clone_message)

        else:
            error_message = (
                f"❌ Command failed with return code {git_clone_return_code}.\n"
                f"📥 STDERR:\n{git_clone_message if git_clone_message else 'No error output provided.'}\n\n"
                "💡 Hint: Ensure the repository URL is correct and accessible, "
                "and that your network and credentials are properly configured."
            )
            raise ClickException(error_message)

    if not working_directory_path:
        raise ClickException(
            f"Working directory path is empty, please verify sources metadata in your hub catalogue for {item} item"
        )

    ########################################################################
    # Run logic based on the technology annotation of the item
    ########################################################################

    is_gpu = (
        True
        if HubItemCategoryAnnotation.GPU_ACCELERATED.value in annotations_category
        else False
    )

    if (
        HubItemTechnologyAnnotation.ANSIBLE.value in annotations_technology
        and len(annotations_technology) == 1
    ):
        _LOGGER.info(
            f"The item {item} uses {HubItemTechnologyAnnotation.ANSIBLE.value} techonology."
        )

        # Check the catalogue paths before any cloud resource is created.
        main_file_path, requirements_file_path = resolve_ansible_item_files(
            item=item,
            item_info_values=item_info_values,
            working_directory_path=working_directory_path,
        )

        application_credential_id = cli_profile.application_credential_id
        application_credential_secret = cli_profile.application_credential_secret

        site_map = ewc_hub_config.EWC_CLI_SITE_MAP.get(federee)
        if site_map is None:
            raise click.BadParameter(f"Unknown federee '{federee}'")

        auth_url = site_map.get(region)
        if auth_url is None:
            raise click.BadParameter(
                f"Region '{region}' is not valid for federee '{federee}'. "
                f"Allowed: {', '.join(site_map.keys())}"
            )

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
            openstack_backend = OpenstackBackend(
                application_credential_id=application_credential_id,
                application_credential_secret=application_credential_secret,
                auth_url=auth_url,
            )
        except Exception as op_error:
            raise ClickException(
                f"Could not initialize Openstack config due to the following error: {op_error}"
                f"{openstack_error_hint(op_error)}"
            )

        #####################################################################################
        # Authenticate to Openstack
        #####################################################################################

        try:
            # Step 1: Authenticate and initialize the OpenStack connection
            openstack_api = openstack_backend.connect(
                auth_url=auth_url,
                application_credential_id=application_credential_id,
                application_credential_secret=application_credential_secret,
            )
        except Exception as op_error:
            raise ClickException(
                f"Could not connect to Openstack due to the following error: {op_error}"
                f"{openstack_error_hint(op_error)}"
            )

        ##########################################
        # Validate inputs
        ###########################################
        # R = required
        # D = default
        # catalog -> D (yaml inputs)
        # user -> R or D (overwrite) (bash inputs)
        ###########################################

        # Prepare default parameters
        for d_item in default_item_inputs:
            default_item_input_name = d_item.get("name")

            # If default value is not provided by the user.
            if default_item_input_name not in item_inputs:
                # TODO: Improve this logic with new parameter in the catalog
                # Take the default from the EWC values if they exist
                if default_item_input_name in HUB_ENV_VARIABLES_MAP:
                    item_inputs[default_item_input_name] = (
                        get_hub_item_env_variable_value(
                            hub_item_env_variables_map=HUB_ENV_VARIABLES_MAP,
                            federee=federee,
                            tenant_name=tenant_name,
                            variable_name=default_item_input_name,
                            openstack_api=openstack_api,
                        )
                    )
                else:
                    # Take the default from the catalog
                    item_inputs[default_item_input_name] = d_item.get("default")

        # Validate all input parameters (R + D)
        # (R) Validate required inputs
        # (D) Validate default inputs provided by user (overwritten) or from default section of the catalog
        validation_message = validate_item_input_types(
            parsed_inputs=item_inputs,
            item_info_input_spec=item_info_input_spec,
        )

        if validation_message:
            raise click.UsageError(validation_message)

        #####################################################################################
        # Deploy Server (Openstack)
        #####################################################################################

        catalog_sec_groups = item_info_values.get(
            HubItemCLIKeys.OS_SECURITY_GROUPS.value
        )
        effective_security_groups = security_groups or catalog_sec_groups

        if security_groups:
            catalog_desc = (
                ", ".join(catalog_sec_groups) if catalog_sec_groups else "none defined"
            )
            console.print(
                Panel(
                    f"Using custom security groups: {', '.join(security_groups)}\n"
                    f"instead of the security groups recommended by the {item} item"
                    f" ({catalog_desc}).\n"
                    "Make sure the selected security groups allow the traffic required by the item, otherwise"
                    " the item might not deploy successfully or work as expected.",
                    title="Warning",
                    style="yellow",
                )
            )

        # Warn when the user overrides the catalogue default flavour
        item_default_flavour_name = item_info_values.get(
            HubItemCLIKeys.OS_FLAVOR_NAME.value
        )
        if (
            flavour_name
            and item_default_flavour_name
            and flavour_name != item_default_flavour_name
        ):
            console.print(
                Panel(
                    f"Using custom flavour: '{flavour_name}'\n"
                    f"instead of the flavour recommended by the {item} item"
                    f" ('{item_default_flavour_name}').\n"
                    "Make sure the selected flavour meets the item requirements, otherwise"
                    " the item might not deploy successfully or work as expected.",
                    title="Warning",
                    style="yellow",
                )
            )

        # Resolve external IP: an explicit --external-ip / --no-external-ip from
        # the user always wins over the catalog (ewccli.externalIP); when the user
        # did not pass the flag (None), fall back to the catalog value.
        catalog_external_ip = item_info_ewccli.get(HubItemCLIKeys.EXTERNAL_IP.value)
        if temporary_external_ip:
            effective_external_ip = False
        else:
            effective_external_ip = (
                external_ip if external_ip is not None else bool(catalog_external_ip)
            )

        # Warn when the user overrides the catalogue default for external IP
        if (
            external_ip is not None
            and not temporary_external_ip
            and external_ip != bool(catalog_external_ip)
        ):
            if catalog_external_ip is None:
                catalog_ip_desc = "no default (external IP not requested)"
            elif catalog_external_ip:
                catalog_ip_desc = "enabled"
            else:
                catalog_ip_desc = "disabled (no external IP)"
            user_ip_desc = "enabled" if external_ip else "disabled (no external IP)"
            console.print(
                Panel(
                    f"You set the external IP to {user_ip_desc}, while the {item} item"
                    f" recommends {catalog_ip_desc}.\n"
                    "Make sure this matches the item requirements, otherwise"
                    " the item might not deploy successfully or work as expected.",
                    title="Warning",
                    style="yellow",
                )
            )

        if temporary_external_ip:
            temporary_ip_message = (
                "A temporary external IP will be attached only while the Ansible"
                " playbook runs and removed afterwards."
            )
            if catalog_external_ip:
                temporary_ip_message += (
                    f"\nThe {item} item recommends a permanent external IP;"
                    " --temporary-external-ip takes precedence and the address will"
                    " be released after deployment."
                )
            console.print(
                Panel(
                    temporary_ip_message,
                    title="Temporary External IP",
                    style="blue",
                )
            )

        server_inputs = CreateServerInputs.safe_create(
            server_name=server_name,
            is_gpu=is_gpu,
            image_name=image_name
            or item_info_values.get(HubItemCLIKeys.OS_IMAGE_NAME.value),
            keypair_name=keypair_name,
            flavour_name=flavour_name
            or item_info_values.get(HubItemCLIKeys.OS_FLAVOR_NAME.value),
            external_ip=effective_external_ip,
            temporary_external_ip=temporary_external_ip,
            networks=networks,
            security_groups=effective_security_groups,
            root_volume=root_volume,
            extra_volume=extra_volume,
        )

        os_status_code, os_message, outputs = create_server_command(
            openstack_backend=openstack_backend,
            openstack_api=openstack_api,
            federee=federee,
            region=region,
            server_inputs=server_inputs,
            ssh_public_key_path=ssh_public_key_path,
            ssh_private_key_path=ssh_private_key_path,
            dry_run=dry_run,
            force=force,
        )

        internal_ip_machine = outputs["internal_ip_machine"]
        external_ip_machine = outputs["external_ip_machine"]
        normalized_image_name: str | None = outputs.get("normalized_image_name")

        # DNS CHECK

        check_dns = item_info_ewccli.get(HubItemCLIKeys.CHECK_DNS.value)

        if check_dns:
            if not external_ip_machine:
                raise ClickException(
                    f"This item {item} requires DNS check but you didn't add an external IP to the server,"
                    " please re run the command with --external-ip."
                )

            dns_record_name = build_dns_record_name(
                server_name=server_name,
                tenant_name=tenant_name,
                hosting_location=ewc_hub_config.FEDEREE_DNS_MAPPING[federee],
            )

            dns_record_check = wait_for_dns_record(
                dns_record_name=dns_record_name,
                expected_ip=external_ip_machine,
                timeout_minutes=ewc_hub_config.DNS_CHECK_TIMEOUT_MINUTES,
            )
            if not dns_record_check:
                raise ClickException(
                    f"EWC CLI failed to deploy {item} due to {dns_record_name} not found in"
                    " DNS records of the hosted zone used in EWC."
                    f" This item {item} requires DNS record."
                    f" What can you do? You can try to run: dig {dns_record_name} in your terminal"
                    f" and once the public IP {external_ip_machine} is available,"
                    " you can rerun the item deployment with EWC CLI using the same command you just used."
                    " Alternatively, you can rerun the command"
                    " directly and the ewc cli will continue checking for the DNS record to be ready"
                    " and continue from where it left."
                )

        # ANSIBLE PLAYBOOK ITEM DEPLOYMENT

        if normalized_image_name is None:
            username = None
        else:
            username = ewc_hub_config.EWC_CLI_IMAGES_USER.get(normalized_image_name)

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

        ansible_ip_machine = (
            external_ip_machine if external_ip_machine else internal_ip_machine
        )
        temporary_external_ip_address: Optional[str] = None
        temporary_external_ip_owned = False
        temporary_external_ip_server_info: Any = None
        temporary_cleanup_error: Optional[str] = None

        if temporary_external_ip and not external_ip_machine:
            temporary_external_ip_server_info = outputs.get("server_info")
            if temporary_external_ip_server_info is None:
                temporary_external_ip_server_info = openstack_api.get_server(
                    name_or_id=server_name
                )

            (
                temp_status_code,
                temp_message,
                temporary_external_ip_address,
                temporary_external_ip_owned,
            ) = _attach_temporary_external_ip(
                openstack_backend=openstack_backend,
                openstack_api=openstack_api,
                federee=federee,
                server_info=temporary_external_ip_server_info,
            )
            if temp_status_code != 0:
                raise ClickException(temp_message)
            _LOGGER.info(temp_message)
            if not temporary_external_ip_address:
                raise ClickException(
                    "Temporary external IP was attached but its address could not be resolved."
                )
            ansible_ip_machine = temporary_external_ip_address
            console.print(
                Panel(
                    f"Temporary external IP {temporary_external_ip_address} attached to"
                    f" {server_name} for the Ansible run. It will be removed afterwards.",
                    title="Temporary External IP",
                    style="blue",
                )
            )

        try:
            ansible_status_code, ansible_message = run_ansible_playbook_item(
                item=item,
                item_inputs=item_inputs,
                server_name=server_name,
                username=username,
                main_file_path=main_file_path,
                requirements_file_path=requirements_file_path,
                working_directory_path=working_directory_path,
                ip_machine=ansible_ip_machine,
                ssh_private_key_path=str(ssh_private_key_path),
                dry_run=dry_run,
            )
        finally:
            if temporary_external_ip_address and temporary_external_ip_owned:
                try:
                    cleanup_ok, cleanup_message = _remove_temporary_external_ip(
                        openstack_backend=openstack_backend,
                        openstack_api=openstack_api,
                        server_info=temporary_external_ip_server_info,
                        external_ip=temporary_external_ip_address,
                    )
                except Exception as cleanup_exc:
                    cleanup_ok, cleanup_message = False, str(cleanup_exc)

                if cleanup_ok:
                    _LOGGER.info(cleanup_message)
                    console.print(
                        Panel(
                            f"Temporary external IP {temporary_external_ip_address} was"
                            f" removed from {server_name}.",
                            title="Temporary External IP",
                            style="blue",
                        )
                    )
                    if external_ip_machine == temporary_external_ip_address:
                        external_ip_machine = None
                else:
                    temporary_cleanup_error = cleanup_message
                    _LOGGER.error(cleanup_message)

        if os_status_code != 0:
            raise ClickException(os_message)
        elif ansible_status_code != 0:
            if temporary_cleanup_error:
                ansible_message = (
                    f"{ansible_message}\nFailed to remove temporary external IP "
                    f"{temporary_external_ip_address}: {temporary_cleanup_error}"
                )
            raise ClickException(ansible_message)
        elif temporary_cleanup_error:
            raise ClickException(
                "Ansible run finished, but temporary external IP "
                f"{temporary_external_ip_address} could not be removed: "
                f"{temporary_cleanup_error}"
            )
        else:
            show_item_table(hub_item=item_info)

            # Build the message
            message = "[bold blue]🚀 Deployment Complete[/bold blue]\n"
            message += f"[bold]Item:[/bold] {item}-{version} has been successfully deployed.\n\n"

            if not effective_external_ip:
                if temporary_external_ip and temporary_external_ip_owned:
                    initial_message_ip = (
                        "[bold yellow]Temporary external IP removed[/bold yellow]\n"
                    )
                elif not external_ip_machine:
                    initial_message_ip = (
                        "[bold yellow]⚠️ No external IP requested[/bold yellow]\n"
                    )
                else:
                    initial_message_ip = (
                        "[bold yellow]External IP already present[/bold yellow]\n"
                    )
                message += f"{initial_message_ip}"
                message += "You can log in to the VM from another machine in your tenancy with:\n\n"
            else:
                message += (
                    "[bold blue]🔐 VM Login Info[/bold blue]\n"
                    "You can log in to the VM using:\n\n"
                )

            current_user = default_username()
            message += (
                f"[bold green]ssh -i [underline]{ssh_private_key_path}[/underline]"
                f" {username}@{external_ip_machine if external_ip_machine else internal_ip_machine}[/bold green]\n\n"
                "Alternatively, if your machine is enrolled to the same IPA domain of your current machine,"
                " and you are in the same network, you can use the hostname directly:\n\n"
                f"[bold green]ssh {current_user}@{server_name}[/bold green]"
            )
            console.print(message)

    elif (
        HubItemTechnologyAnnotation.TERRAFORM.value in annotations_technology
        and len(annotations_technology) == 1
    ):
        _LOGGER.info(
            f"The item {item} uses {HubItemTechnologyAnnotation.TERRAFORM.value} techonology."
        )
        _LOGGER.warning(
            f"EWC CLI cannot handle {HubItemTechnologyAnnotation.TERRAFORM.value} technology yet. Exiting."
        )

        # Check if terraform is installed and ask to install it if not.
    else:
        _LOGGER.info(
            f"The item {item} uses {' & '.join(annotations_technology)} techonology. "
            "EWC CLI cannot handle this case yet. Exiting"
        )


@ewc_hub_command.command("list")  # type: ignore[misc]
@click.option(  # type: ignore[misc]
    "--force",
    envvar="EWC_CLI_FORCE",
    is_flag=True,
    default=False,
    hidden=True,
    help="Deprecated: the catalogue is now re-downloaded on every run.",
)
@click.pass_context  # type: ignore[misc]
def list_cmd(ctx: click.Context, force: bool = False) -> None:
    """List EWC Hub items."""
    # The catalogue is re-downloaded on every invocation (see the group
    # callback), so --force is kept only for backwards compatibility.
    download_items(force=force)
    # Reload the catalogue: ctx.obj["items"] was loaded before the
    # re-download, so without this the table would show stale versions.
    ctx.obj["items"] = load_hub_items(
        path_to_catalog=ctx.obj.get("path_to_catalog")
        or ewc_hub_config.EWC_CLI_HUB_ITEMS_PATH
    )

    list_items_table(hub_items=ctx.obj["items"])


@ewc_hub_command.command("show")  # type: ignore[misc]
@click.argument(  # type: ignore[misc]
    "item",
    type=str,
)
@click.pass_context  # type: ignore[misc]
def show_cmd(ctx: click.Context, item: str) -> None:
    """Show information on a specific EWC Hub item.

    ewc hub show <item>

    where <item> is taken from ewc hub list command.
    """
    if item not in [i for i, _ in ctx.obj["items"].items()]:
        list_items_table(
            hub_items=ctx.obj["items"],
        )
        raise ClickException(
            f"{item} is not available in the EWC Hub. Please check the list above."
        )

    else:
        show_item_table(
            hub_item=ctx.obj["items"].get(item),
            default_admin_variables_map=HUB_ENV_VARIABLES_MAP,
        )
