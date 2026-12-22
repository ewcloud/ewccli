# EWCCLI agent guide 

## Overview

`ewccli` is the European Weather Cloud (EWC) CLI, installed as the `ewc` command (entry point `ewccli.ewccli:cli`). It provisions OpenStack VMs on EWC sites (ECMWF and EUMETSAT federees) and deploys EWC Community Hub "Items" onto them, those annotated EWCCLI-compatible and belonging to the Ansible technology. 
It can also interact with OpenStack infrastructure resources like security groups, keypairs and volumes directly, not just VMs.
In the future, the CLI ought to support to Items belonging to the Terraform technology, which include their on deployment manifest and can modify many more OpenStack resources.
Only Ubuntu with Python 3.10–3.14 are officially supported.

## Commands

```bash
python3 -m venv ewcclienv         # create a puthon virtual environment if non exists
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
- **`configuration.py`**: a single `config` object (`EWCCLIConfiguration`) holding all site-specific data, all keyed by federee → region (enums in `enums.py`). This includes auth URLs, default/GPU images and their OpenStack names, flavours, networks, security groups, image→SSH-user mapping, and paths under `~/.ewccli/`. Put new hardcoded values here instead of in command code. Env toggles include `EWC_CLI_DEBUG_LEVEL`, `EWC_CLI_DRY_RUN`, and `EWC_CLI_HUB_DOWNLOAD_ITEMS`.
- **Profiles (`profile.py`, `commands/login_command.py`)**: `ewc login` validates the tenant, federee, and region, generates or reuses SSH keys (`ssh_keys_manager.py`), and saves a `ProfileData` (pydantic) in the INI file `~/.ewccli/profiles` through `ProfileStore`. The `hub` and `infra` commands load a profile (`--profile`, falling back to `default`) to get credentials, federee, region, and SSH keys.
- **Shared click options and helpers (`commands/commons.py`)**: reusable option decorators (`openstack_options`, `openstack_optional_options`, `ssh_options`, `ssh_options_encoded`, `login_options`) plus rich table rendering. **`commands/commons_infra.py`** contains the VM-provisioning logic shared by `infra create` and `hub deploy`. That covers `CreateServerInputs`, image-name normalization (short names like `Rocky-9` resolve to the latest matching OpenStack image), flavour/image defaults per site, checks for conflicts with an existing server, IP resolution, and `create_server_command`.
- **`hub` command (`commands/hub/`)**:
  1. The group callback downloads the catalog (`items.yaml` from the ewc-community-hub GitHub repo) to `~/.ewccli/items.yaml` (`utils.download_items`). `--path-to-catalog` or `EWC_CLI_PATH_TO_CATALOGUE` can point to a local catalog instead.
  2. Only items whose annotations mark them as deployable and EWCCLI-compatible are offered (`hub_utils.verify_item_is_deployable`).
  3. `deploy` then: validates the user's `--item-inputs` against the item's `values.inputSpec` (built into a dynamic pydantic model), clones the item source into `~/.ewccli/outputs/<item>-<version>` (git URL or local path, see `classify_source`), creates the VM through `commons_infra`, optionally waits for DNS, and runs the item's playbook (`hub_backends.run_ansible_playbook_item` → `backends/ansible/backend_ansible.py`, built on `ansible-runner`).
  4. Federee-specific Ansible variables come from `HUB_ENV_VARIABLES_MAP` in `hub_backends.py`.
- **Backends (`backends/`)**: thin wrappers around the external systems. `openstack/backend_ostack.py` (`OpenstackBackend`, using openstacksdk) is used by `hub` and `infra`, `ansible/` is used by `hub`, and `kubernetes/` is WIP.

The item metadata schema (`values.inputSpec`, `osImageName`, `osSecurityGroups`, `pathToMainFile`, `ewccli.externalIP`, etc.) is defined by the external [ewc-community-hub](https://github.com/ewcloud/ewc-community-hub) repo. The README's "Test Items unreleased or from private sources" section has a sample catalog.

## Conventions


- Commits must follow Conventional Commits (`feat:`, `fix:`, `refactor:`, `chore:`, …). CI semantic-release uses them to update `CHANGELOG.md`, bump the version, and tag releases. Don't edit `CHANGELOG.md` or the version by hand.
- Every source file starts with the GPL-3.0-or-later license header used in existing files.
- Logging goes through `ewccli.logger.get_logger(__name__)`. User-facing errors are raised as click.ClickException`.
- When developing (features, fixes or refactoring), unittests relevant to the scope of the issue need to be updated in accordance, and successfully pass before the branch can be considered ready to merge (virtual python environment is available at `./ewcclienv`). 
- Adding new lint ignore docstrings is not allowed; this is to prevent code quality dropping over time.
- Adding excesive docstrings in the body of functions is considered bad-practice.
- Main README should be kept concise and human-friendly. Avoide re-documenting technical implementation details that should otherwise clear on the source code directly.



## Developement & Test Automation
- When tasked to make commits, clarify who should be added as author; if an agent's GitHub handle should be set as author or co-author, include the correct LLM name (i.e. "Claude Fable 5.2 <noreply@anthropic.com>")
- Pushing to the upstream is by default not allowed, unless otherwised request.
- Branches that include coding agents commits require manual PR creation and test triggering by the `ewccli` maintainer team.
- Do not reference GitHub issues, PRs, tasks or "regressions" in code or tests: no section-title comments or banners (e.g. `# --- External IP (issue #220) ---`), no issue numbers in docstrings or comments, and no test names like `test_issue_259_*`. Name and describe tests by the behaviour they check; issue references belong in commit messages and PR descriptions. This is considered bad-practice.
- Function, method and class docstrings use the reStructuredText (reST/Sphinx) style: a short summary, then `:param <name>:`, `:return:` and `:raises <Exception>:` fields where relevant. Omit `:type:`/`:rtype:` when type hints already cover them. Don't use Google, NumPy or Epytext styles.
- Available GitHub workflows run unittest and end-to-end tests for supported Ansible Items. 
- End-to-end tests are not supposed or allowed to run from any runtime other than that of GitHub shared-runner, mainly because OpenStack credentials to the sandbox tenancy are ingested as GitHub Actions 
- The EWCCLI maintainer team is the only allowed and responsible for end-to-end tests run, and feedback to the contributors (i.e. end-to-end tests failure logs).



