{{/*
Shared Helm template helpers for the mymlflow chart.
Keeps name / label / image / env / scheduling logic in one place so the
per-resource templates stay readable and never drift apart.
*/}}

{{- define "pycaret.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "pycaret.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end -}}

{{- define "pycaret.selectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Resource names */}}
{{- define "pycaret.api.name" -}}{{ printf "%s-api" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.worker.name" -}}{{ printf "%s-worker" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.gpuAgent.name" -}}{{ printf "%s-gpu-agent" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.gpuWorker.name" -}}{{ printf "%s-gpu-worker" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.scheduler.name" -}}{{ printf "%s-scheduler" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.migrate.name" -}}{{ printf "%s-migrate" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.web.name" -}}{{ printf "%s-web" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.site.name" -}}{{ printf "%s-site" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.postgres.name" -}}{{ printf "%s-postgres" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.redis.name" -}}{{ printf "%s-redis" (include "pycaret.fullname" .) }}{{- end -}}
{{- define "pycaret.minio.name" -}}{{ printf "%s-minio" (include "pycaret.fullname" .) }}{{- end -}}

{{- define "pycaret.image" -}}
{{- $tag := default .Values.global.imageTag .image.tag -}}
{{ .image.repository }}:{{ $tag }}
{{- end -}}

{{/* Image of the scheduler and gpu.worker: own override, else the api / worker image. */}}
{{- define "pycaret.schedulerImage" -}}
{{- $img := dict "repository" (default .Values.api.image.repository .Values.scheduler.image.repository) "tag" (default .Values.api.image.tag .Values.scheduler.image.tag) -}}
{{ include "pycaret.image" (dict "Values" .Values "image" $img) }}
{{- end -}}

{{- define "pycaret.gpuWorkerImage" -}}
{{- $img := dict "repository" (default .Values.worker.image.repository .Values.gpu.worker.image.repository) "tag" (default .Values.worker.image.tag .Values.gpu.worker.image.tag) -}}
{{ include "pycaret.image" (dict "Values" .Values "image" $img) }}
{{- end -}}

{{- define "pycaret.imagePullSecrets" -}}
{{- with .Values.global.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end -}}

{{/* ServiceAccount used by every pod of the chart. */}}
{{- define "pycaret.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "pycaret.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{/* Name of the one Secret that holds the jwt + encryption keys ("" = use the per-key refs). */}}
{{- define "pycaret.secretsName" -}}
{{- if .Values.externalSecrets.enabled -}}
{{- default (printf "%s-secrets" (include "pycaret.fullname" .)) .Values.externalSecrets.targetSecretName -}}
{{- else -}}
{{- .Values.secrets.existingSecret -}}
{{- end -}}
{{- end -}}

{{/* Name of the Secret with the S3 access/secret key ("" = IRSA / workload identity). */}}
{{- define "pycaret.s3SecretName" -}}
{{- default .Values.externalS3.credentialsSecretRef.name .Values.externalS3.existingSecret -}}
{{- end -}}

{{/* Connection URLs. Resolved to the in-cluster service when the
    relevant dependency is enabled, otherwise the externalX values. */}}

{{- define "pycaret.databaseUrl" -}}
{{- if .Values.postgres.enabled -}}
postgresql+psycopg://{{ .Values.postgres.username }}:$(POSTGRES_PASSWORD)@{{ include "pycaret.postgres.name" . }}:5432/{{ .Values.postgres.database }}
{{- else -}}
{{ .Values.externalPostgres.url }}
{{- end -}}
{{- end -}}

{{- define "pycaret.redisUrl" -}}
{{- if .Values.redis.enabled -}}
redis://{{ include "pycaret.redis.name" . }}:6379/0
{{- else -}}
{{ .Values.externalRedis.url }}
{{- end -}}
{{- end -}}

{{- define "pycaret.s3Endpoint" -}}
{{- if .Values.minio.enabled -}}
http://{{ include "pycaret.minio.name" . }}:9000
{{- else -}}
{{ .Values.externalS3.endpoint }}
{{- end -}}
{{- end -}}

{{- define "pycaret.s3Bucket" -}}
{{- if .Values.minio.enabled -}}
{{ .Values.minio.bucket }}
{{- else -}}
{{ .Values.externalS3.bucket }}
{{- end -}}
{{- end -}}

{{/* Absolute URL of the app, used for CORS and PYCARET_PUBLIC_BASE_URL. */}}
{{- define "pycaret.appUrl" -}}
https://{{ default .Values.global.domain .Values.ingress.hostname }}
{{- end -}}

{{/*
Environment shared by every server process: api, scheduler, worker, gpu.worker
and the migration job. Takes the root context. POSTGRES_PASSWORD is listed
first because Kubernetes only expands $(VAR) references to variables defined
earlier in the list.
*/}}
{{- define "pycaret.serverEnv" -}}
{{- $sec := include "pycaret.secretsName" . -}}
{{- $s3sec := include "pycaret.s3SecretName" . -}}
{{- if .Values.postgres.enabled }}
- name: POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.postgres.passwordSecretRef.name }}
      key: {{ .Values.postgres.passwordSecretRef.key }}
{{- end }}
- name: PYCARET_DATABASE_URL
{{- if and (not .Values.postgres.enabled) .Values.externalPostgres.existingSecret }}
  valueFrom:
    secretKeyRef:
      name: {{ .Values.externalPostgres.existingSecret }}
      key: {{ .Values.externalPostgres.key }}
{{- else }}
  value: {{ include "pycaret.databaseUrl" . | quote }}
{{- end }}
- name: PYCARET_REDIS_URL
{{- if and (not .Values.redis.enabled) .Values.externalRedis.existingSecret }}
  valueFrom:
    secretKeyRef:
      name: {{ .Values.externalRedis.existingSecret }}
      key: {{ .Values.externalRedis.key }}
{{- else }}
  value: {{ include "pycaret.redisUrl" . | quote }}
{{- end }}
- name: PYCARET_STORAGE_ENDPOINT_URL
  value: {{ include "pycaret.s3Endpoint" . | quote }}
- name: PYCARET_STORAGE_BUCKET
  value: {{ include "pycaret.s3Bucket" . | quote }}
{{- if not .Values.minio.enabled }}
- name: PYCARET_STORAGE_REGION
  value: {{ .Values.externalS3.region | quote }}
{{- end }}
- name: PYCARET_PUBLIC_BASE_URL
  value: {{ include "pycaret.appUrl" . | quote }}
- name: PYCARET_CORS_ORIGINS
  value: {{ printf "[\"%s\"]" (include "pycaret.appUrl" .) | quote }}
- name: PYCARET_JWT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ default .Values.api.jwtSecretRef.name $sec }}
      key: {{ if $sec }}{{ .Values.secrets.keys.jwt }}{{ else }}{{ .Values.api.jwtSecretRef.key }}{{ end }}
- name: PYCARET_SECRETS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ default .Values.api.encryptionKeyRef.name $sec }}
      key: {{ if $sec }}{{ .Values.secrets.keys.encryption }}{{ else }}{{ .Values.api.encryptionKeyRef.key }}{{ end }}
{{- if .Values.minio.enabled }}
- name: PYCARET_STORAGE_ACCESS_KEY
  value: {{ .Values.minio.rootUser | quote }}
