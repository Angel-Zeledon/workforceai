"""Catalog sync: publish the workspace's models and lineage to an external data catalog.

Two connectors, both plain REST (egress-guarded, never followed through redirects):

* **Unity Catalog** (Databricks): each registered model becomes (or updates) a registered model
  ``<catalog>.<schema>.<name>`` with a description that says what it is, where it lives and which
  versions and aliases exist, and the aliases are pointed at the same version numbers when the
  catalog already has them. Model bytes are never uploaded.
* **Microsoft Purview**: Atlas entities for the data sources and models and one ``Process`` per
  training run (inputs, outputs and a column mapping), upserted by qualified name.

Both are optional, one-way (we publish, never read back) and only run when somebody asks (or a
schedule calls :func:`sync`). A failure of the catalog is recorded on the connection, never raised
into the registry.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.crypto import decrypt
from pycaret_server.db import RegisteredModel, RegisteredModelAlias, RegisteredModelVersion, Workspace
from pycaret_server.errors import ApiError
from pycaret_server.govern2 import net, openlineage
from pycaret_server.govern2.models import CatalogConnection

_log = logging.getLogger(__name__)

KINDS = ("unity_catalog", "purview")
MAX_MODELS = 200
_IDENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,254}$")
_UC_NAME = re.compile(r"[^a-z0-9_]+")


class CatalogError(RuntimeError):
    """A catalog refused or could not be reached (message is safe to show)."""


# ------------------------------------------------------------------ config


def clean_config(kind: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalise the non-secret settings of a connection."""
    from pycaret_server.security.destinations import require_public_destination

    def need(key: str) -> str:
        value = str(raw.get(key) or "").strip()
        if not value:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_config_missing",
                f"{key} is required", field=key,
            )
        return value

    if kind == "unity_catalog":
        host = need("host").rstrip("/")
        if urlsplit(host).scheme != "https":
            raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_config_invalid", "host must be an https URL", field="host")
        require_public_destination(host)
        catalog, schema = need("catalog"), need("schema")
        for k, v in (("catalog", catalog), ("schema", schema)):
            if not _IDENT.match(v):
                raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_config_invalid", f"{k} is not a valid name", field=k)
        return {"host": host, "catalog": catalog, "schema": schema}
    if kind == "purview":
        endpoint = need("endpoint").rstrip("/")
        if urlsplit(endpoint).scheme != "https":
            raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_config_invalid", "endpoint must be an https URL", field="endpoint")
        require_public_destination(endpoint)
        return {
            "endpoint": endpoint,
            "tenant_id": need("tenant_id"),
            "client_id": need("client_id"),
            "authority": str(raw.get("authority") or "https://login.microsoftonline.com").rstrip("/"),
        }
    raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_kind_unknown", "unknown catalog kind", kind=kind)


def _secret(conn: CatalogConnection) -> str:
    if not conn.secret_encrypted:
        raise CatalogError("the connection has no credential")
    return decrypt(conn.secret_encrypted)


# ------------------------------------------------------------------ Unity Catalog


def _uc_name(name: str) -> str:
    out = _UC_NAME.sub("_", name.lower()).strip("_")
    return out or "model"


def _uc_headers(conn: CatalogConnection) -> dict[str, str]:
    return {"Authorization": f"Bearer {_secret(conn)}", "Content-Type": "application/json"}


def _uc_check(resp: Any, what: str) -> None:
    if resp.status_code in (401, 403):
        raise CatalogError(f"{what}: the credential was refused (HTTP {resp.status_code})")
    if not resp.is_success:
        raise CatalogError(f"{what}: HTTP {resp.status_code}")


def _model_comment(db: Session, rm: RegisteredModel, ws: Workspace) -> tuple[str, dict[int, str]]:
    versions = db.scalars(
        select(RegisteredModelVersion).where(RegisteredModelVersion.registered_model_id == rm.id).order_by(RegisteredModelVersion.version)
    ).all()
    by_id = {v.id: v.version for v in versions}
    aliases = db.scalars(select(RegisteredModelAlias).where(RegisteredModelAlias.registered_model_id == rm.id)).all()
    alias_map = {a.alias: by_id[a.version_id] for a in aliases if a.version_id in by_id}
    lines = [(rm.description or "").strip() or f"Model {rm.name}", f"Registered in mymlflow workspace {ws.name} ({ws.id}).",
             "Versions: " + (", ".join(f"v{v.version} ({v.status})" for v in versions[-10:]) or "none")]
    if alias_map:
        lines.append("Aliases: " + ", ".join(f"@{a} -> v{n}" for a, n in sorted(alias_map.items())))
    return "\n".join(lines)[:4000], {n: a for a, n in alias_map.items()}


