import unittest
from unittest.mock import patch

from app.services.installer import RKE2_DIAGNOSTIC_COMMANDS, run_rke2_checked
from app.services.ssh import CommandResult


class FakeClient:
    def __init__(self):
        self.commands = []

    def root_command(self, command):
        return f"ROOT:{command}"

    def run(self, command):
        self.commands.append(command)
        if command == "sudo -n -i bash -lc 'systemctl restart rke2-server'":
            return CommandResult(1, "", "restart failed")
        return CommandResult(0, "diagnostic", "")


class InstallerDiagnosticsTests(unittest.TestCase):
    def test_rke2_failure_runs_diagnostics(self):
        client = FakeClient()
        with patch("app.services.installer.log"):
            with self.assertRaises(RuntimeError):
                run_rke2_checked(client, 1, "sudo -n -i bash -lc 'systemctl restart rke2-server'")
        for command in RKE2_DIAGNOSTIC_COMMANDS:
            self.assertIn(f"ROOT:{command}", client.commands)


if __name__ == "__main__":
    unittest.main()
