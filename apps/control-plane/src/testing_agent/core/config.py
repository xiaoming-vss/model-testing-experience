from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from testing_agent.core.import_limits import ImportLimits
from testing_agent.core.ldap_config import LdapSettings
from testing_agent.core.object_storage import ObjectStorageSettings
from testing_agent.core.worker_protocol import WorkerProtocolSettings


@dataclass(frozen=True, slots=True)
class IntegrationExecutionSettings:
    enabled: bool = False
    project_ids: tuple[str, ...] = ()
    all_projects: bool = False
    accept_submissions: bool = True
    claim_enabled: bool = True
    lease_seconds: int = 60
    runtime_generation: str = ""
    succeeded_retention_days: int = 30
    failed_retention_days: int = 90
    claim_receipt_retention_days: int = 14
    maintenance_batch_size: int = 100
    restore_review_max_age_seconds: int = 3600
    worker_presence_ttl_seconds: int = 120

    def __post_init__(self):
        for name in ("enabled", "all_projects", "accept_submissions", "claim_enabled"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"integration_execution.{name} must be a boolean")
        if type(self.lease_seconds) is not int or not 10 <= self.lease_seconds <= 600:
            raise ValueError("integration_execution.lease_seconds must be between 10 and 600")
        if any(not isinstance(value, str) or not value for value in self.project_ids):
            raise ValueError("integration_execution.project_ids must contain nonempty strings")
        if self.enabled and not self.runtime_generation:
            raise ValueError("Enabled integration execution requires runtime_generation")
        for name, maximum in (
            ("succeeded_retention_days", 3650),
            ("failed_retention_days", 3650),
            ("claim_receipt_retention_days", 3650),
            ("maintenance_batch_size", 1000),
            ("restore_review_max_age_seconds", 86400),
        ):
            if type(getattr(self, name)) is not int or not 1 <= getattr(self, name) <= maximum:
                raise ValueError(f"integration_execution.{name} must be between 1 and {maximum}")
        if (
            type(self.worker_presence_ttl_seconds) is not int
            or not 10 <= self.worker_presence_ttl_seconds <= 3600
        ):
            raise ValueError("integration_execution.worker_presence_ttl_seconds must be 10..3600")

    def uses_worker(self, project_id: str) -> bool:
        return self.enabled and (self.all_projects or project_id in self.project_ids)


@dataclass(frozen=True, slots=True)
class SuperAdminSettings:
    username: str = ""
    email: str = ""
    initial_password: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.username.strip() and self.email.strip())

    def __post_init__(self):
        for name in ("username", "email", "initial_password"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"security.super_admin.{name} must be a string")


@dataclass(frozen=True, slots=True)
class LoginSecuritySettings:
    max_failures: int = 5
    lock_minutes: int = 15
    rate_limit_window_minutes: int = 15

    def __post_init__(self):
        for name, maximum in (
            ("max_failures", 100),
            ("lock_minutes", 1440),
            ("rate_limit_window_minutes", 1440),
        ):
            if type(getattr(self, name)) is not int or not 1 <= getattr(self, name) <= maximum:
                raise ValueError(f"security.login.{name} must be between 1 and {maximum}")


@dataclass(frozen=True, slots=True)
class ApiInterfaceMatchSettings:
    enabled: bool = False
    generation_enabled: bool = False
    unified_config_enabled: bool = False

    def __post_init__(self) -> None:
        if any(
            type(value) is not bool
            for value in (self.enabled, self.generation_enabled, self.unified_config_enabled)
        ):
            raise ValueError("api_interface_match switches must be booleans")
        if self.generation_enabled and not self.enabled:
            raise ValueError("api_interface_match.generation_enabled requires enabled")


