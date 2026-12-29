# EWCCLI agent guide

## Overview

`ewccli` is the European Weather Cloud (EWC) CLI, installed as the `ewc` command (entry point `ewccli.ewccli:cli`). It provisions OpenStack VMs on EWC sites (ECMWF and EUMETSAT federees) and deploys EWC Community Hub "Items" onto them, those annotated EWCCLI-compatible and belonging to the Ansible technology.
It can also interact with OpenStack infrastructure resources like security groups, keypairs and volumes directly, not just VMs.
In the future, the CLI ought to support Items belonging to the Terraform technology, which include their own deployment manifest and can modify many more OpenStack resources.
Only Ubuntu with Python 3.10-3.15 are officially supported.

## Commands

```bash
python3 -m venv ewcclienv         # create a python virtual environment if none exists
source ./ewcclienv/bin/activate   # initialize the python virtual environment
pip install -e .[test]            # dev install (or: uv pip install -e .[test])
pre-commit run --all-files        # all linting: ruff, black --check, flake8, mypy, misc hooks
black ./                          # auto-fix formatting
pytest                            # all unit tests
pytest ewccli/tests/ewccli_commands_hub_deploy_server_test.py::test_no_matching_images -vv   # single test
coverage run --module pytest --no-header --verbose -ra --junitxml=coverage.xml --html=coverage.html
```

Lint constraints that bite: flake8 enforces max line length 120, cyclomatic complexity 10, and limits on function args/locals/length (`flake8-functions`, `flake8-cognitive-complexity`). Existing large functions suppress these with `# noqa: CFQ001, CFQ002, CCR001, C901`. mypy runs in `strict` mode for `ewccli.*`. Click decorators need `# type: ignore[misc]` (see existing code). Pre-commit skips the tests and the unfinished k8s/dns/s3 code.

Tests live in `ewccli/tests/` and are named `*_test.py` (one exception: `test_dns_utils.py`). They mock OpenStack/Ansible with `pytest-mock`. `ewccli_base_test.py` holds shared pydantic fixtures. CI also runs an end-to-end deploy against a real tenant (`.github/scripts/test-deployment-ansible.sh`), which can't be run locally without credentials.

## Architecture

- **`ewccli.py`**: root click group (`rich_click`). It registers `login`, `version`, `hub`, and `infra`. The `k8s`, `dns`, and `s3` commands (Crossplane/Kubernetes backend, `backends/kubernetes/`) are commented out because they are still WIP.
- **`configuration.py`**: a single `config` object (`EWCCLIConfiguration`) holding all site-specific data, all keyed by federee -> region (enums in `enums.py`). This includes auth URLs, default/GPU images and their OpenStack names, flavours, networks, security groups, image->SSH-user mapping, and paths under `~/.ewccli/`. Put new hardcoded values here instead of in command code. Env toggles include `EWC_CLI_DEBUG_LEVEL`, `EWC_CLI_DRY_RUN`, and `EWC_CLI_HUB_DOWNLOAD_ITEMS`.
- **Profiles (`profile.py`, `commands/login_command.py`)**: `ewc login` validates the tenant, federee, and region, generates or reuses SSH keys (`ssh_keys_manager.py`), and saves a `ProfileData` (pydantic) in the INI file `~/.ewccli/profiles` through `ProfileStore`. The `hub` and `infra` commands load a profile (`--profile`, falling back to `default`) to get credentials, federee, region, and SSH keys.
- **Shared click options and helpers (`commands/commons.py`)**: reusable option decorators (`openstack_options`, `openstack_optional_options`, `ssh_options`, `ssh_options_encoded`, `login_options`) plus rich table rendering. **`commands/commons_infra.py`** contains the VM-provisioning logic shared by `infra create` and `hub deploy`. That covers `CreateServerInputs`, image-name normalization (short names like `Rocky-9` resolve to the latest matching OpenStack image), flavour/image defaults per site, checks for conflicts with an existing server, IP resolution, and `create_server_command`.
- **`hub` command (`commands/hub/`)**:
  1. The group callback downloads the catalog (`items.yaml` from the ewc-community-hub GitHub repo) to `~/.ewccli/items.yaml` (`utils.download_items`). `--path-to-catalog` or `EWC_CLI_PATH_TO_CATALOGUE` can point to a local catalog instead.
  2. Only items whose annotations mark them as deployable and EWCCLI-compatible are offered (`hub_utils.verify_item_is_deployable`).
  3. `deploy` then: validates the user's `--item-inputs` against the item's `values.inputSpec` (built into a dynamic pydantic model), clones the item source into `~/.ewccli/outputs/<item>-<version>` (git URL or local path, see `classify_source`), creates the VM through `commons_infra`, optionally waits for DNS, and runs the item's playbook (`hub_backends.run_ansible_playbook_item` -> `backends/ansible/backend_ansible.py`, built on `ansible-runner`). An optional `--jumphost` (IP address or hostname) makes Ansible reach the VM's internal IP through an SSH ProxyCommand that authenticates to that jumphost with the profile SSH key, and waits for the target SSH endpoint through it before running.
  4. Federee-specific Ansible variables come from `HUB_ENV_VARIABLES_MAP` in `hub_backends.py`.
