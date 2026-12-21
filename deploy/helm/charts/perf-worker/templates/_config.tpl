{{- define "perf-worker.configToml" -}}
mode = "poll"

[control_plane]
base_url = {{ .Values.config.control_plane.base_url | toJson }}
worker_token = $PERF_WORKER_TOKEN
timeout_seconds = 15
retry_attempts = 3

[worker]
id = ""
health_file = "/app/runtime/health.json"
health_max_age_seconds = 90
poll_interval_seconds = {{ float64 .Values.config.worker.poll_interval_seconds }}
heartbeat_interval_seconds = {{ float64 .Values.config.worker.heartbeat_interval_seconds }}
lease_margin_seconds = 5
shutdown_grace_seconds = 60

[k6]
binary = "k6"
expected_version = "2.3.0"

[runner]
workspace_root = "/app/runtime/runs"
max_duration_seconds = {{ int64 .Values.config.runner.max_duration_seconds }}
stop_grace_seconds = 30
max_data_file_mb = {{ int64 .Values.config.runner.max_data_file_mb }}
max_summary_mb = {{ int64 .Values.config.runner.max_summary_mb }}

[once]
snapshot_file = ""
{{- end -}}