- name: PYCARET_STORAGE_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.minio.rootPasswordSecretRef.name }}
      key: {{ .Values.minio.rootPasswordSecretRef.key }}
{{- else if $s3sec }}
- name: PYCARET_STORAGE_ACCESS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ $s3sec }}
      key: {{ .Values.externalS3.accessKeyKey }}
- name: PYCARET_STORAGE_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ $s3sec }}
      key: {{ .Values.externalS3.secretKeyKey }}
{{- end }}
{{- range $k, $v := .Values.api.env }}
- name: {{ $k }}
  value: {{ $v | quote }}
{{- end }}
{{- end -}}

{{/*
Scheduling block for a pod. Argument: dict with
  root      the root context
  c         the component's values (api, worker, ...)
  component label value used by the topology spread selector
  inherit   true = fall back to the top-level nodeSelector / tolerations / affinity
*/}}
{{- define "pycaret.podScheduling" -}}
{{- $root := .root -}}
{{- $ns := .c.nodeSelector -}}
{{- $tol := .c.tolerations -}}
{{- $aff := .c.affinity -}}
{{- if .inherit -}}
{{- $ns = default $root.Values.nodeSelector .c.nodeSelector -}}
{{- $tol = default $root.Values.tolerations .c.tolerations -}}
{{- $aff = default $root.Values.affinity .c.affinity -}}
{{- end -}}
{{- with $ns }}
nodeSelector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with $tol }}
tolerations:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with $aff }}
affinity:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- if $root.Values.topologySpread.enabled }}
topologySpreadConstraints:
  - maxSkew: {{ $root.Values.topologySpread.maxSkew }}
    topologyKey: {{ $root.Values.topologySpread.topologyKey }}
    whenUnsatisfiable: {{ $root.Values.topologySpread.whenUnsatisfiable }}
    labelSelector:
      matchLabels:
        {{- include "pycaret.selectorLabels" $root | nindent 8 }}
        app.kubernetes.io/component: {{ .component }}
{{- end }}
{{- end -}}
