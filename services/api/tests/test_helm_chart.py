"""Structural checks for the Helm chart in ``infra/helm/pycaret``.

There is no ``helm`` binary on the test machine, so these tests read the
chart files as text/YAML and check the properties that break installs:
value paths that do not exist, unbalanced template blocks, missing probes or
resources, drifting selector labels, the migration hook, the scheduler split
and the GPU pool. They need no network and no cluster.

They cannot prove that the templates render: run ``helm lint`` and
``helm template`` in CI or by hand for that.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

CHART = Path(__file__).resolve().parents[3] / "infra" / "helm" / "pycaret"
TEMPLATES = CHART / "templates"

pytestmark = pytest.mark.skipif(
    not CHART.is_dir(), reason="infra/helm chart not present in this checkout"
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _template(name: str) -> str:
    return _read(TEMPLATES / name)


def _load_yaml(path: Path) -> dict:
    data = yaml.safe_load(_read(path))
    assert isinstance(data, dict), f"{path.name} must be a mapping"
    return data


@pytest.fixture(scope="module")
def values() -> dict:
    return _load_yaml(CHART / "values.yaml")


def _strip_comments(text: str) -> str:
    """Remove ``{{/* ... */}}`` template comments (they may mention keywords)."""
    return re.sub(r"\{\{-?\s*/\*.*?\*/\s*-?\}\}", "", text, flags=re.S)


# ----------------------------------------------------------------- chart + values


def test_chart_yaml_is_v2_and_bumped():
    chart = _load_yaml(CHART / "Chart.yaml")
    assert chart["apiVersion"] == "v2"
    assert chart["name"] == "pycaret"
    assert chart["version"] == "0.2.0"


@pytest.mark.parametrize("name", ["values.yaml", "values-dev.yaml", "values-prod.yaml"])
def test_values_files_parse(name):
    assert _load_yaml(CHART / name)


def test_cert_manager_example_parses():
    data = _load_yaml(CHART / "values-examples" / "cert-manager-ingress.yaml")
    assert "cert-manager.io/cluster-issuer" in data["ingress"]["annotations"]


def _path_exists(values: dict, path: list[str]) -> bool:
    node = values
    for i, key in enumerate(path):
        if not isinstance(node, dict):
            return False
        if key not in node:
            return False
        node = node[key]
        # An empty mapping is free-form (e.g. api.env, annotations): anything below is fine.
        if isinstance(node, dict) and not node and i < len(path) - 1:
            return True
    return True


def test_every_referenced_value_exists_in_values_yaml(values):
    ref = re.compile(r"\.Values\.([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)")
    missing: list[str] = []
    for tpl in sorted(TEMPLATES.iterdir()):
        if tpl.suffix not in {".yaml", ".tpl", ".txt"}:
            continue
        for match in ref.finditer(_read(tpl)):
            path = match.group(1).split(".")
            if not _path_exists(values, path):
                missing.append(f"{tpl.name}: .Values.{match.group(1)}")
    assert not missing, "values referenced but not defined in values.yaml:\n" + "\n".join(
        sorted(set(missing))
    )


def test_values_overrides_only_use_known_top_level_keys(values):
    for name in ("values-dev.yaml", "values-prod.yaml"):
        extra = set(_load_yaml(CHART / name)) - set(values)
        assert not extra, f"{name} sets unknown keys: {sorted(extra)}"


def test_no_plaintext_secret_defaults(values):
    bad: list[str] = []

    def walk(node, trail):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, trail + [str(k)])
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, trail + [str(i)])
        elif isinstance(node, str) and node:
            last = trail[-1].lower()
            if last in {"password", "passwd", "token", "apikey", "jwtsecret", "secret"}:
                bad.append(".".join(trail))
            if re.search(r"://[^/\s:@]+:[^/\s@]+@", node):
                bad.append(".".join(trail) + " (URL with credentials)")

    walk(values, [])
    assert not bad, f"plaintext secrets in values.yaml: {bad}"


# ----------------------------------------------------------------- template syntax


def test_template_blocks_are_balanced():
    opener = re.compile(r"\{\{-?\s*(?:if|with|range|define)\b")
    closer = re.compile(r"\{\{-?\s*end\b")
    for tpl in sorted(TEMPLATES.iterdir()):
        if tpl.suffix not in {".yaml", ".tpl", ".txt"}:
            continue
        text = _strip_comments(_read(tpl))
        assert len(opener.findall(text)) == len(closer.findall(text)), (
            f"{tpl.name}: unbalanced if/with/range/define vs end"
        )


def test_template_braces_are_balanced():
    for tpl in sorted(TEMPLATES.iterdir()):
        text = _read(tpl)
        assert text.count("{{") == text.count("}}"), f"{tpl.name}: unbalanced braces"


def test_notes_txt_exists():
    assert (TEMPLATES / "NOTES.txt").is_file()


# ----------------------------------------------------------------- workloads

DEPLOYMENTS = {
    "api-deployment.yaml": "api",
    "scheduler-deployment.yaml": "scheduler",
    "worker-deployment.yaml": "worker",
    "gpu-worker-deployment.yaml": "gpu-worker",
    "web-deployment.yaml": "web",
    "site-deployment.yaml": "site",
}


@pytest.mark.parametrize("fname,component", sorted(DEPLOYMENTS.items()))
def test_deployment_has_resources_and_matching_labels(fname, component):
    text = _template(fname)
    assert "resources:" in text and "toYaml .Values." in text, f"{fname}: no resources"
    assert "image:" in text
    # selector and pod template must use the same label set
    sel = f"app.kubernetes.io/component: {component}"
    assert text.count(sel) >= 3, f"{fname}: component label missing in metadata/selector/template"
    assert text.count('include "pycaret.selectorLabels"') >= 2, (
        f"{fname}: selector and pod template must both include pycaret.selectorLabels"
    )
    assert "matchLabels:" in text


@pytest.mark.parametrize("fname", ["api-deployment.yaml", "scheduler-deployment.yaml", "web-deployment.yaml"])
def test_http_workloads_have_all_probes(fname):
    text = _template(fname)
    for probe in ("startupProbe:", "livenessProbe:", "readinessProbe:"):
        assert probe in text, f"{fname}: missing {probe}"
    assert "/healthz" in text


def test_api_and_scheduler_readiness_uses_readyz():
    for fname in ("api-deployment.yaml", "scheduler-deployment.yaml"):
        text = _template(fname)
        ready = text.split("readinessProbe:", 1)[1]
        assert "/readyz" in ready.split("---", 1)[0]


def test_workers_document_why_they_have_no_probe():
    for fname in ("worker-deployment.yaml", "gpu-worker-deployment.yaml"):
        text = _template(fname)
        assert "livenessProbe:" not in text and "readinessProbe:" not in text
        assert re.search(r"#\s*No probes?", text), f"{fname}: add a comment explaining the missing probe"


def test_dependencies_have_resources():
    text = _template("dependencies.yaml")
    for dep in ("postgres", "redis", "minio"):
        assert f"toYaml .Values.{dep}.resources" in text


def test_all_containers_run_non_root_where_images_allow():
    for fname in ("api-deployment.yaml", "scheduler-deployment.yaml", "worker-deployment.yaml",
                  "gpu-worker-deployment.yaml", "migrate-job.yaml"):
        text = _template(fname)
        assert "podSecurityContext" in text and ".Values.securityContext" in text, fname


def test_default_security_contexts_are_non_root(values):
    assert values["podSecurityContext"]["runAsNonRoot"] is True
    assert values["podSecurityContext"]["runAsUser"] == 10001  # Dockerfile.api user
    assert values["securityContext"]["allowPrivilegeEscalation"] is False
    assert values["web"]["podSecurityContext"]["runAsNonRoot"] is True


# ----------------------------------------------------------------- migration job


def test_migrate_job_is_a_pre_install_pre_upgrade_hook(values):
    text = _template("migrate-job.yaml")
    assert "kind: Job" in text
    assert "helm.sh/hook" in text and ".Values.migrations.hooks" in text
    assert values["migrations"]["hooks"] == "pre-install,pre-upgrade"
    assert "before-hook-creation,hook-succeeded" in text
    assert '["pycaret-server", "migrate"]' in text
    assert "backoffLimit" in text and "activeDeadlineSeconds" in text
    assert "if .Values.migrations.enabled" in text
    assert values["migrations"]["enabled"] is True
    assert "resources:" in text


def test_server_env_is_shared_by_all_server_processes():
    helpers = _template("_helpers.tpl")
    assert 'define "pycaret.serverEnv"' in helpers
    for fname in ("api-deployment.yaml", "scheduler-deployment.yaml", "worker-deployment.yaml",
                  "gpu-worker-deployment.yaml", "migrate-job.yaml"):
        assert 'include "pycaret.serverEnv"' in _template(fname), fname
    # Kubernetes expands $(POSTGRES_PASSWORD) only if it is defined earlier in the list.
    body = helpers.split('define "pycaret.serverEnv"', 1)[1]
    assert body.index("POSTGRES_PASSWORD") < body.index("PYCARET_DATABASE_URL")


def test_hook_prerequisites_are_hooks_too():
    assert "helm.sh/hook" in _template("serviceaccount.yaml")
    assert "helm.sh/hook" in _template("externalsecret.yaml")


# ----------------------------------------------------------------- scheduler


def test_scheduler_is_single_replica_recreate_with_scheduler_enabled():
    text = _template("scheduler-deployment.yaml")
    assert "replicas: 1" in text
    assert "type: Recreate" in text
    assert re.search(r"PYCARET_SCHEDULER_ENABLED\s*\n\s*value: \"true\"", text)
    assert "kind: Service" not in text  # not behind a Service
    assert "defence in depth" in text


def test_api_disables_in_process_scheduler_when_split(values):
    text = _template("api-deployment.yaml")
    assert re.search(
        r"if \.Values\.scheduler\.enabled .*?PYCARET_SCHEDULER_ENABLED\s*\n\s*value: \"false\"",
        text,
        flags=re.S,
    )
    assert values["scheduler"]["enabled"] is True


def test_service_selectors_do_not_match_scheduler_or_workers():
    for fname in ("api-deployment.yaml", "web-deployment.yaml"):
        svc = _template(fname).split("kind: Service", 1)[1]
        assert "component: scheduler" not in svc and "component: worker" not in svc


# ----------------------------------------------------------------- autoscaling + PDB


def test_hpa_templates_exist_and_deployments_omit_replicas_when_enabled(values):
    hpa = _template("hpa.yaml")
    assert "autoscaling/v2" in hpa
    assert "kind: HorizontalPodAutoscaler" in hpa
    assert "Values.api.autoscaling.enabled" in hpa and "Values.worker.autoscaling.enabled" in hpa
    for fname, key in (("api-deployment.yaml", "api"), ("worker-deployment.yaml", "worker")):
        text = _template(fname)
        m = re.search(
            rf"if not \.Values\.{key}\.autoscaling\.enabled \}}\}}\s*\n\s*replicas: ", text
        )
        assert m, f"{fname}: replicas must be omitted when autoscaling is enabled"
        assert values[key]["autoscaling"]["enabled"] is False
        for k in ("minReplicas", "maxReplicas", "targetCPUUtilizationPercentage",
                  "targetMemoryUtilizationPercentage"):
            assert k in values[key]["autoscaling"]


def test_pdbs_cover_api_web_worker_and_keep_old_values(values):
    text = _template("pdb.yaml")
    assert "policy/v1" in text
    assert 'list "api" "web" "worker"' in text
    pdb = values["observability"]["podDisruptionBudget"]
    assert pdb["enabled"] is True and pdb["minAvailable"] == 1


# ----------------------------------------------------------------- gpu pool


def test_gpu_worker_requests_a_gpu_and_is_off_by_default(values):
    gpu = values["gpu"]
    assert any(t.get("key") == "nvidia.com/gpu" and t.get("effect") == "NoSchedule"
               for t in gpu["tolerations"])
    for k in ("nodeSelector", "affinity", "runtimeClassName"):
        assert k in gpu
    worker = gpu["worker"]
    assert worker["enabled"] is False
    assert worker["queues"] == "gpu"
    assert worker["resources"]["limits"]["nvidia.com/gpu"] == 1
    for k in ("replicaCount", "image"):
        assert k in worker
    text = _template("gpu-worker-deployment.yaml")
    assert "if .Values.gpu.worker.enabled" in text
    assert "toYaml .Values.gpu.worker.resources" in text
    assert "--queues" in text and ".Values.gpu.worker.queues" in text


def test_one_gpu_block_for_workers_and_agents(values):
    """INT22: platform's gpuWorker and dltrain's gpuAgents are one ``gpu`` block."""
    assert "gpuWorker" not in values and "gpuAgents" not in values
    agents = values["gpu"]["agents"]
    assert agents["enabled"] is False and agents["gpusPerAgent"] == 1
    text = _template("gpu-agent-deployment.yaml")
    assert "if .Values.gpu.agents.enabled" in text
    assert "$sched.tolerations" in text and "$sched.nodeSelector" in text
    for tpl in TEMPLATES.iterdir():
        body = _read(tpl)
        assert ".Values.gpuWorker" not in body and ".Values.gpuAgents" not in body, tpl.name


# ----------------------------------------------------------------- external services


def test_external_services_support_url_or_existing_secret(values):
    assert {"url", "existingSecret", "key"} <= set(values["externalPostgres"])
    assert {"url", "existingSecret", "key"} <= set(values["externalRedis"])
    s3 = values["externalS3"]
    assert {"endpoint", "bucket", "region", "existingSecret"} <= set(s3)
    # no static S3 credentials by default (IRSA / workload identity path)
    assert not s3["existingSecret"] and not s3["credentialsSecretRef"]["name"]
    env = _template("_helpers.tpl")
    assert "externalPostgres.existingSecret" in env and "externalRedis.existingSecret" in env


def test_secrets_options(values):
    assert values["secrets"]["existingSecret"] == ""
    assert {"jwt", "encryption"} <= set(values["secrets"]["keys"])
    assert values["externalSecrets"]["enabled"] is False
    es = _template("externalsecret.yaml")
    assert "external-secrets.io/v1beta1" in es and "kind: ExternalSecret" in es
    # original per-key refs still work
    assert "jwtSecretRef" in values["api"] and "encryptionKeyRef" in values["api"]


def test_service_account_supports_cloud_identity_annotations(values):
    assert "annotations" in values["serviceAccount"]
    assert "serviceAccount.annotations" in _template("serviceaccount.yaml")


# ----------------------------------------------------------------- network policy


def test_network_policy_is_opt_in_and_covers_core_flows(values):
    assert values["networkPolicy"]["enabled"] is False
    text = _template("networkpolicy.yaml")
    assert "kind: NetworkPolicy" in text
    assert "default-deny-ingress" in text
    assert "allow-ingress-controller" in text
    assert "allow-web-to-api" in text
    assert "allow-server-to-" in text
    assert "port: 53" in text  # DNS
    assert "allowedCidrs" in text
    assert text.startswith("{{- if .Values.networkPolicy.enabled }}")


# ----------------------------------------------------------------- ingress + docs


def test_ingress_defaults_unchanged(values):
    ing = values["ingress"]
    assert ing["enabled"] is True and ing["className"] == "nginx"
    assert ing["annotations"]["cert-manager.io/cluster-issuer"] == "letsencrypt-prod"


def test_readme_is_no_longer_a_stub():
    readme = _read(CHART.parent / "README.md")
    assert "stub" not in readme.lower()
    for word in ("migration", "NetworkPolicy", "gpu.worker", "gpu.agents", "externalPostgres", "air-gapped"):
        assert word.lower() in readme.lower(), word
