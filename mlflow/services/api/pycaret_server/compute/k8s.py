"""A small Kubernetes REST client (``httpx``), enough for the executor.

Why not the official ``kubernetes`` package: it is Apache-2.0 but brings about ten
transitive dependencies (google-auth, websocket-client, oauthlib, ...) for the dozen
calls the executor makes. This client speaks the plain REST API:

* credentials: **in-cluster** (the pod's service-account token and CA) or a
  **kubeconfig** text with a bearer token or a client certificate. ``exec`` and
  ``auth-provider`` plugins run programs on the API host and are refused;
* objects: Job, Pod, Service, Secret, PersistentVolumeClaim, NetworkPolicy, Deployment
  in one namespace; pod log tail; ``SelfSubjectAccessReview``; server version.

Every failure is a :class:`KubeError` carrying the HTTP status and the API's reason.
"""

from __future__ import annotations

import base64
import os
import ssl
import tempfile
from dataclasses import dataclass, field
from typing import Any

import yaml

SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"

#: kind -> (api prefix, plural). Namespaced objects only.
KINDS: dict[str, tuple[str, str]] = {
    "Job": ("/apis/batch/v1", "jobs"),
    "Pod": ("/api/v1", "pods"),
    "Service": ("/api/v1", "services"),
    "Secret": ("/api/v1", "secrets"),
    "PersistentVolumeClaim": ("/api/v1", "persistentvolumeclaims"),
    "NetworkPolicy": ("/apis/networking.k8s.io/v1", "networkpolicies"),
    "Deployment": ("/apis/apps/v1", "deployments"),
    "HorizontalPodAutoscaler": ("/apis/autoscaling/v2", "horizontalpodautoscalers"),
}


class KubeError(Exception):
    """A Kubernetes call failed: ``status`` (HTTP, 0 = unreachable) and ``reason``."""

    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message


@dataclass
class KubeConfig:
    """Where the cluster is and how to authenticate. Secrets live only in memory."""

    server: str
    namespace: str = "default"
    token: str | None = None
    ca_pem: str | None = None
    client_cert_pem: str | None = None
    client_key_pem: str | None = None
    insecure: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def ssl_context(self) -> ssl.SSLContext | bool:
        if self.insecure:
            return False
        ctx = ssl.create_default_context(cadata=self.ca_pem) if self.ca_pem else ssl.create_default_context()
        if self.client_cert_pem and self.client_key_pem:
            # ``load_cert_chain`` only reads files: write private temporary files, load, delete.
            with tempfile.TemporaryDirectory(prefix="mlfk8s-") as d:
                cert, key = os.path.join(d, "c.pem"), os.path.join(d, "k.pem")
                for path, text in ((cert, self.client_cert_pem), (key, self.client_key_pem)):
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="ascii") as fh:
                        fh.write(text)
                ctx.load_cert_chain(cert, key)
        return ctx


def _b64(value: str) -> str:
    try:
        return base64.b64decode(value, validate=False).decode("ascii")
    except Exception as exc:  # noqa: BLE001
        raise KubeError(0, "kubeconfig_invalid", "a certificate in the kubeconfig is not valid base64") from exc


def load_in_cluster(namespace: str | None = None, sa_dir: str = SA_DIR) -> KubeConfig:
    """The pod's own service account (``KUBERNETES_SERVICE_HOST`` + the mounted token and CA)."""
    host = os.environ.get("KUBERNETES_SERVICE_HOST")
    port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
    if not host:
        raise KubeError(0, "not_in_cluster", "this server does not run inside a Kubernetes cluster")
    try:
        with open(os.path.join(sa_dir, "token"), encoding="utf-8") as fh:
            token = fh.read().strip()
        with open(os.path.join(sa_dir, "ca.crt"), encoding="utf-8") as fh:
            ca = fh.read()
        ns = namespace
        if not ns:
            try:
                with open(os.path.join(sa_dir, "namespace"), encoding="utf-8") as fh:
                    ns = fh.read().strip()
            except OSError:
                ns = "default"
    except OSError as exc:
        raise KubeError(0, "not_in_cluster", "the service-account token is not mounted") from exc
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return KubeConfig(server=f"https://{host}:{port}", namespace=ns or "default", token=token, ca_pem=ca)


