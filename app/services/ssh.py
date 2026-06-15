from __future__ import annotations

import io
import shlex
from dataclasses import dataclass

import paramiko

from app.models import NodeConfig
from app.services.secrets import load_encrypted_upload


@dataclass
class CommandResult:
    exit_status: int
    stdout: str
    stderr: str


class SSHClient:
    def __init__(self, node: NodeConfig) -> None:
        self.node = node
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    def __enter__(self) -> "SSHClient":
        if not self.node.ssh_key_id:
            raise ValueError(f"SSH key is required for {self.node.host}")
        key_text = load_encrypted_upload(self.node.ssh_key_id).decode()
        private_key = None
        errors: list[str] = []
        for key_class in (paramiko.RSAKey, paramiko.ECDSAKey, paramiko.Ed25519Key, paramiko.DSSKey):
            try:
                private_key = key_class.from_private_key(io.StringIO(key_text))
                break
            except Exception as exc:
                errors.append(str(exc))
        if private_key is None:
            raise ValueError(f"unsupported SSH private key: {'; '.join(errors[-2:])}")
        self.client.connect(
            hostname=self.node.host,
            port=self.node.ssh_port,
            username=self.node.ssh_user,
            pkey=private_key,
            look_for_keys=False,
            allow_agent=False,
            timeout=20,
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.client.close()

    def run(self, command: str) -> CommandResult:
        stdin, stdout, stderr = self.client.exec_command(command)
        status = stdout.channel.recv_exit_status()
        return CommandResult(status, stdout.read().decode("utf-8", "replace"), stderr.read().decode("utf-8", "replace"))

    def root_command(self, command: str) -> str:
        if self.node.ssh_user == "root" or not self.node.sudo:
            return command
        return f"sudo -n -i bash -lc {shlex.quote(command)}"

    def run_root(self, command: str) -> CommandResult:
        return self.run(self.root_command(command))

    def check_sudo(self) -> CommandResult:
        return self.run_root("true")

    def write_file(self, path: str, content: str, mode: str = "0644") -> None:
        quoted_path = shlex.quote(path)
        tmp = f"/tmp/rancher-install-{abs(hash(path))}"
        with self.client.open_sftp() as sftp:
            with sftp.file(tmp, "w") as remote_file:
                remote_file.write(content)
        command = f"mkdir -p $(dirname {quoted_path}) && mv {shlex.quote(tmp)} {quoted_path} && chmod {mode} {quoted_path}"
        result = self.run_root(command)
        if result.exit_status != 0:
            raise RuntimeError(result.stderr or result.stdout)

    def write_bytes(self, path: str, content: bytes, mode: str = "0600") -> None:
        quoted_path = shlex.quote(path)
        tmp = f"/tmp/rancher-install-{abs(hash(path))}"
        with self.client.open_sftp() as sftp:
            with sftp.file(tmp, "wb") as remote_file:
                remote_file.write(content)
        command = f"mkdir -p $(dirname {quoted_path}) && mv {shlex.quote(tmp)} {quoted_path} && chmod {mode} {quoted_path}"
        result = self.run_root(command)
        if result.exit_status != 0:
            raise RuntimeError(result.stderr or result.stdout)

    def read_bytes(self, path: str) -> bytes:
        with self.client.open_sftp() as sftp:
            with sftp.file(path, "rb") as remote_file:
                return remote_file.read()
