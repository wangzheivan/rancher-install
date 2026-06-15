from __future__ import annotations

import ipaddress
import shlex
from textwrap import dedent
from urllib.parse import urlparse

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover - container image installs PyYAML
    yaml = None

from app.models import InstallPlan, RenderedPlan
from app.services.versioning import prime_chart_repo


KUBECONFIG_PATH = "/root/.kube/config"
RKE2_KUBECONFIG_PATH = "/etc/rancher/rke2/rke2.yaml"
INGRESS_NGINX_CONFIG_PATH = "/var/lib/rancher/rke2/server/manifests/rke2-ingress-nginx-config.yaml"
CERT_WORK_DIR = "/tmp/rancher-install-certs"
SELF_SIGNED_CERT_SCRIPT_PATH = f"{CERT_WORK_DIR}/create_self-signed-cert.sh"
SELF_SIGNED_CERT_CONFIG_PATH = f"{CERT_WORK_DIR}/openssl.cnf"


def maybe_sudo(command: str, ssh_user: str, sudo: bool = True) -> str:
    if ssh_user == "root" or not sudo:
        return command
    return f"sudo -n -i bash -lc {shlex.quote(command)}"


def normalize_endpoint(registry: str, endpoint: str = "") -> str:
    raw = (endpoint or registry).strip()
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw.rstrip("/")
    return f"https://{raw}".rstrip("/")


def normalize_mirror(registry: str, mirror: str = "") -> str:
    return (mirror or registry).strip()


def registry_host(endpoint: str) -> str:
    parsed = urlparse(endpoint)
    return parsed.netloc or parsed.path


def render_registries_yaml(registry: str, mirror: str, endpoint: str, skip_tls_verify: bool) -> str:
    normalized_endpoint = normalize_endpoint(registry, endpoint)
    mirror_name = normalize_mirror(registry, mirror)
    data = {
        "mirrors": {
            mirror_name: {
                "endpoint": [normalized_endpoint],
            }
        }
    }
    if skip_tls_verify and normalized_endpoint:
        data["configs"] = {
            registry_host(normalized_endpoint): {
                "tls": {
                    "insecure_skip_verify": True,
                }
            }
        }
    return dump_yaml(data)


def render_rke2_config_yaml(plan: InstallPlan) -> str:
    data: dict[str, object] = {"write-kubeconfig-mode": "0644"}
    if plan.rancher.rke2_version:
        data["kubernetes-version"] = plan.rancher.rke2_version
    if plan.registry.registry:
        data["system-default-registry"] = plan.registry.registry.strip()
    return dump_yaml(data)


def render_ingress_nginx_config_yaml() -> str:
    data = {
        "apiVersion": "helm.cattle.io/v1",
        "kind": "HelmChartConfig",
        "metadata": {
            "name": "rke2-ingress-nginx",
            "namespace": "kube-system",
        },
        "spec": {
            "valuesContent": "controller:\n  config:\n    use-forwarded-headers: \"true\"\n",
        },
    }
    return dump_yaml(data)


def dump_yaml(data: dict[str, object]) -> str:
    if yaml:
        return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)

    def scalar(value: object) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    lines: list[str] = []

    def walk(value: object, indent: int = 0) -> None:
        prefix = " " * indent
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, dict):
                    lines.append(f"{prefix}{key}:")
                    walk(item, indent + 2)
                elif isinstance(item, list):
                    lines.append(f"{prefix}{key}:")
                    for entry in item:
                        lines.append(f"{prefix}  - {scalar(entry)}")
                else:
                    lines.append(f"{prefix}{key}: {scalar(item)}")

    walk(data)
    return "\n".join(lines) + "\n"