- **Backends (`backends/`)**: thin wrappers around the external systems. `openstack/backend_ostack.py` (`OpenstackBackend`, using openstacksdk) is used by `hub` and `infra`, `ansible/` is used by `hub`, and `kubernetes/` is WIP.

The item metadata schema (`values.inputSpec`, `osImageName`, `osSecurityGroups`, `pathToMainFile`, `ewccli.externalIP`, etc.) is defined by the external [ewc-community-hub](https://github.com/ewcloud/ewc-community-hub) repo. The README's "Test Items unreleased or from private sources" section has a sample catalog.

## Conventions

- Commits must follow Conventional Commits (`feat:`, `fix:`, `refactor:`, `chore:`, ...). CI semantic-release uses them to update `CHANGELOG.md`, bump the version, and tag releases. Don't edit `CHANGELOG.md` or the version by hand.
- Every source file starts with the GPL-3.0-or-later license header used in existing files.
- Code must run on Python 3.10 (`requires-python = ">=3.10,<3.15"`). Don't use features added in 3.11 or later, such as `tomllib`, `typing.Self`, `ExceptionGroup`/`except*` or `enum.StrEnum`.
- Logging goes through `ewccli.logger.get_logger(__name__)`. User-facing errors are raised as `click.ClickException`.
- Don't add new `# noqa` or `# type: ignore` comments to silence linters or mypy; fix the underlying issue instead. This prevents code quality from dropping over time. The only exceptions are the established `# type: ignore[misc]` on Click decorators and the suppressions already present on existing functions.
- Function, method and class docstrings use the reStructuredText (reST/Sphinx) style: a short summary, then `:param <name>:`, `:return:` and `:raises <Exception>:` fields where relevant. Omit `:type:`/`:rtype:` when type hints already cover them. Don't use Google, NumPy or Epytext styles.
- Docstrings summarize functions and classes at a business level. Don't add walls of text or comments inside function bodies: the code should be readable enough that single lines or blocks don't need explaining.
- Main README should be kept concise and human-friendly. Avoid re-documenting technical implementation details that should otherwise be clear from the source code directly.
- When adding a command or tests, follow existing code rather than inventing new structure. `commands/quota_command.py` and `tests/ewccli_quota_command_test.py` are a compact example of a command (profile loading, site resolution, OpenStack connection, error handling) and its `CliRunner` tests.

## Scope and boundaries

- Keep diffs minimal and focused on the task. Don't refactor, reformat or rename code outside its scope.
- Don't add, remove or upgrade dependencies in `pyproject.toml` without asking first.
- Ask before proceeding when requirements are ambiguous, or when a change would affect the CLI's public interface (command names, options, environment variables), site data in `configuration.py`, or how the item metadata schema is interpreted.
- Never run `ewc` commands against real EWC sites (including with `--dry-run`, which still loads the real profile and SSH keys from `~/.ewccli/`) unless explicitly asked. Verify behaviour with mocked unit tests instead.
- Never read, change or commit anything under `~/.ewccli/` (profiles, SSH keys, application credentials), and never put credentials, tenant/project IDs or real hostnames in code, tests or logs.

## Development & Test Automation

- When developing (features, fixes or refactoring), unit tests relevant to the scope of the change must be added or updated, and must pass before the branch can be considered ready to merge (the virtual environment is available at `./ewcclienv`).
- Unit tests must not make network calls or touch the real filesystem outside pytest's `tmp_path`. Mock OpenStack, Ansible, git and HTTP.
- Before reporting a task as complete, run `pre-commit run --all-files` and `pytest` in `./ewcclienv`. Report any failures with their output; never hide them, skip tests or weaken assertions to make them pass.
- When tasked to make commits, clarify who should be added as author. If an agent's GitHub handle should be set as author or co-author, include the correct LLM name (e.g. "Claude Fable 5.2 <noreply@anthropic.com>"). Default to authoring as an agent when it is not possible to clarify if a maintainer's handle should be set as the author.
- Pushing to the upstream is by default not allowed, unless otherwise requested.
- Branches that include coding agents commits require manual PR creation and test triggering by the `ewccli` maintainer team.
- Do not reference GitHub issues, PRs, tasks or "regressions" in code or tests: no section-title comments or banners (e.g. `# --- External IP (issue #220) ---`), no issue numbers in docstrings or comments, and no test names like `test_issue_259_*`. Name and describe tests by the behaviour they check; issue references belong in commit messages and PR descriptions.
- Available GitHub workflows run unittest and end-to-end tests for supported Ansible Items.
- End-to-end tests are not supposed or allowed to run from any runtime other than that of GitHub shared-runner, mainly because OpenStack credentials to the sandbox tenancy are ingested as GitHub Actions
- The EWCCLI maintainer team is the only allowed and responsible for end-to-end tests run, and feedback to the contributors (i.e. end-to-end tests failure logs).
- When a change alters the commands, architecture or conventions described here, update `AGENTS.md` in the same change. `CLAUDE.md` is a symlink to this file, so keep it that way rather than duplicating content.
