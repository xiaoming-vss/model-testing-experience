{{- define "ai-worker.configToml" -}}
{{- $backend := .Values.config.agent.backend | default "nanobot" -}}
{{- if not (has $backend (list "nanobot" "pi")) -}}
{{- fail "config.agent.backend must be nanobot or pi" -}}
{{- end -}}

[worker]
worker_id = ""
poll_interval_seconds = 5
heartbeat_interval_seconds = 15
max_concurrent_tasks = {{ int64 .Values.config.worker.max_concurrent_tasks }}
point_draft_concurrency = {{ int64 .Values.config.worker.point_draft_concurrency | default 4 }}
detailed_case_concurrency = {{ int64 .Values.config.worker.detailed_case_concurrency | default 4 }}
traceable_review_concurrency = {{ int64 .Values.config.worker.traceable_review_concurrency | default 4 }}
traceable_review_global_concurrency = {{ int64 .Values.config.worker.traceable_review_global_concurrency | default 4 }}
run_once = false

[platform]
base_url = {{ .Values.config.platform.base_url | default "http://control-plane:9000" | toJson }}
worker_token = $WORKER_TOKEN
request_timeout_seconds = 60

[agent]
backend = {{ $backend | toJson }}
{{ if eq $backend "pi" }}
[agent.pi]
runtime_root = "/data/runtime"
stream_idle_timeout_seconds = {{ float64 .Values.config.agent.pi.stream_idle_timeout_seconds }}
executable = "pi"
run_timeout_seconds = {{ float64 .Values.config.agent.pi.run_timeout_seconds }}
api = {{ .Values.config.agent.pi.api | default "openai-completions" | toJson }}
context_window_tokens = {{ int64 .Values.config.agent.pi.context_window_tokens }}
max_output_tokens = {{ int64 .Values.config.agent.pi.max_output_tokens }}
reasoning = {{ .Values.config.agent.pi.reasoning }}
thinking_level = {{ .Values.config.agent.pi.thinking_level | default "max" | toJson }}
{{ else }}
[agent.nanobot]
runtime_root = "/data/runtime"
stream_idle_timeout_seconds = {{ float64 .Values.config.agent.nanobot.stream_idle_timeout_seconds }}
{{ with .Values.config.agent.nanobot.provider_request_timeout_seconds }}
provider_request_timeout_seconds = {{ float64 . }}
{{ end }}
{{ end }}
[code_risk_analysis]
git_timeout_seconds = 300
workspace_retention_hours = 24
max_diff_chars = 1000000
max_repos = 20

[repository_profile]
git_timeout_seconds = 300
workspace_retention_hours = 24
max_repos = 20
max_output_chars = 100000

[ui_generation]
git_timeout_seconds = 300
workspace_retention_hours = 24
max_repo_size_mb = 500
max_repo_files = 200000
browser_exploration_seconds = {{ float64 .Values.config.ui_generation.browser_exploration_seconds }}
browser_use_vision = {{ .Values.config.ui_generation.browser_use_vision }}
browser_use_max_steps = {{ int64 .Values.config.ui_generation.browser_use_max_steps }}
browser_ignore_https_errors = {{ .Values.config.ui_generation.browser_ignore_https_errors }}
browser_executable_path = {{ .Values.config.ui_generation.browser_executable_path | toJson }}

[logging]
level = {{ .Values.config.logging.level | default "INFO" | toJson }}
console = true
dir = "/app/logs"
filename = "worker.log"
retention_days = {{ int64 .Values.config.logging.retention_days }}
{{- end -}}
