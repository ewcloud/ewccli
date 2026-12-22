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
from typing import List, Optional, Tuple, Dict, Any

import ansible_runner

from ewccli.utils import run_command_from_host
from ewccli.logger import get_logger

_LOGGER = get_logger(__name__)


class AnsibleBackend:
    """Ansible backend class."""

    def run_ansible_live(  # noqa: CCR001, CFQ002
        self,
        working_directory_path: str,
        cmdline: List[str],
        description: Optional[str] = None,
        host: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        extra_vars: Optional[str] = None,
    ) -> int:
        """Run an Ansible task via ansible-runner and stream output live.

        :param working_directory_path: Ansible Runner's private_data_dir.
        :param host: Host pattern, used only for logging.
        :param extra_vars: --extra-vars equivalent.
        :returns: The runner's return code.
        """
        _LOGGER.info(
            'Running: "%s" -> on host: "%s"',
            description or "Ansible task",
            host or "N/A",
        )

        def _handle_event(event: Dict[str, Any]) -> None:
            stdout = event.get("stdout")
            if stdout:
                _LOGGER.debug(stdout)

            if event.get("event") in ("runner_on_failed", "runner_on_unreachable"):
                msg = f"❌ Task '{description}' failed on host '{host}'"
                _LOGGER.error(msg)

        run_args = dict(  # noqa: C408
            # Relative paths in cmdline resolve against private_data_dir, not the CWD.
            private_data_dir=working_directory_path,
            envvars=env,
            cmdline=cmdline,
            extravars=extra_vars if extra_vars else None,
            # verbosity = 3,
            event_handler=_handle_event,
        )
        args_path = os.path.join(working_directory_path, "args")

        command_args = list(cmdline)
        if extra_vars:
            command_args.extend(["--extra-vars", extra_vars])

        # Runner parses the args file with shlex.split, so each argument must be quoted.
        command = shlex.join(command_args)

        if not os.path.exists(args_path):
            with open(args_path, "w") as f:
                f.write(command)

        thread, runner = ansible_runner.run_async(json_mode=False, **run_args)

        thread.join()

        if os.path.exists(args_path):
            os.remove(args_path)

        # Artifacts hold the full run logs; keep them when debugging.
        for repo_name in ["env", "artifacts"]:
            repo_path = os.path.join(working_directory_path, repo_name)
            if os.path.exists(repo_path):
                _LOGGER.debug(f"Deleting folder: {repo_path}")
                shutil.rmtree(repo_path)
            else:
                _LOGGER.debug(f"Folder does not exist: {repo_path}")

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
