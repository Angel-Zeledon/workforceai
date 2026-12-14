{{- define "wf.name" -}}workforce{{- end -}}
{{- define "wf.fullname" -}}{{ .Release.Name }}{{- end -}}

{{- define "wf.labels" -}}
app.kubernetes.io/name: workforce
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "wf.selector" -}}
app.kubernetes.io/name: workforce
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{/* Imagen: wf.image (dict "root" . "key" "backend") */}}
{{- define "wf.image" -}}
{{- $img := index .root.Values.images .key -}}
{{- $reg := .root.Values.global.imageRegistry -}}
{{- $tag := $img.tag | default .root.Values.global.imageTag | default .root.Chart.AppVersion -}}
{{- if and $img.absolute (not $reg) -}}
{{ $img.repository }}:{{ $tag }}
{{- else if $reg -}}
{{ trimSuffix "/" $reg }}/{{ base $img.repository }}:{{ $tag }}
{{- else -}}
{{ $img.repository }}:{{ $tag }}
{{- end -}}
{{- end -}}

{{- define "wf.secretName" -}}
{{- .Values.secrets.existingSecret | default (printf "%s-secrets" (include "wf.fullname" .)) -}}
{{- end -}}

{{- define "wf.host" -}}
{{- required "global.host es obligatorio (la dirección pública, p. ej. ia.suempresa.com)" .Values.global.host -}}
{{- end -}}

{{- define "wf.dbSecret" -}}
{{- if .Values.postgresql.bundled -}}{{ include "wf.secretName" . }}{{- else -}}{{ required "externalDatabase.existingSecret es obligatorio cuando postgresql.bundled=false" .Values.externalDatabase.existingSecret }}{{- end -}}
{{- end -}}

{{/* Seguridad de contenedor restringida */}}
{{- define "wf.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  runAsNonRoot: true
  capabilities: {drop: ["ALL"]}
  seccompProfile: {type: RuntimeDefault}
{{- end -}}

{{- define "wf.podSecurity" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: {{ .Values.podSecurity.runAsUser }}
  runAsGroup: {{ .Values.podSecurity.runAsUser }}
  fsGroup: {{ .Values.podSecurity.fsGroup }}
  seccompProfile: {type: RuntimeDefault}
{{- end -}}

{{- define "wf.scheduling" -}}
{{- with .root.Values.nodeSelector }}
nodeSelector: {{ toYaml . | nindent 2 }}
{{- end }}
{{- with .root.Values.tolerations }}
tolerations: {{ toYaml . | nindent 2 }}
{{- end }}
{{- with .root.Values.affinity }}
affinity: {{ toYaml . | nindent 2 }}
{{- end }}
{{- if .root.Values.topologySpreadConstraints }}
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: kubernetes.io/hostname
    whenUnsatisfiable: ScheduleAnyway
    labelSelector:
      matchLabels: {{ include "wf.selector" (dict "component" .component "Release" .root.Release) | nindent 8 }}
{{- end }}
{{- end -}}

{{- define "wf.pullSecrets" -}}
{{- with .Values.global.imagePullSecrets }}
imagePullSecrets: {{ toYaml . | nindent 2 }}
{{- end }}
{{- end -}}

{{/* Variables de proveedores de modelo para el runtime (y las que el backend también lee). */}}
{{- define "wf.modelEnv" -}}
{{- $m := .Values.models -}}
{{- range $id, $p := $m.local }}
{{- if $p.baseUrl }}
- {name: {{ upper $id }}_BASE_URL, value: {{ $p.baseUrl | quote }}}
{{- if $p.model }}
- {name: {{ upper $id }}_MODEL, value: {{ $p.model | quote }}}
{{- end }}
{{- if $p.apiKeySecret }}
- name: {{ upper $id }}_API_KEY
  valueFrom: {secretKeyRef: {name: {{ $p.apiKeySecret }}, key: api-key}}
{{- end }}
{{- end }}
{{- end }}
{{- with $m.azureOpenai }}
{{- if .baseUrl }}
- {name: AZURE_OPENAI_BASE_URL, value: {{ .baseUrl | quote }}}
- {name: AZURE_OPENAI_MODEL, value: {{ .model | quote }}}
- {name: AZURE_OPENAI_PRIVATE, value: {{ .private | quote }}}
- name: AZURE_OPENAI_API_KEY
  valueFrom: {secretKeyRef: {name: {{ required "models.azureOpenai.apiKeySecret es obligatorio" .apiKeySecret }}, key: api-key}}
{{- end }}
{{- end }}
{{- range $id, $p := $m.cloud }}
{{- if $p.secret }}
- name: {{ upper $id }}_API_KEY
  valueFrom: {secretKeyRef: {name: {{ $p.secret }}, key: api-key}}
{{- if $p.model }}
- {name: {{ upper $id }}_MODEL, value: {{ $p.model | quote }}}
{{- end }}
{{- if and (hasKey $p "baseUrl") $p.baseUrl }}
- {name: {{ upper $id }}_BASE_URL, value: {{ $p.baseUrl | quote }}}
{{- end }}
{{- end }}
{{- end }}
{{- if $m.providerOrder }}
- {name: MODEL_PROVIDER_ORDER, value: {{ $m.providerOrder | quote }}}
{{- end }}
{{- if $m.allowedProviders }}
- {name: ALLOWED_PROVIDERS, value: {{ $m.allowedProviders | quote }}}
{{- end }}
{{- if $m.preferLocal }}
- {name: PREFER_LOCAL_MODELS, value: "true"}
{{- end }}
{{- if $m.localEndpointDomains }}
- {name: LOCAL_ENDPOINT_DOMAINS, value: {{ $m.localEndpointDomains | quote }}}
{{- end }}
{{- range $tier, $byProv := $m.tiers }}
{{- range $prov, $model := $byProv }}
- {name: MODEL_TIER_{{ upper $tier }}_{{ upper $prov }}, value: {{ $model | quote }}}
{{- end }}
{{- end }}
{{- range $prov, $usd := $m.dailyUsdCap }}
- {name: PROVIDER_DAILY_USD_CAP_{{ upper $prov }}, value: {{ $usd | quote }}}
{{- end }}
{{- end -}}

{{/* Proxy corporativo: solo si se define; NO_PROXY siempre cubre la red del clúster. */}}
{{- define "wf.proxyEnv" -}}
{{- $p := .Values.models.proxy -}}
{{- if $p.https }}
- {name: HTTPS_PROXY, value: {{ $p.https | quote }}}
- {name: https_proxy, value: {{ $p.https | quote }}}
{{- end }}
{{- if $p.http }}
- {name: HTTP_PROXY, value: {{ $p.http | quote }}}
- {name: http_proxy, value: {{ $p.http | quote }}}
{{- end }}
{{- if or $p.https $p.http }}
- {name: NO_PROXY, value: {{ $p.noProxy | quote }}}
- {name: no_proxy, value: {{ $p.noProxy | quote }}}
{{- end }}
{{- end -}}

{{- define "wf.commonEnv" -}}
- {name: DEPLOYMENT_MODE, value: {{ .Values.deployment.mode | quote }}}
- {name: OFFLINE_MODE, value: {{ .Values.deployment.offline | quote }}}
{{- if .Values.deployment.onPremRegion }}
- {name: ON_PREM_REGION, value: {{ .Values.deployment.onPremRegion | quote }}}
{{- end }}
{{- end -}}