def sync_unity_catalog(db: Session, conn: CatalogConnection, ws: Workspace) -> dict[str, Any]:
    cfg = conn.config or {}
    host, catalog, schema = cfg["host"], cfg["catalog"], cfg["schema"]
    headers = _uc_headers(conn)
    models = db.scalars(select(RegisteredModel).where(RegisteredModel.workspace_id == ws.id).limit(MAX_MODELS)).all()
    created = updated = aliased = 0
    with net.client() as http:
        for rm in models:
            short = _uc_name(rm.name)
            full = f"{catalog}.{schema}.{short}"
            comment, alias_by_version = _model_comment(db, rm, ws)
            url = f"{host}/api/2.1/unity-catalog/models/{quote(full, safe='.')}"
            got = http.get(url, headers=headers)
            if got.status_code == 404:
                r = http.post(
                    f"{host}/api/2.1/unity-catalog/models",
                    headers=headers,
                    json={"name": short, "catalog_name": catalog, "schema_name": schema, "comment": comment},
                )
                _uc_check(r, f"create {full}")
                created += 1
            else:
                _uc_check(got, f"read {full}")
                r = http.patch(url, headers=headers, json={"comment": comment})
                _uc_check(r, f"update {full}")
                updated += 1
            if alias_by_version:
                existing: set[int] = set()
                if got.status_code != 404:
                    vr = http.get(f"{url}/versions", headers=headers)
                    if vr.is_success:
                        existing = {int(v["version"]) for v in (vr.json().get("model_versions") or []) if "version" in v}
                for number, alias in alias_by_version.items():
                    if number in existing:
                        r = http.put(f"{url}/aliases/{quote(alias, safe='')}", headers=headers, json={"version_num": number})
                        _uc_check(r, f"alias {alias} of {full}")
                        aliased += 1
    return {"models": len(models), "created": created, "updated": updated, "aliases": aliased}


# ------------------------------------------------------------------ Purview


def _purview_token(conn: CatalogConnection, http: Any) -> str:
    cfg = conn.config or {}
    r = http.post(
        f"{cfg['authority']}/{quote(cfg['tenant_id'], safe='')}/oauth2/v2.0/token",
        data={
            "grant_type": "client_credentials",
            "client_id": cfg["client_id"],
            "client_secret": _secret(conn),
            "scope": "https://purview.azure.net/.default",
        },
    )
    if not r.is_success:
        raise CatalogError(f"sign-in to Microsoft Entra failed (HTTP {r.status_code})")
    token = (r.json() or {}).get("access_token")
    if not token:
        raise CatalogError("sign-in to Microsoft Entra returned no token")
    return str(token)


def _qn(ws: Workspace, name: str) -> str:
    return f"{openlineage.namespace(ws)}/{name}"


def _ref(type_name: str, qualified: str) -> dict[str, Any]:
    return {"typeName": type_name, "uniqueAttributes": {"qualifiedName": qualified}}