def parse_kubeconfig(text: str, *, context: str | None = None, namespace: str | None = None) -> KubeConfig:
    """A :class:`KubeConfig` from kubeconfig YAML. Only inline credentials are accepted."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise KubeError(0, "kubeconfig_invalid", "the kubeconfig is not valid YAML") from exc
    if not isinstance(doc, dict):
        raise KubeError(0, "kubeconfig_invalid", "the kubeconfig is not a YAML mapping")

    def by_name(key: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for item in doc.get(key) or []:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                out[item["name"]] = item
        return out

    contexts = by_name("contexts")
    name = context or doc.get("current-context")
    if not name and len(contexts) == 1:
        name = next(iter(contexts))
    ctx = (contexts.get(str(name)) or {}).get("context") if name else None
    if not isinstance(ctx, dict):
        raise KubeError(0, "kubeconfig_invalid", f"the kubeconfig has no context {name!r}")
    cluster = (by_name("clusters").get(str(ctx.get("cluster"))) or {}).get("cluster")
    user = (by_name("users").get(str(ctx.get("user"))) or {}).get("user") or {}
    if not isinstance(cluster, dict) or not cluster.get("server"):
        raise KubeError(0, "kubeconfig_invalid", "the kubeconfig context has no cluster server")
    if not isinstance(user, dict):
        raise KubeError(0, "kubeconfig_invalid", "the kubeconfig user is not valid")
    if user.get("exec") or user.get("auth-provider"):
        raise KubeError(
            0, "kubeconfig_plugin", "credential plugins (exec / auth-provider) are not supported; use a token"
        )
    for key in ("certificate-authority", "client-certificate", "client-key", "tokenFile"):
        if cluster.get(key) or user.get(key):
            raise KubeError(0, "kubeconfig_file_reference", "the kubeconfig must hold its certificates inline (*-data)")
    server = str(cluster["server"]).rstrip("/")
    if not server.startswith("https://") and not cluster.get("insecure-skip-tls-verify"):
        raise KubeError(0, "kubeconfig_invalid", "the cluster server must be https://")
    cfg = KubeConfig(
        server=server,
        namespace=namespace or str(ctx.get("namespace") or "default"),
        token=str(user["token"]) if user.get("token") else None,
        ca_pem=_b64(cluster["certificate-authority-data"]) if cluster.get("certificate-authority-data") else None,
        client_cert_pem=_b64(user["client-certificate-data"]) if user.get("client-certificate-data") else None,
        client_key_pem=_b64(user["client-key-data"]) if user.get("client-key-data") else None,
        insecure=bool(cluster.get("insecure-skip-tls-verify")),
    )
    if not cfg.token and not (cfg.client_cert_pem and cfg.client_key_pem):
        raise KubeError(0, "kubeconfig_no_credentials", "the kubeconfig user has no token or client certificate")
    return cfg


class KubeClient:
    """Namespaced object calls. ``transport`` is an ``httpx`` transport (tests use a mock)."""

    def __init__(self, cfg: KubeConfig, *, transport: Any = None, timeout: float = 20.0) -> None:
        import httpx

        self.cfg = cfg
        self.namespace = cfg.namespace
        headers = {"Accept": "application/json", "User-Agent": "mymlflow-executor"}
        if cfg.token:
            headers["Authorization"] = f"Bearer {cfg.token}"
        kw: dict[str, Any] = {"base_url": cfg.server, "headers": headers, "timeout": timeout}
        if transport is not None:
            kw["transport"] = transport
        else:
            kw["verify"] = cfg.ssl_context()
        self._http = httpx.Client(**kw)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> KubeClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---------------------------------------------------------------- plumbing

    def _path(self, kind: str, name: str | None = None) -> str:
        if kind not in KINDS:
            raise KubeError(0, "kind_unsupported", f"unsupported kind {kind}")
        prefix, plural = KINDS[kind]
        base = f"{prefix}/namespaces/{self.namespace}/{plural}"
        return f"{base}/{name}" if name else base

    def request(self, method: str, path: str, **kw: Any) -> Any:
        import httpx

        try:
            r = self._http.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise KubeError(0, "unreachable", f"cannot reach the cluster: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            reason, message = "error", r.text[:300]
            try:
                body = r.json()
                reason = str(body.get("reason") or reason)
                message = str(body.get("message") or message)[:300]
            except Exception:  # noqa: BLE001
                pass
            raise KubeError(r.status_code, reason, message)
        ctype = r.headers.get("content-type", "")
        return r.json() if "json" in ctype else r.text

    # ------------------------------------------------------------------- calls

    def version(self) -> dict[str, Any]:
        return self.request("GET", "/version")

    def create(self, obj: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", self._path(obj["kind"]), json=obj)

    def apply(self, obj: dict[str, Any]) -> dict[str, Any]:
        """Create, or replace when it exists (keeping its ``resourceVersion``)."""
        try:
            return self.create(obj)
        except KubeError as exc:
            if exc.status != 409:
                raise
        name = obj["metadata"]["name"]
        current = self.get(obj["kind"], name) or {}
        body = dict(obj)
        body["metadata"] = {**obj["metadata"], "resourceVersion": (current.get("metadata") or {}).get("resourceVersion")}
        return self.request("PUT", self._path(obj["kind"], name), json=body)

    def get(self, kind: str, name: str) -> dict[str, Any] | None:
        try:
            return self.request("GET", self._path(kind, name))
        except KubeError as exc:
            if exc.status == 404:
                return None
            raise

    def delete(self, kind: str, name: str) -> bool:
        """``True`` when deleted, ``False`` when it did not exist. Children go too (Background)."""
        try:
            self.request("DELETE", self._path(kind, name), params={"propagationPolicy": "Background"})
            return True
        except KubeError as exc:
            if exc.status == 404:
                return False
            raise

    def list(self, kind: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        params = {"labelSelector": label_selector} if label_selector else None
        body = self.request("GET", self._path(kind), params=params)
        return list((body or {}).get("items") or []) if isinstance(body, dict) else []

    def patch_merge(self, kind: str, name: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self.request(
            "PATCH", self._path(kind, name), json=patch,
            headers={"Content-Type": "application/merge-patch+json"},
        )

    def pod_log(self, name: str, *, tail: int = 200, container: str | None = None, previous: bool = False) -> str:
        params = {"tailLines": str(int(tail))}
        if container:
            params["container"] = container
        if previous:
            params["previous"] = "true"
        out = self.request("GET", self._path("Pod", name) + "/log", params=params)
        return out if isinstance(out, str) else ""

    def can(self, verb: str, resource: str, group: str = "") -> bool:
        """``SelfSubjectAccessReview``: may these credentials ``verb`` ``resource`` here?"""
        body = {
            "apiVersion": "authorization.k8s.io/v1",
            "kind": "SelfSubjectAccessReview",
            "spec": {"resourceAttributes": {
                "namespace": self.namespace, "verb": verb, "resource": resource, "group": group,
            }},
        }
        out = self.request("POST", "/apis/authorization.k8s.io/v1/selfsubjectaccessreviews", json=body)
        return bool(((out or {}).get("status") or {}).get("allowed"))


#: What the executor needs in its namespace: (verb, resource, group).
REQUIRED_PERMISSIONS: tuple[tuple[str, str, str], ...] = (
    ("create", "jobs", "batch"),
    ("delete", "jobs", "batch"),
    ("list", "pods", ""),
    ("create", "secrets", ""),
    ("delete", "secrets", ""),
    ("create", "services", ""),
    ("create", "persistentvolumeclaims", ""),
    ("create", "networkpolicies", "networking.k8s.io"),
    ("create", "deployments", "apps"),
)


class MemoryKube:
    """An in-memory stand-in with the same calls (tests, and ``PYCARET_K8S_FAKE=1`` demos).

    Pods of a created Job appear at once in phase ``Pending``; tests move them with
    :meth:`set_pod_phase` / :meth:`preempt`.
    """

    def __init__(self, namespace: str = "default") -> None:
        self.namespace = namespace
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}
        self.calls: list[tuple[str, str, str]] = []
        self.fail_create: KubeError | None = None
        #: ``(pod, container or "", previous) -> text`` returned by :meth:`pod_log` (tests, demos).
        self.logs: dict[tuple[str, str, bool], str] = {}

    def close(self) -> None:
        return None

    def __enter__(self) -> MemoryKube:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def version(self) -> dict[str, Any]:
        return {"gitVersion": "v1.30.0-memory"}

    def create(self, obj: dict[str, Any]) -> dict[str, Any]:
        if self.fail_create is not None:
            raise self.fail_create
        kind, name = obj["kind"], obj["metadata"]["name"]
        if (kind, name) in self.objects:
            raise KubeError(409, "AlreadyExists", f"{kind} {name} exists")
        self.calls.append(("create", kind, name))
        stored = {**obj, "metadata": {**obj["metadata"], "namespace": self.namespace, "resourceVersion": "1"}}
        self.objects[(kind, name)] = stored
        if kind == "Job":
            tmpl = ((obj.get("spec") or {}).get("template") or {})
            labels = {**((tmpl.get("metadata") or {}).get("labels") or {}), "job-name": name}
            pod = {
                "apiVersion": "v1", "kind": "Pod",
                "metadata": {"name": f"{name}-pod", "namespace": self.namespace, "labels": labels},
                "spec": tmpl.get("spec") or {},
                "status": {"phase": "Pending", "podIP": f"10.0.0.{len(self.objects) % 250 + 1}"},
            }
            self.objects[("Pod", pod["metadata"]["name"])] = pod
        return stored

    def apply(self, obj: dict[str, Any]) -> dict[str, Any]:
        key = (obj["kind"], obj["metadata"]["name"])
        if key in self.objects:
            self.calls.append(("replace", *key))
            self.objects[key] = {**obj, "metadata": {**obj["metadata"], "namespace": self.namespace}}
            return self.objects[key]
        return self.create(obj)

    def get(self, kind: str, name: str) -> dict[str, Any] | None:
        return self.objects.get((kind, name))

    def delete(self, kind: str, name: str) -> bool:
        self.calls.append(("delete", kind, name))
        found = self.objects.pop((kind, name), None) is not None
        if kind == "Job":
            for key in [k for k, v in self.objects.items()
                        if k[0] == "Pod" and ((v.get("metadata") or {}).get("labels") or {}).get("job-name") == name]:
                self.objects.pop(key, None)
        return found

    def list(self, kind: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        want: dict[str, str] = {}
        for part in (label_selector or "").split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                want[k.strip()] = v.strip()
        out = []
        for (k, _n), v in self.objects.items():
            labels = (v.get("metadata") or {}).get("labels") or {}
            if k == kind and all(labels.get(a) == b for a, b in want.items()):
                out.append(v)
        return out

    def patch_merge(self, kind: str, name: str, patch: dict[str, Any]) -> dict[str, Any]:
        obj = self.objects.get((kind, name))
        if obj is None:
            raise KubeError(404, "NotFound", "not found")
        for k, v in patch.items():
            obj[k] = {**(obj.get(k) or {}), **v} if isinstance(v, dict) else v
        return obj

    def pod_log(self, name: str, *, tail: int = 200, container: str | None = None, previous: bool = False) -> str:
        text = self.logs.get((name, container or "", previous)) or self.logs.get((name, "", previous)) or ""
        lines = text.splitlines()
        return "\n".join(lines[-int(tail):]) + ("\n" if lines else "")

    def can(self, verb: str, resource: str, group: str = "") -> bool:
        return True

    # ---------------------------------------------------------------- test helpers

    def pods_of(self, job_name: str) -> list[dict[str, Any]]:
        return [v for (k, _n), v in self.objects.items()
                if k == "Pod" and ((v.get("metadata") or {}).get("labels") or {}).get("job-name") == job_name]

    def set_pod_phase(self, job_name: str, phase: str, **status: Any) -> None:
        for pod in self.pods_of(job_name):
            pod["status"] = {**(pod.get("status") or {}), "phase": phase, **status}

    def preempt(self, job_name: str) -> None:
        self.set_pod_phase(
            job_name, "Failed", reason="Preempted",
            conditions=[{"type": "DisruptionTarget", "status": "True", "reason": "PreemptionByScheduler"}],
        )
