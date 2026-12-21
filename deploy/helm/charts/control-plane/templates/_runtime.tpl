{{/* 只将本服务需要的键交给初始化容器。运行容器只读挂载合并后的文件。 */}}
{{- define "control-plane.initConfig" -}}
{{- $keys := list "DATABASE_DSN" "REDIS_URL" "JWT_KEY" "ADMIN_PASSWORD" "INTEGRATION_KEY" "WORKER_TOKEN" "INTEGRATION_WORKER_TOKEN" "PERF_WORKER_TOKEN" -}}
{{- if .Values.config.storage.s3.enabled -}}
{{- $keys = concat $keys (list "S3_ACCESS_KEY" "S3_SECRET_KEY") -}}
{{- end -}}
{{- if or (hasKey .Values "configSecret") (regexMatch `"(dsn|redis_url|key|worker_token|access_key|secret_key|initial_password)":` (toJson .Values.config)) }}
{{- fail "Remove legacy credentials/configSecret from values and use existingSecret" }}
{{- end }}
initContainers:
  - name: init-config
    image: {{ include "control-plane.image" . | quote }}
    imagePullPolicy: {{ .Values.image.pullPolicy }}
    securityContext:
      allowPrivilegeEscalation: false
      readOnlyRootFilesystem: true
      capabilities:
        drop: ["ALL"]
    command:
      - python
      - -I
      - -c
      - |
        import json, os, re, tomllib
        from pathlib import Path

        def substitute(match):
            key = match[1]
            value = os.environ[key]
            if not value.strip() and key != "REDIS_URL":
                raise SystemExit("Empty Secret key: " + key)
            return json.dumps(value, ensure_ascii=False).replace(chr(127), r"\u007f")

        source, = Path("/template").glob("*.toml")
        text = re.sub(r"(?m)(?<= = )\$([A-Z0-9_]+)$", substitute, source.read_text())
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            raise SystemExit("Invalid runtime TOML") from None
        os.umask(0o077)
        (Path("/runtime-config") / source.name).write_text(text)
    env:
      {{- range $key := $keys }}
      - name: {{ $key }}
        valueFrom:
          secretKeyRef:
            name: {{ required "existingSecret is required" $.Values.existingSecret | quote }}
            key: {{ $key }}
      {{- end }}
    volumeMounts:
      - name: config-template
        mountPath: /template
        readOnly: true
      - name: config
        mountPath: /runtime-config
{{- end -}}
