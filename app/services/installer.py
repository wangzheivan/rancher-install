from __future__ import annotations

import json
import threading
import traceback

from app.models import InstallPlan
from app.services.rendering import CERT_WORK_DIR, render_plan
from app.services.secrets import load_encrypted_upload
from app.services.ssh import SSHClient
from app.services.storage import storage


RKE2_DIAGNOSTIC_COMMANDS = [
    "systemctl status rke2-server --no-pager -l || true",
    "journalctl -u rke2-server -n 200 --no-pager || true",
    "cat /etc/rancher/rke2/config.yaml || true",
    "cat /etc/rancher/rke2/registries.yaml || true",
    "KUBECONFIG=/root/.kube/config kubectl get nodes -o wide || true",
    "KUBECONFIG=/root/.kube/config kubectl get pods -A -o wide || true",
    "KUBECONFIG=/root/.kube/config kubectl -n kube-system get events --sort-by=.lastTimestamp || true",
    "KUBECONFIG=/root/.kube/config kubectl -n kube-system describe ds/rke2-ingress-nginx-controller || true",
]


def log(installation_id: int, level: str, message: str) -> None:
    storage.add_log(installation_id, level, message)


def run_checked(client: SSHClient, installation_id: int, command: str, as_root: bool = True) -> None:
    rendered_command = client.root_command(command) if as_root else command
    log(installation_id, "info", f"$ {rendered_command}")
    result = client.run(rendered_command)
    if result.stdout.strip():
        log(installation_id, "info", result.stdout.strip())
    if result.stderr.strip():
        log(installation_id, "warn", result.stderr.strip())
    if result.exit_status != 0:
        raise RuntimeError(f"command failed with exit code {result.exit_status}: {command}")


def run_diagnostics(client: SSHClient, installation_id: int, commands: list[str] | None = None) -> None:
    for command in commands or RKE2_DIAGNOSTIC_COMMANDS:
        rendered_command = client.root_command(command)
        log(installation_id, "info", f"$ {rendered_command}")
        result = client.run(rendered_command)
        if result.stdout.strip():
            log(installation_id, "info", result.stdout.strip())
        if result.stderr.strip():
            log(installation_id, "warn", result.stderr.strip())


def run_rke2_checked(client: SSHClient, installation_id: int, command: str) -> None:
    try:
        run_checked(client, installation_id, command, as_root=False)
    except RuntimeError:
        if (
            "systemctl enable rke2-server" in command
            or "systemctl restart rke2-server" in command
            or "rke2.yaml" in command
            or "kubectl" in command
            or "rke2-ingress-nginx-controller" in command
        ):
            log(installation_id, "warn", "RKE2 启动或集群检查失败，开始采集诊断信息")
            run_diagnostics(client, installation_id)
        raise


def check_node_access(client: SSHClient, installation_id: int, label: str) -> None:
    log(installation_id, "info", f"预检 {label} 节点 SSH/sudo 权限")
    sudo_check = client.check_sudo()
    if sudo_check.exit_status != 0:
        detail = (sudo_check.stderr or sudo_check.stdout or "sudo preflight failed").strip()
        raise RuntimeError(f"{label} 节点 sudo 预检失败: {detail}")


def install_task(installation_id: int, plan: InstallPlan) -> None:
    storage.update_installation_status(installation_id, "running")
    rendered = render_plan(plan)
    try:
        log(installation_id, "info", "预检 RKE2 和 Nginx 节点连接")
        with SSHClient(plan.rke2_node) as rke2:
            check_node_access(rke2, installation_id, "RKE2")
        with SSHClient(plan.nginx_node) as nginx:
            check_node_access(nginx, installation_id, "Nginx")

        log(installation_id, "info", "写入 RKE2 配置并安装单节点 RKE2")
        with SSHClient(plan.rke2_node) as rke2:
            for path, content in rendered.files.items():
                if path.startswith("/etc/rancher/rke2/") or path.startswith("/var/lib/rancher/rke2/"):
                    log(installation_id, "info", f"write {path}")
                    rke2.write_file(path, content)
            for command in rendered.rke2_commands:
                run_rke2_checked(rke2, installation_id, command)
            log(installation_id, "info", "检查 RKE2 集群状态")
            for command in rendered.cluster_check_commands:
                run_rke2_checked(rke2, installation_id, command)

        log(installation_id, "info", "部署 Nginx 配置和证书")
        ca_pem: bytes | None = None
        with SSHClient(plan.nginx_node) as nginx:
            nginx.write_file("/etc/nginx/nginx.conf", rendered.files["/etc/nginx/nginx.conf"])
            cert_path = f"/etc/nginx/ssl/{plan.rancher.hostname}.pem"
            key_path = f"/etc/nginx/ssl/{plan.rancher.hostname}.key"
            if plan.certificate.mode == "uploaded":
                if not plan.certificate.cert_upload_id or not plan.certificate.key_upload_id:
                    raise ValueError("uploaded certificate requires cert_upload_id and key_upload_id")
                nginx.write_bytes(cert_path, load_encrypted_upload(plan.certificate.cert_upload_id))
                nginx.write_bytes(key_path, load_encrypted_upload(plan.certificate.key_upload_id))
            else:
                for path, content in rendered.files.items():
                    if path.startswith(CERT_WORK_DIR):
                        log(installation_id, "info", f"write {path}")
                        nginx.write_file(path, content)
                for command in rendered.certificate_commands:
                    run_checked(nginx, installation_id, command, as_root=False)
                ca_pem = nginx.read_bytes(f"{CERT_WORK_DIR}/ca.pem")
            for command in rendered.nginx_commands:
                run_checked(nginx, installation_id, command, as_root=False)

        log(installation_id, "info", "安装 Rancher Helm Chart")
        with SSHClient(plan.rke2_node) as rke2:
            if ca_pem and rendered.ca_secret_commands:
                log(installation_id, "info", f"write {CERT_WORK_DIR}/ca.pem")
                rke2.write_bytes(f"{CERT_WORK_DIR}/ca.pem", ca_pem, mode="0644")
                log(installation_id, "info", "创建 Rancher CA Secret")
                for command in rendered.ca_secret_commands:
                    run_checked(rke2, installation_id, command, as_root=False)
            for command in rendered.helm_commands:
                run_checked(rke2, installation_id, command, as_root=False)
        storage.update_installation_status(installation_id, "succeeded")
        log(installation_id, "info", "安装完成")
    except Exception as exc:
        storage.update_installation_status(installation_id, "failed")
        log(installation_id, "error", str(exc))
        log(installation_id, "debug", traceback.format_exc())


def start_installation(plan: InstallPlan) -> int:
    installation_id = storage.create_installation(json.loads(plan.model_dump_json()))
    thread = threading.Thread(target=install_task, args=(installation_id, plan), daemon=True)
    thread.start()
    return installation_id