def render_nginx_conf(plan: InstallPlan) -> str:
    hostname = plan.rancher.hostname
    upstream = plan.rke2_node.host
    return dedent(
        f"""
        worker_processes 4;
        worker_rlimit_nofile 40000;

        events {{
            worker_connections 8192;
        }}

        http {{
            upstream rancher {{
                server {upstream}:80;
            }}

            map $http_upgrade $connection_upgrade {{
                default Upgrade;
                ''      close;
            }}

            server {{
                listen 443 ssl http2;
                server_name {hostname};
                ssl_certificate /etc/nginx/ssl/{hostname}.pem;
                ssl_certificate_key /etc/nginx/ssl/{hostname}.key;

                location / {{
                    proxy_set_header Host $host;
                    proxy_set_header X-Forwarded-Proto $scheme;
                    proxy_set_header X-Forwarded-Port $server_port;
                    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
                    proxy_pass http://rancher;
                    proxy_http_version 1.1;
                    proxy_set_header Upgrade $http_upgrade;
                    proxy_set_header Connection $connection_upgrade;
                    proxy_read_timeout 900s;
                    proxy_buffering off;
                }}
            }}

            server {{
                listen 80;
                server_name {hostname};
                return 301 https://$server_name$request_uri;
            }}
        }}
        """
    ).strip() + "\n"


def render_self_signed_openssl_config(hostname: str, ips: list[str]) -> str:
    alt_names = [f"DNS.1 = {hostname}"]
    ip_index = 1
    for value in ips:
        try:
            ipaddress.ip_address(value)
        except ValueError:
            continue
        alt_names.append(f"IP.{ip_index} = {value}")
        ip_index += 1
    return dedent(
        f"""
        [req]
        default_bits = 4096
        prompt = no
        default_md = sha256
        distinguished_name = dn
        req_extensions = req_ext
        x509_extensions = req_ext

        [dn]
        CN = {hostname}

        [req_ext]
        subjectAltName = @alt_names

        [alt_names]
        {chr(10).join(alt_names)}
        """
    ).strip() + "\n"


def render_self_signed_cert_script() -> str:
    return dedent(
        """
        #!/usr/bin/env bash
        set -euo pipefail

        work_dir="${1:-/tmp/rancher-install-certs}"
        openssl_config="${work_dir}/openssl.cnf"

        mkdir -p "${work_dir}"
        openssl genrsa -out "${work_dir}/ca.key" 4096
        openssl req -x509 -new -nodes -key "${work_dir}/ca.key" \
          -sha256 -days 3650 \
          -subj "/CN=rancher-install-ca" \
          -out "${work_dir}/ca.pem"
        openssl genrsa -out "${work_dir}/tls.key" 4096
        openssl req -new -key "${work_dir}/tls.key" \
          -out "${work_dir}/tls.csr" \
          -config "${openssl_config}"
        openssl x509 -req -in "${work_dir}/tls.csr" \
          -CA "${work_dir}/ca.pem" \
          -CAkey "${work_dir}/ca.key" \
          -CAcreateserial \
          -out "${work_dir}/tls.crt" \
          -days 3650 \
          -sha256 \
          -extensions req_ext \
          -extfile "${openssl_config}"
        chmod 600 "${work_dir}/ca.key"
        chmod 600 "${work_dir}/tls.key"
        chmod 644 "${work_dir}/ca.pem"
        chmod 644 "${work_dir}/tls.crt"
        """
    ).strip() + "\n"


def render_certificate_commands(plan: InstallPlan) -> list[str]:
    if plan.certificate.mode != "self-signed":
        return []
    hostname = shlex.quote(plan.rancher.hostname)
    return [
        f"mkdir -p {CERT_WORK_DIR} /etc/nginx/ssl",
        f"chmod +x {SELF_SIGNED_CERT_SCRIPT_PATH}",
        f"{SELF_SIGNED_CERT_SCRIPT_PATH} {CERT_WORK_DIR}",
        f"cp {CERT_WORK_DIR}/tls.crt /etc/nginx/ssl/{hostname}.pem",
        f"cp {CERT_WORK_DIR}/tls.key /etc/nginx/ssl/{hostname}.key",
        f"chmod 644 /etc/nginx/ssl/{hostname}.pem && chmod 600 /etc/nginx/ssl/{hostname}.key",
    ]


