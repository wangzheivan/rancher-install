from __future__ import annotations

import json
from typing import Any, Literal

try:
    from pydantic import BaseModel, Field, field_validator
except ModuleNotFoundError:  # pragma: no cover - container image installs pydantic through FastAPI
    class _FieldInfo:
        def __init__(self, default=None, default_factory=None, **_: Any) -> None:
            self.default = default
            self.default_factory = default_factory

        def value(self):
            if self.default_factory:
                return self.default_factory()
            return self.default

    def Field(default=None, default_factory=None, **kwargs: Any):
        return _FieldInfo(default=default, default_factory=default_factory, **kwargs)

    def field_validator(*_: Any, **__: Any):
        def decorator(func):
            return func

        return decorator

    class BaseModel:
        def __init__(self, **data: Any) -> None:
            annotations = getattr(self, "__annotations__", {})
            for name in annotations:
                class_value = getattr(self.__class__, name, None)
                if isinstance(class_value, _FieldInfo):
                    value = class_value.value()
                else:
                    value = class_value
                setattr(self, name, data.pop(name, value))
            for name, value in data.items():
                setattr(self, name, value)

        def model_dump_json(self) -> str:
            return json.dumps(self._dump(), ensure_ascii=False)

        def _dump(self):
            result = {}
            for key, value in self.__dict__.items():
                if isinstance(value, BaseModel):
                    result[key] = value._dump()
                elif isinstance(value, list):
                    result[key] = [item._dump() if isinstance(item, BaseModel) else item for item in value]
                else:
                    result[key] = value
            return result


RancherType = Literal["prime", "prime-gc"]
CertificateMode = Literal["self-signed", "uploaded"]
TLSMode = Literal["external", "secret"]


class NodeConfig(BaseModel):
    host: str
    ssh_user: str = "root"
    ssh_port: int = Field(default=22, ge=1, le=65535)
    ssh_key_id: str | None = None
    sudo: bool = True


class RegistryConfig(BaseModel):
    offline: bool = False
    registry: str = ""
    skip_tls_verify: bool = False
    mirror: str = ""
    endpoint: str = ""


class CertificateConfig(BaseModel):
    mode: CertificateMode = "self-signed"
    hostname: str
    trusted_ips: list[str] = Field(default_factory=list)
    cert_upload_id: str | None = None
    key_upload_id: str | None = None


class RancherConfig(BaseModel):
    rancher_type: RancherType = "prime"
    rancher_version: str
    rke2_version: str
    hostname: str
    bootstrap_password: str = ""
    chart_repo: str = ""
    chart_name: str = "rancher"
    chart_version: str = ""
    chart_package_url: str = ""
    namespace: str = "cattle-system"
    tls_mode: TLSMode = "external"
    private_ca: bool = True
    use_bundled_system_chart: bool = True
    additional_values: dict[str, Any] = Field(default_factory=dict)

    @field_validator("additional_values")
    @classmethod
    def reject_audit_log_values(cls, values: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in values.items() if not key.startswith("auditLog.")}


class InstallPlan(BaseModel):
    rancher: RancherConfig
    registry: RegistryConfig = Field(default_factory=RegistryConfig)
    certificate: CertificateConfig
    rke2_node: NodeConfig
    nginx_node: NodeConfig


class RenderedPlan(BaseModel):
    rke2_commands: list[str]
    cluster_check_commands: list[str] = Field(default_factory=list)
    certificate_commands: list[str] = Field(default_factory=list)
    ca_secret_commands: list[str] = Field(default_factory=list)
    nginx_commands: list[str]
    helm_commands: list[str]
    files: dict[str, str]


class UploadResponse(BaseModel):
    id: str
    filename: str


class InstallationResponse(BaseModel):
    id: int
    status: str
