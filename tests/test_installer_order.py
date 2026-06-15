import unittest
from unittest.mock import patch

from app.models import CertificateConfig, InstallPlan, NodeConfig, RancherConfig, RegistryConfig
from app.services.installer import install_task
from app.services.ssh import CommandResult


class FakeStorage:
    def __init__(self):
        self.logs = []
        self.statuses = []

    def update_installation_status(self, installation_id, status):
        self.statuses.append((installation_id, status))

    def add_log(self, installation_id, level, message):
        self.logs.append((level, message))


class FakeSSHClient:
    events = []

    def __init__(self, node):
        self.node = node

    def __enter__(self):
        FakeSSHClient.events.append(f"connect:{self.node.host}")
        return self

    def __exit__(self, exc_type, exc, tb):
        FakeSSHClient.events.append(f"close:{self.node.host}")

    def root_command(self, command):
        if self.node.ssh_user == "root" or not self.node.sudo:
            return command
        return f"sudo -n -i bash -lc '{command}'"

    def run(self, command):
        FakeSSHClient.events.append(command)
        return CommandResult(0, "", "")

    def check_sudo(self):
        return self.run(self.root_command("true"))

    def write_file(self, path, content, mode="0644"):
        FakeSSHClient.events.append(f"write:{path}")

    def write_bytes(self, path, content, mode="0600"):
        FakeSSHClient.events.append(f"write:{path}")

    def read_bytes(self, path):
        FakeSSHClient.events.append(f"read:{path}")
        return b"fake-ca"


class InstallerOrderTests(unittest.TestCase):
    def test_install_order_checks_cluster_then_nginx_then_helm(self):
        FakeSSHClient.events = []
        storage = FakeStorage()
        plan = InstallPlan(
            rancher=RancherConfig(
                rancher_type="prime",
                rancher_version="v2.13.1",
                rke2_version="v1.32.7+rke2r1",
                hostname="prime.rancherlsp.com",
            ),
            registry=RegistryConfig(),
            certificate=CertificateConfig(hostname="prime.rancherlsp.com"),
            rke2_node=NodeConfig(host="192.168.50.21", ssh_user="ubuntu", ssh_key_id="key"),
            nginx_node=NodeConfig(host="192.168.50.20", ssh_user="ubuntu", ssh_key_id="key"),
        )
        with patch("app.services.installer.SSHClient", FakeSSHClient), patch("app.services.installer.storage", storage):
            install_task(1, plan)

        joined = "\n".join(FakeSSHClient.events)
        cluster_index = joined.index("kubectl get nodes -o wide")
        nginx_index = joined.index("docker run -d --restart=unless-stopped")
        ca_secret_index = joined.index("create secret generic tls-ca")
        helm_index = joined.index("helm upgrade --install rancher")
        self.assertLess(cluster_index, nginx_index)
        self.assertLess(nginx_index, ca_secret_index)
        self.assertLess(ca_secret_index, helm_index)
        self.assertIn((1, "succeeded"), storage.statuses)


if __name__ == "__main__":
    unittest.main()
