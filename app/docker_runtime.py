from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


class DockerError(RuntimeError):
    pass


class DockerRuntime:
    def __init__(self, gateway_container_port: int = 18789) -> None:
        self.gateway_container_port = gateway_container_port

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(args, capture_output=True, text=True)

    def check(self) -> tuple[bool, str]:
        proc = self._run(["docker", "version", "--format", "{{.Server.Version}}"])
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout).strip() or "docker unavailable"
            return False, msg
        return True, proc.stdout.strip()

    def container_exists(self, name: str) -> bool:
        proc = self._run([
            "docker",
            "ps",
            "-a",
            "--filter",
            f"name=^/{name}$",
            "--format",
            "{{.Names}}",
        ])
        return proc.returncode == 0 and name in proc.stdout.splitlines()

    def container_status(self, name: str) -> str:
        proc = self._run(["docker", "inspect", "-f", "{{.State.Status}}", name])
        if proc.returncode != 0:
            return "missing"
        return proc.stdout.strip() or "unknown"

    def create_openclaw_container(
        self,
        *,
        name: str,
        image: str,
        host_port: int,
        user_home_dir: Path,
        extra_env: dict[str, str] | None = None,
    ) -> str:
        env = {"OPENCLAW_GATEWAY_BIND": "lan"}
        if extra_env:
            env.update(extra_env)

        cmd = [
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "--restart",
            "unless-stopped",
            "-p",
            f"127.0.0.1:{host_port}:{self.gateway_container_port}",
            "-v",
            f"{str(user_home_dir)}:/home/node/.openclaw",
        ]

        for key, value in env.items():
            cmd.extend(["-e", f"{key}={value}"])

        cmd.append(image)
        # Follow OpenClaw's documented Docker compose command shape to force bind/port explicitly.
        cmd.extend(
            [
                "node",
                "dist/index.js",
                "gateway",
                "--bind",
                env["OPENCLAW_GATEWAY_BIND"],
                "--port",
                str(self.gateway_container_port),
                "--allow-unconfigured",
            ]
        )
        proc = self._run(cmd)
        if proc.returncode != 0:
            raise DockerError((proc.stderr or proc.stdout).strip() or "docker run failed")
        return proc.stdout.strip()

    def start(self, name: str) -> None:
        proc = self._run(["docker", "start", name])
        if proc.returncode != 0:
            raise DockerError((proc.stderr or proc.stdout).strip() or "docker start failed")

    def stop(self, name: str) -> None:
        proc = self._run(["docker", "stop", name])
        if proc.returncode != 0:
            raise DockerError((proc.stderr or proc.stdout).strip() or "docker stop failed")

    def remove(self, name: str) -> None:
        proc = self._run(["docker", "rm", "-f", name])
        if proc.returncode != 0:
            raise DockerError((proc.stderr or proc.stdout).strip() or "docker rm failed")

    def inspect(self, name: str) -> dict[str, Any] | None:
        proc = self._run(["docker", "inspect", name])
        if proc.returncode != 0:
            return None
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return None
        if not data:
            return None
        return data[0]
