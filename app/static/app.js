const form = document.querySelector("#install-form");
const preview = document.querySelector("#preview");
const logs = document.querySelector("#logs");
let endpointTouched = false;
let rancherVersionTouched = false;

const DEFAULT_RANCHER_VERSIONS = {
  prime: "v2.13.5",
  "prime-gc": "v2.13.5-ent",
};

function value(name) {
  return new FormData(form).get(name)?.toString().trim() || "";
}

function checked(name) {
  return form.elements[name]?.checked || false;
}

function parseAdditionalValues(text) {
  const values = {};
  text.split("\n").map((line) => line.trim()).filter(Boolean).forEach((line) => {
    const index = line.indexOf("=");
    if (index > 0) {
      const key = line.slice(0, index).trim();
      const raw = line.slice(index + 1).trim();
      if (!key.startsWith("auditLog.")) {
        values[key] = raw;
      }
    }
  });
  return values;
}

function buildPlan() {
  const hostname = value("hostname");
  return {
    rancher: {
      rancher_type: value("rancher_type"),
      rancher_version: value("rancher_version"),
      rke2_version: value("rke2_version"),
      hostname,
      bootstrap_password: value("bootstrap_password"),
      chart_repo: value("chart_repo"),
      chart_name: "rancher",
      chart_version: value("chart_version"),
      chart_package_url: value("chart_package_url"),
      namespace: "cattle-system",
      tls_mode: value("tls_mode"),
      private_ca: checked("private_ca"),
      use_bundled_system_chart: checked("use_bundled_system_chart"),
      additional_values: parseAdditionalValues(value("additional_values")),
    },
    registry: {
      offline: checked("offline"),
      registry: value("registry"),
      skip_tls_verify: checked("skip_tls_verify"),
      mirror: value("mirror"),
      endpoint: value("endpoint"),
    },
    certificate: {
      mode: value("cert_mode"),
      hostname,
      trusted_ips: value("trusted_ips").split(",").map((item) => item.trim()).filter(Boolean),
      cert_upload_id: value("cert_upload_id") || null,
      key_upload_id: value("key_upload_id") || null,
    },
    rke2_node: {
      host: value("rke2_host"),
      ssh_user: value("rke2_user") || "ubuntu",
      ssh_port: Number(value("rke2_port") || 22),
      ssh_key_id: value("rke2_key_id") || null,
      sudo: true,
    },
    nginx_node: {
      host: value("nginx_host"),
      ssh_user: value("nginx_user") || "ubuntu",
      ssh_port: Number(value("nginx_port") || 22),
      ssh_key_id: value("nginx_key_id") || null,
      sudo: true,
    },
  };
}

async function uploadFile(input, url, targetName) {
  if (!input.files.length) return;
  const body = new FormData();
  body.append("file", input.files[0]);
  const response = await fetch(url, { method: "POST", body });
  if (!response.ok) throw new Error(await response.text());
  const result = await response.json();
  form.elements[targetName].value = result.id;
}

async function uploadInputs() {
  await uploadFile(document.querySelector("#rke2-key"), "/api/uploads/ssh-key", "rke2_key_id");
  await uploadFile(document.querySelector("#nginx-key"), "/api/uploads/ssh-key", "nginx_key_id");
  if (value("cert_mode") === "uploaded") {
    await uploadFile(document.querySelector("#cert-file"), "/api/uploads/cert?kind=cert", "cert_upload_id");
    await uploadFile(document.querySelector("#cert-key-file"), "/api/uploads/cert?kind=key", "key_upload_id");
  }
}

function renderPreview(plan) {
  const parts = [];
  parts.push("### RKE2 commands", ...plan.rke2_commands);
  parts.push("\n### Cluster check commands", ...(plan.cluster_check_commands || []));
  parts.push("\n### Certificate commands", ...(plan.certificate_commands || []));
  parts.push("\n### Nginx commands", ...plan.nginx_commands);
  parts.push("\n### CA secret commands", ...(plan.ca_secret_commands || []));
  parts.push("\n### Helm commands", ...plan.helm_commands);
  parts.push("\n### Files");
  Object.entries(plan.files).forEach(([path, content]) => {
    parts.push(`\n--- ${path}\n${content}`);
  });
  preview.textContent = parts.join("\n");
}

function normalizeEndpoint(registry) {
  const raw = registry.trim();
  if (!raw) return "";
  if (raw.startsWith("http://") || raw.startsWith("https://")) return raw;
  return `https://${raw}`;
}

function syncEndpointFromRegistry() {
  const endpoint = form.elements.endpoint;
  if (!endpointTouched && !endpoint.value.trim()) {
    endpoint.value = normalizeEndpoint(value("registry"));
  }
}

function updateCertificateFields() {
  const uploaded = value("cert_mode") === "uploaded";
  document.querySelectorAll(".cert-upload").forEach((field) => {
    field.hidden = !uploaded;
  });
  if (!uploaded) {
    form.elements.cert_upload_id.value = "";
    form.elements.key_upload_id.value = "";
  }
}

document.querySelector("#rancher-type").addEventListener("change", () => {
  const offline = document.querySelector("#offline");
  offline.checked = value("rancher_type") === "prime-gc";
  if (!rancherVersionTouched || Object.values(DEFAULT_RANCHER_VERSIONS).includes(value("rancher_version"))) {
    form.elements.rancher_version.value = DEFAULT_RANCHER_VERSIONS[value("rancher_type")] || DEFAULT_RANCHER_VERSIONS.prime;
    rancherVersionTouched = false;
  }
});
document.querySelector("#rancher-version").addEventListener("input", () => {
  rancherVersionTouched = true;
});
document.querySelector("#registry").addEventListener("input", syncEndpointFromRegistry);
form.elements.endpoint.addEventListener("input", () => {
  endpointTouched = Boolean(form.elements.endpoint.value.trim());
});
document.querySelector("#cert-mode").addEventListener("change", updateCertificateFields);

document.querySelector("#preview-btn").addEventListener("click", async () => {
  logs.textContent = "正在上传文件并生成预览...";
  await uploadInputs();
  const response = await fetch("/api/plans/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(buildPlan()),
  });
  if (!response.ok) {
    preview.textContent = await response.text();
    return;
  }
  renderPreview(await response.json());
  logs.textContent = "预览已生成";
});

document.querySelector("#install-btn").addEventListener("click", async () => {
  logs.textContent = "正在创建安装任务...\n";
  await uploadInputs();
  const response = await fetch("/api/installations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(buildPlan()),
  });
  if (!response.ok) {
    logs.textContent = await response.text();
    return;
  }
  const task = await response.json();
  const events = new EventSource(`/api/installations/${task.id}/events`);
  events.onmessage = (event) => {
    const row = JSON.parse(event.data);
    logs.textContent += `[${row.level}] ${row.message}\n`;
    logs.scrollTop = logs.scrollHeight;
  };
  events.addEventListener("status", (event) => {
    logs.textContent += `\n任务状态: ${event.data}\n`;
    events.close();
  });
});

updateCertificateFields();