@dataclass(frozen=True, slots=True)
class Settings:
    env: str
    http_host: str
    http_port: int
    jwt_key: str
    integration_key: str
    worker_key: str
    database_url: str
    agent_origin: str = ""
    perf_report_urls: tuple[str, ...] = ()
    s3: ObjectStorageSettings = ObjectStorageSettings()
    integration_worker_key: str = ""
    perf_worker_key: str = ""
    integration_execution: IntegrationExecutionSettings = IntegrationExecutionSettings()
    api_interface_match: ApiInterfaceMatchSettings = ApiInterfaceMatchSettings()
    jwt_user_expire_hours: int = 72
    jwt_super_admin_expire_hours: int = 24
    super_admin: SuperAdminSettings = SuperAdminSettings()
    login_security: LoginSecuritySettings = LoginSecuritySettings()
    ldap: LdapSettings = LdapSettings()
    asset_import: ImportLimits = ImportLimits()
    test_run_redis_url: str = ""
    db_pool_recycle_seconds: int = 1800
    db_pool_timeout_seconds: int = 10
    db_pool_size: int = 20
    db_max_overflow: int = 10
    worker_protocol: WorkerProtocolSettings = field(default_factory=WorkerProtocolSettings)

    def __post_init__(self):
        if self.agent_origin:
            url = urlsplit(self.agent_origin)
            local = self.env == "local" and url.hostname in {"localhost", "127.0.0.1", "::1"}
            if (
                not url.hostname
                or url.username is not None
                or url.path
                or url.query
                or url.fragment
                or url.scheme != "https"
                and not (local and url.scheme == "http")
                or url.geturl() != self.agent_origin
                or "\\" in self.agent_origin
                or " " in self.agent_origin
            ):
                raise ValueError(
                    "agent_origin must be a trusted HTTPS origin without trailing slash"
                )
            _ = url.port

        for key, value, maximum in (
            ("pool_timeout_seconds", self.db_pool_timeout_seconds, 120),
            ("pool_recycle_seconds", self.db_pool_recycle_seconds, 86400),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"data.db.user.{key} must be between 1 and {maximum}")
        if type(self.db_pool_size) is not int or not 1 <= self.db_pool_size <= 100:
            raise ValueError("data.db.user.pool_size must be between 1 and 100")
        if type(self.db_max_overflow) is not int or not 0 <= self.db_max_overflow <= 100:
            raise ValueError("data.db.user.max_overflow must be between 0 and 100")
        if self.integration_worker_key and self.integration_worker_key == self.worker_key:
            raise ValueError(
                "Integration Worker credentials must differ from existing Worker credentials"
            )
        if self.perf_worker_key and self.perf_worker_key in {
            self.worker_key,
            self.integration_worker_key,
        }:
            raise ValueError("Perf Worker credentials must differ from existing Worker credentials")
        credentials = {
            value.encode("utf-8").lower()
            for key in (
                self.worker_key,
                self.integration_worker_key,
                self.perf_worker_key,
                self.integration_key,
                self.jwt_key,
            )
            for value in (key, key.strip())
        }
        for key in self.worker_protocol.verification_keys.values():
            # Reject both literal reuse and a hex encoding of the credential bytes.
            if {key.encode("ascii").lower(), bytes.fromhex(key).lower()} & credentials:
                raise ValueError("Worker protocol keys must differ from authentication credentials")
        if self.integration_execution.enabled and not self.integration_worker_key:
            raise ValueError("Enabled integration execution requires a dedicated Worker key")
        for name in ("jwt_user_expire_hours", "jwt_super_admin_expire_hours"):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= 24 * 365:
                raise ValueError(f"security.jwt.{name} must be between 1 and 8760")

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> Settings:
        security = data.get("security", {})
        execution = dict(data.get("integration_execution", {}))
        project_ids = execution.get("project_ids", [])
        if not isinstance(project_ids, (list, tuple)):
            raise ValueError("integration_execution.project_ids must be a list")
        execution["project_ids"] = tuple(project_ids)
        urls = data.get("perf_reports", {}).get("trusted_write_urls")
        if urls is None:
            urls = (
                ["http://127.0.0.1:19091/api/v1/write", "http://localhost:19091/api/v1/write"]
                if data.get("env", "local") == "local"
                else []
            )
        if not isinstance(urls, list) or not all(isinstance(url, str) for url in urls):
            raise ValueError("perf_reports.trusted_write_urls must be a list of URLs")
        jwt = security.get("jwt", {})
        db_user = data.get("data", {}).get("db", {}).get("user", {})
        return cls(
            worker_protocol=WorkerProtocolSettings(**data.get("worker_protocol", {})),
            asset_import=ImportLimits(**data.get("asset_import", {})),
            test_run_redis_url=data.get("test_run_notifications", {}).get("redis_url", ""),
            integration_worker_key=security.get("integration_worker", {}).get("key", ""),
            perf_worker_key=security.get("perf_worker", {}).get("key", ""),
            integration_execution=IntegrationExecutionSettings(**execution),
            api_interface_match=ApiInterfaceMatchSettings(**data.get("api_interface_match", {})),
            perf_report_urls=tuple(urls),
            s3=ObjectStorageSettings(**data.get("storage", {}).get("s3", {})),
            env=data.get("env", "local"),
            http_host=data.get("http", {}).get("host", "127.0.0.1"),
            http_port=int(data.get("http", {}).get("port", 9000)),
            agent_origin=data.get("agent_origin", ""),
            jwt_key=jwt.get("key", "change-me"),
            jwt_user_expire_hours=int(jwt.get("user_expire_hours", 72)),
            jwt_super_admin_expire_hours=int(jwt.get("super_admin_expire_hours", 24)),
            super_admin=SuperAdminSettings(**security.get("super_admin", {})),
            login_security=LoginSecuritySettings(**security.get("login", {})),
            ldap=LdapSettings(),  # LDAP is configured exclusively through the database.
            integration_key=security.get("integration", {}).get("key", "change-me"),
            worker_key=security.get("worker", {}).get("key", ""),
            database_url=db_user.get("dsn", ""),
            db_pool_recycle_seconds=db_user.get("pool_recycle_seconds", 1800),
            db_pool_timeout_seconds=db_user.get("pool_timeout_seconds", 10),
            db_pool_size=db_user.get("pool_size", 20),
            db_max_overflow=db_user.get("max_overflow", 10),
        )


def load_settings(path: str | os.PathLike[str] | None = None) -> Settings:
    config_path = Path(path or os.getenv("APP_CONF") or "config/local.toml")
    data: dict[str, Any] = {}
    if config_path.exists():
        with config_path.open("rb") as fh:
            data = tomllib.load(fh)
    if (key_ring := os.environ.get("MTX_WORKER_LEASE_VERIFICATION_KEYS")) is not None:
        try:
            keys = json.loads(key_ring)
        except ValueError:
            raise ValueError("Invalid Worker lease verification key ring") from None
        data.setdefault("worker_protocol", {})["verification_keys"] = keys
    return Settings.from_mapping(data)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
