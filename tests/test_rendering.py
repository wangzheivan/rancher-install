import unittest

from app.models import CertificateConfig, InstallPlan, NodeConfig, RancherConfig, RegistryConfig
from app.services.rendering import (
    CERT_WORK_DIR,
    INGRESS_NGINX_CONFIG_PATH,
    KUBECONFIG_PATH,
    helm_values,
    normalize_endpoint,
    render_nginx_conf,
    render_plan,
    render_registries_yaml,
)
from app.services.versioning import parse_rke2_versions, prime_chart_repo, to_prime_gc_version


def sample_plan(**overrides):
    rancher = RancherConfig(
        rancher_type=overrides.get("rancher_type", "prime"),
        rancher_version=overrides.get("rancher_version", "v2.13.1"),
        rke2_version="v1.32.7+rke2r1",
        hostname="prime.rancherlsp.com",
        tls_mode=overrides.get("tls_mode", "external"),
        bootstrap_password="secret",
        additional_values={
            "replicas": "1",
            "auditLog.level": "3",
        },
    )
    return InstallPlan(
        rancher=rancher,
        registry=RegistryConfig(
            offline=True,
            registry="harbor.rancherlsp.com",
            skip_tls_verify=True,
        ),
        certificate=CertificateConfig(hostname="prime.rancherlsp.com"),
        rke2_node=NodeConfig(host="192.168.50.21", ssh_key_id="key"),
        nginx_node=NodeConfig(host="192.168.50.20", ssh_key_id="key"),
    )