def render_ca_secret_commands(plan: InstallPlan) -> list[str]:
    if plan.certificate.mode != "self-signed" or not plan.rancher.private_ca:
        return []
    namespace = shlex.quote(plan.rancher.namespace)
    ca_path = f"{CERT_WORK_DIR}/ca.pem"
    return [
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl create namespace {namespace} --dry-run=client -o yaml | KUBECONFIG={KUBECONFIG_PATH} kubectl apply -f -",
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl -n {namespace} create secret generic tls-ca --from-file=cacerts.pem={ca_path} --dry-run=client -o yaml | KUBECONFIG={KUBECONFIG_PATH} kubectl apply -f -",
    ]


def helm_values(plan: InstallPlan) -> dict[str, object]:
    values: dict[str, object] = {
        "hostname": plan.rancher.hostname,
        "tls": plan.rancher.tls_mode,
        "privateCA": plan.rancher.private_ca,
        "useBundledSystemChart": plan.rancher.use_bundled_system_chart,
    }
    if plan.registry.registry:
        values["systemDefaultRegistry"] = plan.registry.registry
    if plan.rancher.bootstrap_password:
        values["bootstrapPassword"] = plan.rancher.bootstrap_password
    if plan.rancher.tls_mode == "secret":
        values["ingress.tls.source"] = "secret"
    for key, value in plan.rancher.additional_values.items():
        if not key.startswith("auditLog."):
            values[key] = value
    return values


def render_helm_set_args(plan: InstallPlan) -> list[str]:
    args: list[str] = []
    for key, value in helm_values(plan).items():
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        else:
            rendered = str(value)
        args.append(f"--set {shlex.quote(key)}={shlex.quote(rendered)}")
    return args


def render_helm_commands(plan: InstallPlan) -> list[str]:
    rancher = plan.rancher
    chart_repo = rancher.chart_repo or prime_chart_repo(rancher.rancher_type, rancher.rancher_version)
    chart_version = rancher.chart_version or rancher.rancher_version
    repo_name = "rancher-prime"
    quoted_repo = shlex.quote(chart_repo)
    commands = [
        "command -v helm >/dev/null 2>&1 || curl https://rancher-mirror.rancher.cn/helm/get-helm-3.sh | INSTALL_HELM_MIRROR=cn bash -s -- --version v3.16.2",
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl create namespace {shlex.quote(rancher.namespace)} --dry-run=client -o yaml | KUBECONFIG={KUBECONFIG_PATH} kubectl apply -f -",
    ]
    if rancher.chart_package_url:
        chart_ref = shlex.quote(rancher.chart_package_url)
    else:
        commands.extend(
            [
                f"helm repo remove {repo_name} >/dev/null 2>&1 || true",
                f"helm repo add {repo_name} {quoted_repo}",
                "helm repo update",
            ]
        )
        chart_ref = f"{repo_name}/{shlex.quote(rancher.chart_name)}"
    set_args = " ".join(render_helm_set_args(plan))
    commands.append(
        " ".join(
            [
                "helm upgrade --install rancher",
                chart_ref,
                f"--namespace {shlex.quote(rancher.namespace)}",
                f"--version {shlex.quote(chart_version)}",
                f"--kubeconfig {KUBECONFIG_PATH}",
                set_args,
            ]
        ).strip()
    )
    return commands


