<!-- PROJECT LOGO -->
<br />
<div align="center">
  <a href="https://europeanweather.cloud/community-hub/ewc-cli">
    <img src="https://raw.githubusercontent.com/ewcloud/ewc-community-hub/refs/heads/main/logos/EWCLogo.png" alt="Logo" width="80" height="80">
  </a>

  <h3 align="center">ewccli</h3>

  <p align="center">
    European Weather Cloud Command Line Interface
    <br />
    <a href="https://confluence.ecmwf.int/x/u0XOIQ#CommunityHubToolingDeployingviaewccli-VideoDemo">Watch Demo</a>
    &middot;
    <a href="https://github.com/ewcloud/ewccli/issues">Report Bugs</a>
    &middot;
    <a href="https://github.com/ewcloud/ewccli/issues">Request Features</a>
    &middot;
    <a href="mailto:support@europeanweather.cloud">Get Support</a>
  </p>
</div>

<!-- TABLE OF CONTENTS -->
<details>
  <summary>Table of Contents</summary>
  <ol>
    <li><a href="#introduction">Introduction</a></li>
    <li><a href="#prerequisites">Prerequisites</a>
      <ul>
        <li><a href="#openstack-inputs">Openstack Inputs</a></li>
      </ul>
    </li>
    <li><a href="#installing">Installing</a>
      <ul>
        <li><a href="#installing-with-pip-from-pypi">Installing with PIP from PyPI</a></li>
        <li><a href="#installing-with-conda-from-conda-forge">Installing with conda from conda-forge</a></li>
        <li><a href="#installing-from-source">Installing from source</a></li>
        <li><a href="#installing-in-a-container">Installing in a container</a></li>
      </ul>
    </li>
    <li><a href="#getting-started">Getting started</a></li>
    <li><a href="#login-to-prepare-the-environment">Login to prepare the environment</a></li>
    <li><a href="#list-items-in-the-catalog">List Items in the catalog</a></li>
    <li><a href="#deploy-items-from-the-catalog">Deploy Items from the catalog</a></li>
    <li><a href="#command-line-flags-and-override-precedence">Command-line flags and override precedence</a>
      <ul>
        <li><a href="#common-flags">Common flags</a></li>
        <li><a href="#override-precedence">Override precedence</a></li>
        <li><a href="#examples">Examples</a></li>
      </ul>
    </li>
    <li><a href="#external-ip-override-fix-issue-220">External IP override fix (issue 220)</a></li>
    <li><a href="#test-items-unreleased-or-from-private-sources">Test Items unreleased or from private sources</a>
      <ul>
        <li><a href="#preparing-a-test">Preparing a test</a></li>
        <li><a href="#running-a-test">Running a test</a></li>
      </ul>
    </li>
    <li><a href="#backends">Backends</a>
      <ul>
        <li><a href="#openstack">Openstack</a></li>
        <li><a href="#ansible">Ansible</a></li>
        <li><a href="#terraform">Terraform</a></li>
        <li><a href="#kubernetes">Kubernetes</a></li>
      </ul>
    </li>
    <li><a href="#sw-bill-of-materials-sbom">SW Bill of Materials</a>
      <ul>
        <li><a href="#dependencies">Dependencies</a></li>
        <li><a href="#buildedittest-dependencies">Build/Edit/Test Dependencies</a></li>
      </ul>
    </li>
    <li><a href="#changelog">Changelog</a></li>
    <li><a href="#contributing">Contributing</a></li>
    <li><a href="#development">Development</a></li>
    <li><a href="#code-styling">Code Styling</a></li>
      <ul>
        <li><a href="#resolving-style-issues">Resolving Style Issues</a></li>
      </ul>
    <li><a href="#code-unittesting">Code Unittesting</a></li>
    <li><a href="#coverage-reporting">Coverage Reporting</a></li>
    <li><a href="#documenting">Documenting</a></li>
    <li><a href="#releasing-to-package-registries">Releasing to Package Registries</a></li>
    <li><a href="#copyright-and-license">Copyright and License</a></li>
    <li><a href="#authors">Authors</a></li>
  </ol>
