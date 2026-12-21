{{- define "control-plane.configToml" -}}
{{- $protocol := .Values.config.worker_protocol -}}
{{- if and (or $protocol.strict_reads $protocol.strict_checkpoints) (not $protocol.advertise_v1) -}}
{{- fail "Strict Worker protocol switches require advertise_v1" -}}
{{- end -}}
{{- if and $protocol.advertise_v1 (not $protocol.signing_kid) -}}
{{- fail "advertise_v1 requires signing_kid" -}}
{{- end -}}
{{- if and $protocol.signing_kid (not $protocol.verification_secret) -}}
{{- fail "signing_kid requires verification_secret" -}}
{{- end -}}
{{- if and .Values.config.api_interface_match.generation_enabled (not .Values.config.api_interface_match.enabled) -}}
{{- fail "api_interface_match.generation_enabled requires enabled" -}}
{{- end -}}
env = "production"
agent_origin = {{ .Values.config.agent_origin | toJson }}

[perf_reports]
trusted_write_urls = {{ .Values.config.perf_reports.trusted_write_urls | toJson }}

[test_run_notifications]
redis_url = $REDIS_URL

[http]
host = "0.0.0.0"
port = 9000

[security.jwt]
key = $JWT_KEY
user_expire_hours = 72
super_admin_expire_hours = 24

[security.super_admin]
username = {{ .Values.config.security.super_admin.username | default "" | toJson }}
email = {{ .Values.config.security.super_admin.email | default "" | toJson }}
initial_password = $ADMIN_PASSWORD

[security.login]
max_failures = 5
lock_minutes = 15
rate_limit_window_minutes = 15

[security.integration]
key = $INTEGRATION_KEY

[security.worker]
key = $WORKER_TOKEN

[security.integration_worker]
key = $INTEGRATION_WORKER_TOKEN

[security.perf_worker]
key = $PERF_WORKER_TOKEN

[worker_protocol]
advertise_v1 = {{ .Values.config.worker_protocol.advertise_v1 | default false }}
strict_reads = {{ .Values.config.worker_protocol.strict_reads | default false }}
strict_checkpoints = {{ .Values.config.worker_protocol.strict_checkpoints | default false }}
signing_kid = {{ .Values.config.worker_protocol.signing_kid | default "" | toJson }}

[api_interface_match]
unified_config_enabled = {{ .Values.config.api_interface_match.unified_config_enabled }}
enabled = {{ .Values.config.api_interface_match.enabled }}
generation_enabled = {{ .Values.config.api_interface_match.generation_enabled }}

[integration_execution]
enabled = {{ .Values.config.integration_execution.enabled | default false }}
project_ids = {{ .Values.config.integration_execution.project_ids | toJson }}
all_projects = {{ .Values.config.integration_execution.all_projects | default false }}
accept_submissions = {{ .Values.config.integration_execution.accept_submissions }}
claim_enabled = {{ .Values.config.integration_execution.claim_enabled }}
lease_seconds = {{ int64 .Values.config.integration_execution.lease_seconds }}
runtime_generation = {{ .Values.config.integration_execution.runtime_generation | default "" | toJson }}
succeeded_retention_days = 30
failed_retention_days = 90
claim_receipt_retention_days = 14
maintenance_batch_size = 100
restore_review_max_age_seconds = 3600
worker_presence_ttl_seconds = 120

[data.db.user]
pool_size = {{ int64 .Values.config.data.db.user.pool_size }}
max_overflow = {{ int64 .Values.config.data.db.user.max_overflow }}
pool_timeout_seconds = {{ int64 .Values.config.data.db.user.pool_timeout_seconds }}
pool_recycle_seconds = {{ int64 .Values.config.data.db.user.pool_recycle_seconds }}
dsn = $DATABASE_DSN

[storage.s3]
enabled = {{ .Values.config.storage.s3.enabled | default false }}
endpoint = {{ .Values.config.storage.s3.endpoint | default "" | toJson }}
region = {{ .Values.config.storage.s3.region | default "us-east-1" | toJson }}
bucket = {{ .Values.config.storage.s3.bucket | default "" | toJson }}
{{ if .Values.config.storage.s3.enabled -}}
access_key = $S3_ACCESS_KEY
secret_key = $S3_SECRET_KEY
{{ else -}}
access_key = ""
secret_key = ""
{{ end -}}
prefix = {{ .Values.config.storage.s3.prefix | default "mtx" | toJson }}
addressing_style = {{ .Values.config.storage.s3.addressing_style | default "path" | toJson }}
signature_seconds = 900
temporary_hours = 24
max_bytes = {{ int64 .Values.config.storage.s3.max_bytes }}

[asset_import]
max_bytes = 8388608
max_items = 10000
max_field_chars = 262144
max_depth = 32
max_nodes = 200000
max_concurrent = 2
{{- end -}}

{{- define "control-plane.workerLeaseKeyEnv" -}}
{{- with .Values.config.worker_protocol.verification_secret }}
- name: MTX_WORKER_LEASE_VERIFICATION_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ . | quote }}
      key: verification-keys.json
{{- end }}
{{- end }}
