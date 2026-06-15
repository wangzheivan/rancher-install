import unittest

from app.models import CertificateConfig, InstallPlan, NodeConfig, RancherConfig, RegistryConfig
from app.services.rendering import maybe_sudo, render_plan


class SudoRenderingTests(unittest.TestCase):
    def test_maybe_sudo_wraps_ubuntu_commands(self):
        command = "systemctl restart rke2-server"
        rendered = maybe_sudo(command, "ubuntu", True)
        self.assertTrue(rendered.startswith("sudo -n -i bash -lc "))
        self.assertIn("systemctl restart rke2-server", rendered)

    def test_maybe_sudo_leaves_root_commands_plain(self):
        command = "systemctl restart rke2-server"
        self.assertEqual(maybe_sudo(command, "root", True), command)

    def test_render_plan_wraps_node_commands_for_ubuntu(self):
        plan = InstallPlan(
            rancher=RancherConfig(
                rancher_type="prime",
                rancher_version="v2.13.1",
                rke2_version="v1.32.7+rke2r1",
                hostname="prime.rancherlsp.com",
            ),
            registry=RegistryConfig(registry="harbor.rancherlsp.com"),
            certificate=CertificateConfig(hostname="prime.rancherlsp.com"),
            rke2_node=NodeConfig(host="192.168.50.21", ssh_user="ubuntu", ssh_key_id="key"),
            nginx_node=NodeConfig(host="192.168.50.20", ssh_user="ubuntu", ssh_key_id="key"),
        )
        rendered = render_plan(plan)
        self.assertTrue(all(command.startswith("sudo -n -i bash -lc ") for command in rendered.rke2_commands))
        self.assertTrue(all(command.startswith("sudo -n -i bash -lc ") for command in rendered.helm_commands))
        self.assertTrue(all(command.startswith("sudo -n -i bash -lc ") for command in rendered.nginx_commands))

    def test_render_plan_installs_selected_rke2_version(self):
        plan = InstallPlan(
            rancher=RancherConfig(
                rancher_type="prime",
                rancher_version="v2.13.1",
                rke2_version="v1.32.7+rke2r1",
                hostname="prime.rancherlsp.com",
            ),
            registry=RegistryConfig(),
            certificate=CertificateConfig(hostname="prime.rancherlsp.com"),
            rke2_node=NodeConfig(host="192.168.50.21", ssh_user="root", ssh_key_id="key"),
            nginx_node=NodeConfig(host="192.168.50.20", ssh_user="root", ssh_key_id="key"),
        )
        rendered = render_plan(plan)
        self.assertTrue(any("INSTALL_RKE2_VERSION=v1.32.7+rke2r1" in command for command in rendered.rke2_commands))


if __name__ == "__main__":
    unittest.main()
