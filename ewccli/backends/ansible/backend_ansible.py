#!/usr/bin/env python
#
# Package Name: ewccli
# License: GPL-3.0-or-later
# Copyright (c) 2025 EUMETSAT, ECMWF for European Weather Cloud
# See the LICENSE file for more details


"""Ansible backend methods."""

import os
import shlex
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Tuple, Dict, Any

import ansible_runner

from ewccli.utils import run_command_from_host
from ewccli.logger import get_logger
from ewccli.secrets import SENSITIVE_INPUT_ENV_PREFIX
from ewccli.secrets import mask_secrets
from ewccli.secrets import secret_values_from_environ

_LOGGER = get_logger(__name__)


@contextmanager
def ansible_private_data_dir(parent: Path) -> Iterator[str]:
    """Create a private ansible-runner directory and always remove it.

    ansible-runner writes ``args``, ``env/`` and ``artifacts/`` into its
    ``private_data_dir``. Using a fresh directory owned by ewccli keeps item
    directories (including local sources) read-only for ewccli.

    :param parent: Directory the private directory is created in.
    :returns: Path to the private directory, removed on exit, also on errors.
    """
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_data_dir = tempfile.mkdtemp(prefix="run-", dir=parent)
    try:
        yield private_data_dir
    finally:
        shutil.rmtree(private_data_dir, ignore_errors=True)


class AnsibleBackend:
    """Ansible backend class."""

    def run_ansible_live(  # noqa: CCR001, CFQ002
        self,
        working_directory_path: str,
        private_data_dir: str,
        cmdline: List[str],
        description: Optional[str] = None,
        host: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        extra_vars: Optional[str] = None,
        secret_env_names: Optional[Dict[str, str]] = None,
        *
    ) -> int:
        """
        Run an Ansible task (playbook or ad-hoc module) and stream output live.

        Parameters:
        - working_directory_path: Item directory. It is only read, and used as
          the working directory of the Ansible process (Runner's project_dir),
          so that Ansible finds the same files and configuration as before.
        - description: Optional description to log.
        - host: Host pattern for ad-hoc module run (optional).
        - env: Dictionary of environment variables (optional).
        - cmdline: command for ansible (optional)
        - extra_vars: --extra-vars equivalent
        - private_data_dir: Runner's private_data_dir, owned by the caller
          (see ansible_private_data_dir). Runner files are written there only.
        - secret_env_names: input name -> masked env var name, used for log masking

        Raises:
        - RuntimeError on failure.
        """
        _LOGGER.info(
            'Running: "%s" -> on host: "%s"',
            description or "Ansible task",
            host or "N/A",
        )

        # Secrets injected through EWC_CLI_SECRET_* may still be echoed by an
        # Ansible task. Mask them before anything reaches the CLI logs.
        secret_values = secret_values_from_environ(secret_env_names)
        # Backwards compatibility: callers that pass secrets through `env`
        # explicitly are masked too (the CLI itself no longer does this).
        secret_values.extend(
            value
            for key, value in (env or {}).items()
            if key.startswith(SENSITIVE_INPUT_ENV_PREFIX)
            and value
            and value not in secret_values
        )

        # --- typed event handler ---
        def _handle_event(event: Dict[str, Any]) -> None:
            stdout = event.get("stdout")
            if stdout:
                _LOGGER.debug(mask_secrets(stdout, secret_values))

            if event.get("event") in ("runner_on_failed", "runner_on_unreachable"):
                msg = f"❌ Task '{description}' failed on host '{host}'"
                _LOGGER.error(msg)

        run_args = dict(  # noqa: C408
            # Note:
            # Runner writes args, env/ and artifacts/ into private_data_dir, so
            # it must never be the item directory. Relative paths in the
            # cmdline would be resolved against project_dir: pass absolute
            # paths for playbooks and inventories.
            private_data_dir=private_data_dir,
            # Runner starts the process in project_dir when it exists, which
            # keeps the item directory as working directory.
            project_dir=working_directory_path,
            envvars=env,
            cmdline=cmdline,
            extravars=extra_vars if extra_vars else None,
            # verbosity = 3,
            event_handler=_handle_event,
        )

        command_args = list(cmdline)
        if extra_vars:
            command_args.extend(["--extra-vars", extra_vars])

        # Runner parses the args file with shlex.split; preserve each argument,
        # including JSON containing apostrophes and paths containing spaces
        # (shlex.join keeps JSON / Jinja quoting intact — a secret lookup
        # expression containing single quotes survives it unchanged).
        command = shlex.join(command_args)

        # Always rewrite the args file: ansible-runner uses it verbatim when
        # present, so a stale file could contain an old (unsafe) command.
        with open(args_path, "w") as f:
            f.write(command)

        # json_mode=True if enabled print all logs.
        runner: Any = None
        try:
            thread, runner = ansible_runner.run_async(json_mode=False, **run_args)

            # Wait for the background thread to finish
            thread.join()
        finally:
            # Remove the args file and the artifacts/env directories (which may
            # contain secret environment files) even if the run raises.
            if os.path.exists(args_path):
                os.remove(args_path)

            # artifacts keep all logs, remove it, but read it if you want to debug
            for repo_name in ["env", "artifacts"]:
                repo_path = os.path.join(working_directory_path, repo_name)
                if os.path.exists(repo_path):
                    _LOGGER.debug(f"Deleting folder: {repo_path}")
                    shutil.rmtree(repo_path)
                else:
                    _LOGGER.debug(f"Folder does not exist: {repo_path}")

        if runner is None:
            raise RuntimeError("Ansible runner did not start")

        # mypy fix: runner.rc is Any → cast to int
        return int(runner.rc)

    def run_ansible(  # noqa: CFQ002
        self,
        description: str,
        command: List[str],
        timeout: Optional[int] = None,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        dry_run: bool = False,
    ) -> tuple[int, str]:
        """Run ansible command."""
        return_code, message = run_command_from_host(
            description=description,
            command=command,
            timeout=timeout,
            cwd=cwd,
            env=env,
            dry_run=dry_run,
        )

        return return_code, message

    def install_ansible_roles(
        self, requirements_path: str, dry_run: bool = False
    ) -> Tuple[int, str]:
        """Install Ansible roles."""
        command = [
            "ansible-galaxy",
            "role",
            "install",
            "-r",
            requirements_path,
            "--force",
        ]
        _LOGGER.info(f"Installing ansible roles from requirements: \n{command}\n")
        return_code, message = run_command_from_host(
            description="Install ansible roles",
            command=command,
            timeout=None,
            # cwd=requirements_path,
            dry_run=dry_run,
        )

        return return_code, message