def render_plan(plan: InstallPlan) -> RenderedPlan:
    files = {
        "/etc/rancher/rke2/config.yaml": render_rke2_config_yaml(plan),
        "/etc/nginx/nginx.conf": render_nginx_conf(plan),
    }
    if plan.certificate.mode == "self-signed":
        files[SELF_SIGNED_CERT_SCRIPT_PATH] = render_self_signed_cert_script()
        files[SELF_SIGNED_CERT_CONFIG_PATH] = render_self_signed_openssl_config(
            plan.rancher.hostname,
            plan.certificate.trusted_ips or [plan.nginx_node.host, plan.rke2_node.host],
        )
    if plan.rancher.tls_mode == "external":
        files[INGRESS_NGINX_CONFIG_PATH] = render_ingress_nginx_config_yaml()
    if plan.registry.registry:
        files["/etc/rancher/rke2/registries.yaml"] = render_registries_yaml(
            plan.registry.registry,
            plan.registry.mirror,
            plan.registry.endpoint,
            plan.registry.skip_tls_verify,
        )
    install_rke2_command = "curl -sfL https://get.rke2.io | sh -"
    if plan.rancher.rke2_version:
        install_rke2_command = f"curl -sfL https://get.rke2.io | INSTALL_RKE2_VERSION={shlex.quote(plan.rancher.rke2_version)} sh -"
    commands = [
        "mkdir -p /etc/rancher/rke2",
        install_rke2_command,
        "systemctl enable rke2-server",
        "systemctl restart rke2-server",
        f"until test -f {RKE2_KUBECONFIG_PATH}; do sleep 5; done",
        "ln -sf /var/lib/rancher/rke2/bin/kubectl /usr/local/bin/kubectl || true",
        f"mkdir -p /root/.kube && cp {RKE2_KUBECONFIG_PATH} {KUBECONFIG_PATH} && chmod 600 {KUBECONFIG_PATH}",
    ]
    cluster_check_commands = [
        "echo '等待 node Ready'",
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl get nodes -o wide",
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl wait --for=condition=Ready node --all --timeout=300s",
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl get pods -A",
        f"until KUBECONFIG={KUBECONFIG_PATH} kubectl -n kube-system get ds/rke2-ingress-nginx-controller; do sleep 5; done",
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl -n kube-system rollout status ds/rke2-ingress-nginx-controller --timeout=300s",
        f"KUBECONFIG={KUBECONFIG_PATH} kubectl get pods -A",
    ]
    nginx_commands = [
        "mkdir -p /etc/nginx/ssl",
        "export PATH=$PATH:/usr/local/bin:/usr/bin:/snap/bin; command -v docker >/dev/null 2>&1 || { echo 'docker command not found on nginx node'; exit 127; }",
        "export PATH=$PATH:/usr/local/bin:/usr/bin:/snap/bin; docker info >/dev/null 2>&1 || { systemctl start docker || true; docker info >/dev/null 2>&1; }",
        "export PATH=$PATH:/usr/local/bin:/usr/bin:/snap/bin; docker rm -f nginx >/dev/null 2>&1 || true",
        "export PATH=$PATH:/usr/local/bin:/usr/bin:/snap/bin; docker run -d --restart=unless-stopped --name=nginx -p 80:80 -p 443:443 -v /etc/nginx/nginx.conf:/etc/nginx/nginx.conf -v /etc/nginx/ssl:/etc/nginx/ssl nginx:1.19",
    ]
    helm_commands = render_helm_commands(plan)
    return RenderedPlan(
        rke2_commands=[maybe_sudo(command, plan.rke2_node.ssh_user, plan.rke2_node.sudo) for command in commands],
        cluster_check_commands=[maybe_sudo(command, plan.rke2_node.ssh_user, plan.rke2_node.sudo) for command in cluster_check_commands],
        certificate_commands=[maybe_sudo(command, plan.nginx_node.ssh_user, plan.nginx_node.sudo) for command in render_certificate_commands(plan)],
        ca_secret_commands=[maybe_sudo(command, plan.rke2_node.ssh_user, plan.rke2_node.sudo) for command in render_ca_secret_commands(plan)],
        nginx_commands=[maybe_sudo(command, plan.nginx_node.ssh_user, plan.nginx_node.sudo) for command in nginx_commands],
        helm_commands=[maybe_sudo(command, plan.rke2_node.ssh_user, plan.rke2_node.sudo) for command in helm_commands],
        files=files,
    )