</details>
<!-- NOTE: Header above was inspired on: https://github.com/othneildrew/Best-README-Template -->

## Introduction

The `ewccli` is the European Weather Cloud (EWC) Command Line Interface (CLI). This tool is developed to support EWC users on the use of the EWC services.


## Prerequisites

- You will need a python environment to run the library implementation of this code. Python version **3.10** or higher.
- **git** installed on your operating system. (usually is available to most OS nowadays)

### Openstack inputs

You can use the following [link](https://confluence.ecmwf.int/display/EWCLOUDKB/EWC+-+How+to+request+Openstack+Application+Credentials) to obtain:
- Applications Credentials (ID and secret)

## Installing

We recommend installing **ewccli** inside a **virtual environment** to avoid dependency conflicts with system packages.

### Installing with PIP from PyPI

The EWC CLI Python package is available through [PyPI](https://pypi.org/project/ewccli/):

```bash
pip install ewccli
```

### Installing with conda from conda-forge

> Available since version 0.9.1

The EWC CLI Python package is available through [conda-forge](https://anaconda.org/channels/conda-forge/packages/ewccli/overview):

```bash
conda install conda-forge::ewccli
```


### Installing from source

1. Clone this repository and move into it
```bash
git clone THIS_REPO && cd ewccli
```

2. Create a virtual environment with python version >= 3.10

```bash
python3 -m venv ewcclienv
```

3. Activate the virtual environment

```bash
source ./ewcclienv/bin/activate
```

4. Upgrade pip

```bash
pip install --upgrade pip
```

5. Install the package

```bash
pip install -e .
```

### Installing in a container
> If [Docker](https://www.docker.com/) is your preferred containerization tool, you can replace `podman` with `docker` in the commands below.

You may also run in an completely isolated environment using containerization. After cloning the repository and `cd` into it.

1. Clone this repository and move into it
```bash
git clone THIS_REPO && cd ewccli
```

2. Create a wheel package (`./dist/ewccli-<version>-py3-none-any.whl`)

```bash
pip install -q build
```

```bash
python3 -m build
```

3. Build an image including the package previously created

```bash
podman build --no-cache -t ewccli -f ./Containerfile .
```

4. Start a container with an interactive shell

```bash
podman run -it --rm  --workdir /home/ewccli --entrypoint /bin/bash ewccli
```

## Getting started

Then run `ewc` to verify everything works:

![ewccli-default](https://raw.githubusercontent.com/ewcloud/ewccli/main/images/ewccli-default.png)

If you get a WARNING like `WARNING: The script ewc is installed in '~/.local/bin' which is not on PATH.` Add the following to your profile configuration file:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.profile
```

## Login to prepare the environment

```bash
ewc login
```

IMPORTANT:

- For credentials and profile settings, EWC CLI uses the following order of importance:
    - env variables (for example `OS_APPLICATION_CREDENTIAL_ID` / `OS_APPLICATION_CREDENTIAL_SECRET`)
    - CLI config (the saved profile under `~/.ewccli/profiles`)
    - any other config (e.g. OpenStack `clouds.yaml` or Kubernetes `kubeconfig` file)
- For deployment flags and item settings, the precedence is different: explicit
  command-line flags win over environment variables, which win over catalog
  values. See [Override precedence](#override-precedence).

All your profiles are saved under `~/.ewccli/profiles`

You can manually add profiles in the same file and the ewccli can use them already.

Info required for a profile:
```
[my-profile]
federee = EUMETSAT or ECMWF
region = CCI1 or CCI2 or ECIS-R1 or ECIS-R2
tenant_name = eumetsat-ewc-communityhub
application_credential_id =
application_credential_secret =
ssh_public_key_path =
ssh_private_key_path =
```

## List Items in the catalog

The following command shows the current available Items. Official Items are listed [here](https://github.com/ewcloud/ewc-community-hub/blob/main/items.yaml).

```bash
ewc hub list
```
![ewccli-hub-list](https://raw.githubusercontent.com/ewcloud/ewccli/main/images/ewccli-hub-list.png)


## Deploy Items from the catalog

![ewccli-hub-deploy](https://raw.githubusercontent.com/ewcloud/ewccli/main/images/ewccli-hub-deploy.png)

```bash
ewc hub deploy ITEM
```
where ITEM is taken from `ewc hub list` command under Item column.

## Command-line flags and override precedence

Every command supports `-h` / `--help`. For the authoritative and up-to-date
list of options, run:

```bash
ewc hub deploy --help
ewc infra create --help
```

Most flags also have an equivalent `EWC_CLI_*` environment variable, which is
useful in CI jobs and scripts.

### Common flags

| Flag | Environment variable | Applies to | What it does |
|------|----------------------|------------|--------------|
| `--server-name` | `EWC_CLI_SERVER_NAME` | `hub deploy` | Name of the target VM (defaults to the item name). |
| `--profile` | `EWC_CLI_LOGIN_PROFILE` | `hub deploy`, `infra` | Selects a saved profile from `~/.ewccli/profiles`. For `infra`, put it before the subcommand: `ewc infra --profile NAME create ...`. |
| `--item-inputs`, `-iu` | `EWC_CLI_ITEM_INPUTS` | `hub deploy` | Supplies non-sensitive item inputs as `key=value`; can be repeated. Lists/dicts use YAML syntax. Secrets are rejected here; see [Sensitive item inputs](#sensitive-item-inputs). Inputs the item declares as `str` are taken literally (e.g. `8080` or `no` stay strings). |
| `--image-name`, `-ig` | `EWC_CLI_OPENSTACK_IMAGE_NAME` | `hub deploy`, `infra create` | Overrides the catalog `values.osImageName`, or selects the OpenStack image for plain VMs. |
| `--flavour-name`, `-fr` | `EWC_CLI_OPENSTACK_FLAVOUR_NAME` | `hub deploy`, `infra create` | Overrides the catalog `values.osFlavorName` (or the federee/region default). |
| `--external-ip` / `--no-external-ip` | `EWC_CLI_EXTERNAL_IP` | `hub deploy`, `infra create` | Enables or explicitly disables a public floating IP. Overrides `ewccli.externalIP` from the catalog (see [issue 220](#external-ip-override-fix-issue-220)). |
| `--jumphost` | `EWC_CLI_JUMPHOST` | `hub deploy` | Runs the item Ansible playbook through an SSH jumphost at this IP address or hostname, connecting to the VM's internal IP. |
| `--networks`, `-n` | `EWC_CLI_OPENSTACK_NETWORKS` | `hub deploy`, `infra create` | Selects OpenStack networks. |
| `--security-groups`, `-sg` | `EWC_CLI_OPENSTACK_SECURITY_GROUPS` | `hub deploy`, `infra create` | Overrides the catalog `values.osSecurityGroups`. |
| `--keypair-name`, `-kp` | `EWC_CLI_OPENSTACK_KEYPAIR_NAME` | `hub deploy`, `infra create` | Selects the OpenStack keypair (default: `<user>-ewccli-keypair`). |
| `--root-volume` | — | `hub deploy`, `infra create` | Root disk size in GB when boot-from-volume is enabled (default: 50). |
| `--extra-volume` | — | `hub deploy`, `infra create` | Attaches an additional disk of the given size in GB; can be repeated. |
| `--dry-run` | `EWC_CLI_DRY_RUN` | `hub deploy`, `infra create` | Simulates the operation without making changes in the cloud. |
| `--force` | `EWC_CLI_FORCE` | `hub deploy`, `infra create` | Forces refresh/recreation of resources such as the cloned item sources. |
| `--path-to-catalog` | `EWC_CLI_PATH_TO_CATALOGUE` | `hub` (group) | Uses a custom catalog file. It must be placed **before** `list`, `show` or `deploy`. |

Notes on multi-value flags:

- On the command line, repeat the flag: `--security-groups default --security-groups ssh`.
- In environment variables, use comma-separated values:
  `EWC_CLI_OPENSTACK_SECURITY_GROUPS=default,ssh`.

### Override precedence

For `hub deploy`, settings are resolved in this order, highest priority first:

1. Flags you pass explicitly, for example `--flavour-name` or `--external-ip`.
2. Matching `EWC_CLI_*` environment variables.
3. Item metadata in the catalog (`values.*` and `ewccli.*`).
4. EWC CLI built-in defaults (for example, a 50 GB root volume and the
   `<user>-ewccli-keypair` keypair).

What this means in practice:

- Either `--external-ip` or `--no-external-ip` always overrides
  `ewccli.externalIP` in the catalog. If you pass neither, the catalog value
  is used; if the catalog does not define the key, no public IP is requested.
- `--flavour-name`, `--image-name` and `--security-groups` override the
  corresponding `values.osFlavorName`, `values.osImageName` and
  `values.osSecurityGroups` catalog values. A warning panel is shown when
  your choice differs from the flavour, security groups or external IP
  recommended by the item.
- Values supplied with `--item-inputs` override the defaults declared in
  `values.inputSpec`. Inputs without a default must be supplied by the user.
- For `infra create` there is no catalog, so an unspecified external IP flag
  means no public IP.
- Credentials follow the separate rules described in
  [Login to prepare the environment](#login-to-prepare-the-environment):
  `OS_APPLICATION_CREDENTIAL_*` variables and `clouds.yaml` can take
  precedence over values given to `ewc login`.

### Examples

Deploy an item with the defaults recommended by the catalog:

```bash
ewc hub deploy ecmwf-data-flavour
ewc hub deploy ecmwf-data-flavour --profile my-profile --server-name TOTO
```

Override the catalog recommendation for the public IP (this is the behavior
fixed on the `fix-floating-ip` branch):

```bash
# The catalog may say externalIP: false; this still requests a floating IP
ewc hub deploy ecmwf-data-flavour --server-name TOTO --external-ip

# Explicitly keep a VM private, even if the catalog requests a public IP
ewc hub deploy my-item --no-external-ip

# Run Ansible through an existing VM or load-balanced host as a jumphost
ewc hub deploy my-item --no-external-ip --jumphost jumphost.example.org

# The same setting via environment variable (an explicit CLI flag still wins)
EWC_CLI_EXTERNAL_IP=true ewc hub deploy ecmwf-data-flavour --server-name TOTO
```

Override image, flavour, network and disk settings:

```bash
ewc hub deploy my-item \
  --image-name "Ubuntu 24.04" \
  --flavour-name 8cpu-16gbmem \
  --security-groups default --security-groups ssh \
  --networks my-network \
  --root-volume 100 \
  --extra-volume 50 --extra-volume 100 \
  --keypair-name my-keypair
```

Provide item inputs on the command line or via an environment variable:

```bash
ewc hub deploy my-item \
  --item-inputs key1=value1 \
  --item-inputs retries=3 \
  --item-inputs "names=['a', 'b']"

EWC_CLI_ITEM_INPUTS="key1=value1,retries=3,names=['a', 'b']" ewc hub deploy my-item
```

### Sensitive item inputs

Inputs declared `sensitive: true` (also `secret: true` or `no_log: true`) in
`values.inputSpec` are never accepted through `--item-inputs` or
`EWC_CLI_ITEM_INPUTS`. Those channels put the value in shell history, process
listings and CI logs: the CLI forwards inputs to Ansible as JSON `--extra-vars`.

Instead, export one masked variable per secret from your secret manager or CI
system, named `EWC_CLI_SECRET_<INPUT_NAME>` (upper-case, with `-` replaced by
`_`), and run the deploy normally:

```bash
export EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY="$(vault read -field=key secret/ewc/s3)"
export EWC_CLI_SECRET_VMAUTH_ADMIN_PASSWORD="$(vault read -field=password secret/ewc/loghub)"

ewc hub deploy my-item --item-inputs tenancy_name=my-tenancy
```

Example CI configuration (GitHub Actions; the same idea applies to GitLab CI
masked variables or any other secret manager):

```yaml
env:
  EWC_CLI_SECRET_BUCKET_LOGS_ACCESS_KEY: ${{ secrets.BUCKET_LOGS_ACCESS_KEY }}
  EWC_CLI_SECRET_BUCKET_LOGS_SECRET_KEY: ${{ secrets.BUCKET_LOGS_SECRET_KEY }}
```

The CLI reads these variables, checks that every sensitive input is present,
and forwards only a `lookup('env', ...)` expression to Ansible. Secret values
are excluded from the command line, the ansible-runner `args` file and CLI
logs (Ansible task output is masked as well). A sensitive value supplied on the
command line fails with a clear error instead of being deployed.

For S3-based items, use a **dedicated, rotatable credential scoped to read-only
access to the `bucket-logs` prefix only**. A minimal policy looks like:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::<bucket>",
      "Condition": {"StringLike": {"s3:prefix": "bucket-logs/*"}}
    },
    {
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::<bucket>/bucket-logs/*"
    }
  ]
}
```

Never reuse a bucket-owner or write-capable key, and never commit the
credential to the item repository or catalogue.

Use a custom catalog, simulate a deployment, or create a plain VM without an
item:

```bash
ewc hub --path-to-catalog ./custom_catalog.yaml list
ewc hub --path-to-catalog ./custom_catalog.yaml show my-item
ewc hub --path-to-catalog ./custom_catalog.yaml deploy my-item --external-ip

ewc hub deploy my-item --dry-run

ewc infra --profile my-profile create my-vm --external-ip
ewc infra create private-vm --no-external-ip
```

## External IP override fix (issue 220)

[Issue #220](https://github.com/ewcloud/ewccli/issues/220) reported that
`ewc hub deploy ... --external-ip` was silently ignored when an item defined
`ewccli.externalIP: false` (for example `ecmwf-data-flavour`), and that there
was no way to turn off a catalog-requested public IP from the command line.
In versions 0.9.3 and 0.10.0 the catalog value was applied after the CLI
value, so the catalog always won — including over `EWC_CLI_EXTERNAL_IP`.

The current `fix-floating-ip` branch fixes this by resolving the flag first
and falling back to the catalog only when the user did not pass a flag:

- `--external-ip` (or `EWC_CLI_EXTERNAL_IP=true`) now enables a floating IP
  even when the catalog says `externalIP: false`.
- `--no-external-ip` (or `EWC_CLI_EXTERNAL_IP=false`) now disables it even
  when the catalog says `externalIP: true`.
- If neither form is given, the catalog value is still honoured; items
  without `ewccli.externalIP` remain private by default.
- A warning panel is printed when your explicit choice differs from the item
  recommendation.
- `ewc infra create` is unaffected: omitting the flag means no external IP.

This fix is implemented in this checkout on branch `fix-floating-ip`
(commit `9153140`). It is **not** part of the 0.10.0 release; it becomes
available in a released version once the branch is merged and released. To
get the corrected behavior before then, use this branch.

## Test Items unreleased or from private sources

If you would like to test the deployment of:
* **an Item with private source code (local or remote)**

  OR
* **a new Item, not yet published in the EWC Community Hub**

  OR

* **a new version of an Item, not yet updated in the EWC Community Hub**

you can take advantage of the `--path-to-catalog` to point the EWCCLI to the correct source location, and deploy the Item to your target tenant of choice.

### Preparing a test
Create a local catalogue file, named `./custom_catalog.yaml`, with the complete metadata for your Item.

 For reference see the example excerpt of Item metadata, with optional EWCCLI compatibility, enclosed in red below. You can find more concrete examples by browsing over [metadata of Items already indexed in the catalog](https://github.com/ewcloud/ewc-community-hub/blob/main/items.yaml). Additionally, all details about required or optional attributes can be found on the [schema documentation](https://github.com/ewcloud/ewc-community-hub/blob/main/docs/schema-reference/items/v1alpha1.md).

![Item Metadata Excerpt, published on GitHub](https://raw.githubusercontent.com/ewcloud/ewccli/main/images/item-metadata-excerpt.png)

Attributes of particular interest during Item development and testing include:
- `ewccli.externalIP` requests a public floating IP address for the target VM. Passing `--external-ip` or `--no-external-ip` on the command line overrides this catalog value; see [Command-line flags and override precedence](#command-line-flags-and-override-precedence) and [issue #220](#external-ip-override-fix-issue-220).
- `sources`, which can be:
    - Public GIT repository URI
    - Absolute path to a local directory with the Item. The path needs to point to an existing non-empty directory. EWCCLI only reads this directory: it does not create or delete `env/`, `artifacts/`, `args` or inventory files in it (Ansible Runner files are kept in a temporary directory under `~/.ewccli/outputs`, removed after each run).
- `values.inputSpec` is the list of inputs you want the user to be able to provide. Any input without default values is treated as required; users can set them when prompted during deployment, or by passing the `--item-inputs` arg as part of the deploy command. Every entry needs a `name` and a `type`; see [Item input types](#item-input-types).
- `values.osImageName`, which can be:
    - The full name of one of the OpenStack image listed on the [EWC Knowledge Base](https://confluence.ecmwf.int/x/pU2xG)
    - The short name of the the OpenStack image; the EWCCLI will auto-resolve to the latest available minor version for the specified operative system
- `values.osFlavorName` is the OpenStack flavor (e.g. `4cpu-4gbmem`) used as default for the target VM during deployment of an hub item; it can be overridden with the `--flavour-name` CLI flag. If omitted, the federee/region default flavour is used.
- `values.osSecurityGroups` is a list of OpenStack Security Groups assigned to the target VM such that network traffic can reach it on certain ports. It can be overridden with the `--security-groups` CLI flag.
- `values.pathToMainFile` is the path of the Ansible playbook, relative to the root of your directory or repository. It must point to an existing file inside the Item: absolute paths, and paths that lead outside the Item through `..` or a symlink, are rejected before any VM is created (also with `--dry-run`).
- `values.pathToRequirementsFile` is the path of the Ansible role requirements file, relative to the root of your directory or repository (default: `requirements.yml`). The same rules as for `pathToMainFile` apply, except that the file may be missing.


### Item input types
The `type` of each `values.inputSpec` entry declares what values the input accepts. The EWCCLI checks every input value against it (user-provided values and catalogue defaults alike) before deploying.

The `type` of each `values.outputSpec` entry follows the same rules. The EWCCLI does not use outputs yet, but `ewc hub deploy` still rejects an Item whose `outputSpec` declares an unsupported type, lacks a `type` or `name`, or repeats a `name`.

Type declarations are parsed, never executed, and only the following are supported:

| Declaration | Accepts |
|-------------|---------|
| `str`, `int`, `float`, `bool` | A single value of that type, or one that converts to it (see below) |
| `List[T]` | A list whose elements are `T` |
| `Dict[str, T]` | A mapping from strings to `T` |
| `Optional[T]` | `T` or `null` |
| `Union[T1, T2, ...]` | Any of the listed types (`None` may be one of them, but not the only one) |

`T` can be any supported declaration, e.g. `Optional[List[str]]` or `Dict[str, List[int]]`. Dictionary keys must be `str`. Declarations are limited to 200 characters.

Values are checked in pydantic's lax mode, so a value that converts to the declared type without loss is accepted: `"5"`, `5.0` or `true` for `int`, `"1.5"` or `3` for `float`, `"yes"`, `"off"` or `1` for `bool`, and `["1"]` for `List[int]`. The value is passed to the playbook as given, not converted, so playbooks should not rely on the exact type. Values given in `--item-inputs` are read as YAML, so `replicas=5` is already the integer `5`.

Anything else is a catalogue error. This includes `Any` (every input must have a concrete type), bare `List` or `Dict` without type parameters, lowercase generics such as `list`, `dict`, `list[T]` or `dict[str, T]`, the `T1 | T2` union syntax (use `Union[T1, T2]` or `Optional[T]`), and other constructs such as `Tuple`, `Set`, `bytes`, `Literal`, `typing.List` or a misspelt name. An unsupported type is never treated as `Any`: `ewc hub deploy` stops before cloning the Item or creating any resource, and names the Item and the offending input or output.

The following are catalogue errors too:
- an entry without a `type`;
- two entries with the same `name`;
- an input `name` that the EWCCLI cannot validate: one starting with `_`, or one that pydantic refuses as a field name, such as `model_config` or `model_dump`.

### Running a test
Once metadata is correct and complete, execute `list`, `show` or `deploy` commands as needed. Note that `--path-to-catalog` is a `hub` group option, so it goes before the subcommand, and `show`/`deploy` require the item name:

```bash
ewc hub --path-to-catalog ./custom_catalog.yaml list
ewc hub --path-to-catalog ./custom_catalog.yaml show my-item
ewc hub --path-to-catalog ./custom_catalog.yaml deploy my-item
```

You can combine it with any of the flags described above, for example:

```bash
ewc hub --path-to-catalog ./custom_catalog.yaml deploy my-item \
  --external-ip \
  --item-inputs key1=value1
```

## Backends

This section described the backends used and which commands are backed by those backends.

### Openstack

Used by infra and hub subcommands.

### Ansible

Used by hub subcommand.

### Terraform

Used by hub subcommand. (COMING SOON)

### Kubernetes

Used by dns, s3, k8s subcommmands. (COMING SOON)

## SW Bill of Materials (SBoM)

### Dependencies
The following dependencies are not included in the package but they are required and will be downloaded at build or compilation time:

| Dependency | Version | License | Home URL |
|------|---------|---------|--------------|
| requests | 2.32.5 | Apache Software License (Apache-2.0) | https://requests.readthedocs.io/en/latest |
| click | 8.1.8 | BSD-3-Clause | https://github.com/pallets/click |
| rich | 14.1.0 | MIT License | https://github.com/Textualize/rich |
| rich-click | 1.8.9 | MIT License | https://pypi.org/project/rich-click |
| prompt_toolkit | 3.0.51 | BSD-3-Clause License | https://python-prompt-toolkit.readthedocs.io/en/stable |
| pyyaml | 6.0.2 | MIT License | https://pyyaml.org |
| cryptography | >=46.0.2,<52 | Apache-2.0 OR BSD-3-Clause | https://github.com/pyca/cryptography |
| openstacksdk | >=4.6.0,<5 | Apache Software License (Apache-2.0) | https://docs.openstack.org/openstacksdk/latest/ |
| ansible | 10.5.0 | GNU General Public License v3 or later (GPLv3+) (GPL-3.0-or-later) | https://www.redhat.com/en/ansible-collaborative |
| ansible-runner | 2.4.1 | Apache Software License (Apache Software License, Version 2.0) | https://ansible.readthedocs.io/projects/runner/en/latest |
| kubernetes | 33.1.0 | Apache Software License (Apache License Version 2.0) | https://github.com/kubernetes-client/python |
| pydantic | 2.12.5 | MIT License | https://github.com/pydantic/pydantic |


### Build/Edit/Test Dependencies
The following dependencies are only required for building/editing/testing the software:

| Dependency | Version | License | Home URL |
|------|---------|---------|--------------|
| pytest | 8.4.1  | MIT License (MIT) | https://docs.pytest.org/en/latest |
| pytest-html | 4.1.1 | MIT License (MIT)   | https://github.com/pytest-dev/pytest-html  |
| pytest-mock | 3.14.1  | MIT License (MIT) | https://github.com/pytest-dev/pytest-mock |
| coverage | 7.10.5  | Apache Software License (Apache License Version 2.0) | https://github.com/nedbat/coveragepy |
| pre-commit | 4.3.0  | MIT License (MIT) | https://github.com/pre-commit/pre-commit  |
| sphinx | 8.1.3  | BSD-2-Clause License | https://www.sphinx-doc.org/en/master |
| sphinx-click | 6.0.0  | MIT License (MIT) | https://github.com/click-contrib/sphinx-click |
| sphinx-rtd-theme | 3.0.2  | MIT License (MIT) | https://sphinx-rtd-theme.readthedocs.io/en/stable |
| pydeps | 3.0.1  | BSD-2-Clause License | https://github.com/thebjorn/pydeps  |

## Changelog
All notable changes (i.e. fixes, features and breaking changes) are documented
in the [CHANGELOG.md](./CHANGELOG.md).

## Contributing
Thanks for taking the time to join our community and start contributing!

Please make sure to:

- Familiarize yourself with our [Code of Conduct](./CODE_OF_CONDUCT.md) before
contributing.

- See [CONTRIBUTING.md](./CONTRIBUTING.md) for instructions on how to request
or submit changes.

## Development

1. Fork this repository and move into it
```bash
git clone https://github.com/ewcloud/ewccli.git && cd ewccli
```

2. Activate the virtual environment

```bash
source ./ewcclienv/bin/activate
```

3. Install the package for testing
```bash
pip install -e .[test]
```

5. Modify the local code and test changes.

6. Push code to your fork and open a pull request.

## Code Styling
Execute all linting tests by running:

```bash
pre-commit run --all-files
```
This will provide you with hints about:
* Basic format of the files (i.e. spacing, line breaking, etc.) using `black`
* [PEP](https://peps.python.org/) standars infringement flagged by `flake8`
* Static typing and type hinting recommendations given by `mypy`

### Resolving Style Issues

To enforce basic formating issues , run:
```bash
black ./
```

Currently, there is no automated way of addressing errors raised by `flake8` and `mypy`.
To resolve those, check the logs from the `pre-commit` execution, understand the type of error and adjust the code accordingly.

## Code Unittesting

Execute all tests in all test files by running:

```bash
pytest
```

Execute all tests in a test file
```bash
pytest ewccli/tests/ewccli_commands_hub_deploy_server_test.py
```

Execute a specific test in a file
```bash
pytest ewccli/tests/ewccli_commands_hub_deploy_server_test.py::test_no_matching_images
```

Execute a specific test in a file with verbose
```bash
pytest -vv ewccli/tests/ewccli_commands_hub_deploy_server_test.py::test_no_matching_images
```

### Coverage Reporting

Generate unittest coverage reports in standard formats by executing:

```bash
coverage run --module pytest --no-header --verbose -ra --junitxml=coverage.xml --html=coverage.html
```

## Documenting
Generate documentation from source code docstrings:

```bash
sphinx-build -b html docs/source/ Documentation/
```

## Releasing to Package Registries

Checkout [RELEASING.md](./RELEASING.md) for details.


## Copyright and License
Copyright © EUMETSAT, ECMWF 2026

The provided code and instructions are licensed under [GPLv3+](./LICENSE).
They are intended to automate the setup of an environment that includes
third-party software components.
The usage and distribution terms of the resulting environment are
subject to the individual licenses of those third-party libraries.

Users are responsible for reviewing and complying with the licenses of
all third-party components included in the environment.

Contact [EUMETSAT](http://www.eumetsat.int) for details on the usage and distribution terms.

## Authors
* [**Francesco Murdaca**](mailto:francesco.murdaca@eumetsat.int) - *Initial work and maintainer* - [EUMETSAT](http://www.eumetsat.int)