class RenderingTests(unittest.TestCase):
    def test_prime_gc_version_suffix(self):
        self.assertEqual(to_prime_gc_version("v2.13.1"), "v2.13.1-ent")
        self.assertEqual(to_prime_gc_version("v2.13.1-ent"), "v2.13.1-ent")

    def test_prime_gc_chart_repo_uses_minor_version(self):
        self.assertEqual(prime_chart_repo("prime-gc", "v2.13.1-ent"), "https://charts.rancher.cn/2.13-prime/latest")
        self.assertEqual(prime_chart_repo("prime", "v2.13.1"), "https://charts.rancher.com/server-charts/prime")

    def test_parse_rke2_versions_from_release_notes(self):
        body = "Supported versions include v1.31.11+rke2r1 and v1.32.7+rke2r1."
        self.assertEqual(parse_rke2_versions(body), ["v1.31.11+rke2r1", "v1.32.7+rke2r1"])

    def test_endpoint_normalization(self):
        self.assertEqual(normalize_endpoint("harbor.rancherlsp.com"), "https://harbor.rancherlsp.com")
        self.assertEqual(normalize_endpoint("harbor.rancherlsp.com:8443"), "https://harbor.rancherlsp.com:8443")
        self.assertEqual(normalize_endpoint("ignored", "https://harbor.rancherlsp.com:9443"), "https://harbor.rancherlsp.com:9443")

    def test_registries_yaml_contains_tls_skip(self):
        rendered = render_registries_yaml("harbor.rancherlsp.com", "", "", True)
        self.assertIn("harbor.rancherlsp.com", rendered)
        self.assertIn("insecure_skip_verify: true", rendered)
        self.assertIn("https://harbor.rancherlsp.com", rendered)

    def test_nginx_conf_uses_hostname_and_rke2_node(self):
        rendered = render_nginx_conf(sample_plan())
        self.assertIn("server 192.168.50.21:80;", rendered)
        self.assertIn("server_name prime.rancherlsp.com;", rendered)
        self.assertIn("/etc/nginx/ssl/prime.rancherlsp.com.pem", rendered)

    def test_helm_values_exclude_audit_log(self):
        values = helm_values(sample_plan())
        self.assertEqual(values["hostname"], "prime.rancherlsp.com")
        self.assertEqual(values["tls"], "external")
        self.assertIs(values["privateCA"], True)
        self.assertEqual(values["systemDefaultRegistry"], "harbor.rancherlsp.com")
        self.assertEqual(values["replicas"], "1")
        self.assertNotIn("auditLog.level", values)

    def test_render_plan_includes_expected_commands_and_files(self):
        rendered = render_plan(sample_plan(rancher_type="prime-gc", rancher_version="v2.13.1-ent"))
        self.assertIn("/etc/rancher/rke2/config.yaml", rendered.files)
        self.assertIn("/etc/rancher/rke2/registries.yaml", rendered.files)
        self.assertTrue(any("charts.rancher.cn/2.13-prime/latest" in command for command in rendered.helm_commands))
        self.assertTrue(any("helm upgrade --install rancher" in command for command in rendered.helm_commands))

    def test_nginx_commands_check_docker_before_run(self):
        rendered = render_plan(sample_plan())
        joined = "\n".join(rendered.nginx_commands)
        self.assertIn("command -v docker", joined)
        self.assertIn("docker command not found on nginx node", joined)
        self.assertIn("docker info", joined)
        self.assertNotIn("https://get.docker.com", joined)
        self.assertLess(joined.index("command -v docker"), joined.index("docker run -d"))

    def test_helm_repo_is_force_updated_when_existing(self):
        rendered = render_plan(sample_plan(rancher_type="prime-gc", rancher_version="v2.12.9-ent"))
        joined = "\n".join(rendered.helm_commands)
        self.assertIn("helm repo remove rancher-prime", joined)
        self.assertIn("helm repo add rancher-prime https://charts.rancher.cn/2.12-prime/latest", joined)
        self.assertIn("helm repo update", joined)

    def test_external_tls_renders_forwarded_headers_config(self):
        rendered = render_plan(sample_plan(tls_mode="external"))
        self.assertIn(INGRESS_NGINX_CONFIG_PATH, rendered.files)
        self.assertIn("use-forwarded-headers", rendered.files[INGRESS_NGINX_CONFIG_PATH])
        self.assertIn("true", rendered.files[INGRESS_NGINX_CONFIG_PATH])

    def test_secret_tls_does_not_render_forwarded_headers_config(self):
        rendered = render_plan(sample_plan(tls_mode="secret"))
        self.assertNotIn(INGRESS_NGINX_CONFIG_PATH, rendered.files)

    def test_kubectl_and_helm_use_root_kubeconfig(self):
        rendered = render_plan(sample_plan())
        self.assertTrue(any(KUBECONFIG_PATH in command for command in rendered.rke2_commands))
        self.assertTrue(all(KUBECONFIG_PATH in command for command in rendered.cluster_check_commands if "kubectl" in command))
        self.assertTrue(any(f"--kubeconfig {KUBECONFIG_PATH}" in command for command in rendered.helm_commands))

    def test_cluster_checks_are_rendered_before_rancher_commands(self):
        rendered = render_plan(sample_plan())
        self.assertTrue(any("kubectl get nodes -o wide" in command for command in rendered.cluster_check_commands))
        self.assertTrue(any("rollout status ds/rke2-ingress-nginx-controller" in command for command in rendered.cluster_check_commands))

    def test_cluster_checks_wait_for_pods_before_ingress_rollout(self):
        rendered = render_plan(sample_plan())
        joined = "\n".join(rendered.cluster_check_commands)
        first_pods_index = joined.index("kubectl get pods -A")
        wait_ds_index = joined.index("get ds/rke2-ingress-nginx-controller")
        rollout_index = joined.index("rollout status ds/rke2-ingress-nginx-controller")
        second_pods_index = joined.rindex("kubectl get pods -A")
        self.assertLess(first_pods_index, wait_ds_index)
        self.assertLess(wait_ds_index, rollout_index)
        self.assertLess(rollout_index, second_pods_index)
        self.assertIn("等待 node Ready", joined)
        self.assertNotIn("kubectl wait --for=condition=Ready pod --all -A", joined)
        self.assertNotIn("CrashLoopBackOff", joined)
        self.assertNotIn("ImagePullBackOff", joined)

    def test_self_signed_certificate_commands_are_rendered(self):
        rendered = render_plan(sample_plan())
        joined = "\n".join(rendered.certificate_commands)
        self.assertIn("tls.crt", joined)
        self.assertIn("tls.key", joined)
        self.assertIn("ca.pem", rendered.files[next(path for path in rendered.files if path.endswith("create_self-signed-cert.sh"))])
        self.assertIn(CERT_WORK_DIR, joined)
        self.assertTrue(any(path.endswith("create_self-signed-cert.sh") for path in rendered.files))

    def test_self_signed_private_ca_secret_commands_are_rendered(self):
        rendered = render_plan(sample_plan())
        joined = "\n".join(rendered.ca_secret_commands)
        self.assertIn("create namespace cattle-system", joined)
        self.assertIn("create secret generic tls-ca", joined)
        self.assertIn(f"--from-file=cacerts.pem={CERT_WORK_DIR}/ca.pem", joined)
        self.assertIn("kubectl apply -f -", joined)

    def test_uploaded_certificate_does_not_render_self_signed_commands(self):
        plan = sample_plan()
        plan.certificate.mode = "uploaded"
        rendered = render_plan(plan)
        self.assertEqual(rendered.certificate_commands, [])
        self.assertEqual(rendered.ca_secret_commands, [])
        self.assertFalse(any(path.startswith(CERT_WORK_DIR) for path in rendered.files))


if __name__ == "__main__":
    unittest.main()