def purview_entities(db: Session, ws: Workspace) -> list[dict[str, Any]]:
    """Atlas entities (datasets, models, one process per run) for the workspace."""
    entities: dict[str, dict[str, Any]] = {}
    models = db.scalars(select(RegisteredModel).where(RegisteredModel.workspace_id == ws.id).limit(MAX_MODELS)).all()
    for rm in models:
        qn = _qn(ws, f"models/{rm.name}")
        entities[qn] = {
            "typeName": "DataSet",
            "attributes": {"qualifiedName": qn, "name": rm.name, "description": rm.description or "Registered model",
                           "userDescription": f"mymlflow registered model in workspace {ws.name}"},
        }
        versions = db.scalars(
            select(RegisteredModelVersion).where(RegisteredModelVersion.registered_model_id == rm.id).order_by(RegisteredModelVersion.version.desc()).limit(20)
        ).all()
        for v in versions:
            ev = openlineage.version_event(db, ws, v)
            if ev is None or not ev["inputs"]:
                continue
            ins = ev["inputs"]
            for d in ins:
                dq = f"{d['namespace']}/{d['name']}"
                entities.setdefault(dq, {"typeName": "DataSet", "attributes": {"qualifiedName": dq, "name": d["name"], "description": "Data source"}})
            col_fields = ((ev["outputs"][0]["facets"].get("columnLineage") or {}).get("fields") or {}).get("prediction", {})
            mapping = [
                {
                    "DatasetMapping": {"Source": f"{ins[0]['namespace']}/{ins[0]['name']}", "Sink": qn},
                    "ColumnMapping": [{"Source": f["field"], "Sink": "prediction"} for f in col_fields.get("inputFields", [])],
                }
            ]
            pq = f"{ev['job']['namespace']}/{ev['job']['name']}/{ev['run']['runId']}"
            entities[pq] = {
                "typeName": "Process",
                "attributes": {
                    "qualifiedName": pq,
                    "name": f"{ev['job']['name']} ({v.version})",
                    "inputs": [_ref("DataSet", f"{d['namespace']}/{d['name']}") for d in ins],
                    "outputs": [_ref("DataSet", qn)],
                    "columnMapping": json.dumps(mapping),
                },
            }
    try:
        from pycaret_server.catalog.push import enrich_purview

        enrich_purview(db, ws, entities)
    except Exception:  # noqa: BLE001 - the catalog notes are an extra; the lineage still goes out
        _log.warning("catalog notes were not added to the Purview entities", exc_info=True)
    return list(entities.values())


def sync_purview(db: Session, conn: CatalogConnection, ws: Workspace) -> dict[str, Any]:
    cfg = conn.config or {}
    entities = purview_entities(db, ws)
    with net.client() as http:
        token = _purview_token(conn, http)
        sent = 0
        # Datasets first so the processes can reference them.
        ordered = sorted(entities, key=lambda e: 0 if e["typeName"] == "DataSet" else 1)
        for i in range(0, len(ordered), 50):
            batch = ordered[i : i + 50]
            r = http.post(
                f"{cfg['endpoint']}/catalog/api/atlas/v2/entity/bulk",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"entities": batch},
            )
            if r.status_code in (401, 403):
                raise CatalogError(f"Purview refused the credential (HTTP {r.status_code})")
            if not r.is_success:
                raise CatalogError(f"Purview: HTTP {r.status_code}")
            sent += len(batch)
    return {"entities": sent, "processes": sum(1 for e in entities if e["typeName"] == "Process")}


# ------------------------------------------------------------------ entry points


def check(conn: CatalogConnection) -> dict[str, Any]:
    """Prove the credential works without writing anything."""
    cfg = conn.config or {}
    with net.client() as http:
        if conn.kind == "unity_catalog":
            r = http.get(
                f"{cfg['host']}/api/2.1/unity-catalog/schemas/{quote(cfg['catalog'] + '.' + cfg['schema'], safe='.')}",
                headers=_uc_headers(conn),
            )
            _uc_check(r, "read schema")
            return {"ok": True}
        token = _purview_token(conn, http)
        r = http.get(f"{cfg['endpoint']}/catalog/api/atlas/v2/types/typedefs/headers", headers={"Authorization": f"Bearer {token}"})
        if not r.is_success:
            raise CatalogError(f"Purview: HTTP {r.status_code}")
    return {"ok": True}


def sync(db: Session, conn: CatalogConnection) -> dict[str, Any]:
    """Publish the workspace to the catalog; the outcome is stored on the connection."""
    ws = db.get(Workspace, conn.workspace_id)
    conn.last_sync_at = datetime.now(UTC)
    try:
        if ws is None:
            raise CatalogError("workspace not found")
        summary = sync_unity_catalog(db, conn, ws) if conn.kind == "unity_catalog" else sync_purview(db, conn, ws)
        conn.last_status, conn.last_error, conn.last_summary = "ok", None, summary
    except CatalogError as exc:
        conn.last_status, conn.last_error, conn.last_summary = "error", str(exc)[:500], None
    except Exception as exc:  # noqa: BLE001 - network and decoding failures
        _log.warning("catalog sync failed: %s", exc)
        conn.last_status, conn.last_error, conn.last_summary = "error", f"{type(exc).__name__}: {str(exc)[:300]}", None
    db.commit()
    return {"status": conn.last_status, "error": conn.last_error, "summary": conn.last_summary}
