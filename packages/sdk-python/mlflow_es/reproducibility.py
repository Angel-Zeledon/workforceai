"""Reproducibility and cost management: ``client.repro`` and ``client.costs``.

``client.repro`` reads what a run was trained on (data hash, code commit, environment, seeds),
downloads its environment as a lock file, runs it again and compares the metrics, and logs the
same provenance for a run of your own code. ``client.costs`` reads cost by period, run and
deployment, and manages unit prices and budgets (admin).

Results are plain dicts as the API returns them (the fields are documented in the REST
reference), so new fields appear without an SDK update.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import date, datetime
from importlib import metadata
from typing import Any

from mlflow_es.resources import _poll, _Resource

#: ``requirements`` (pip), ``conda`` (environment.yml) or ``json``.
ENVIRONMENT_FORMATS = ("requirements", "conda", "json")
_DONE = ("reproduced", "diverged", "failed", "cancelled")


def _iso(value: str | date | datetime | None) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) else value.isoformat()


def _git(args: list[str], cwd: str | None) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def file_sha256(path: str | os.PathLike[str]) -> str:
    """sha256 of a file, read in chunks (the ``data_hash`` the platform records for uploads)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def capture_provenance(*, cwd: str | None = None, data_path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """What this process runs with: git commit and dirty flag, Python, installed packages, data hash."""
    commit = _git(["rev-parse", "HEAD"], cwd)
    status = _git(["status", "--porcelain"], cwd) if commit else None
    packages = sorted(
        f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions() if d.metadata["Name"]
    )
    body: dict[str, Any] = {
        "python_version": ".".join(str(p) for p in sys.version_info[:3]),
        "platform": sys.platform,
        "packages": packages,
    }
    if commit:
        body["git_commit"] = commit
        body["git_dirty"] = bool(status)
        remote = _git(["config", "--get", "remote.origin.url"], cwd)
        if remote:
            body["git_repo"] = remote
    if data_path is not None:
        body["data_hash"] = file_sha256(data_path)
    return body


class Repro(_Resource):
    """Provenance of runs, environment lock files and reproductions."""

    def get(self, run_id: str) -> dict[str, Any]:
        """Immutable provenance of a run and its trials, with determinism warnings."""
        return self._http.json("GET", f"/runs/{run_id}/repro")

    def log(self, run_id: str, **provenance: Any) -> dict[str, Any]:
        """Log provenance for a run of your own code (written once; a second call is a 409).

        Keyword arguments: ``git_commit``, ``git_dirty``, ``git_repo``, ``data_hash`` (sha256),
        ``data_ref``, ``packages`` (``name==version`` lines), ``python_version``, ``platform``,
        ``image_digest``, ``seeds``, ``hardware``.
        """
        return self._http.json("POST", f"/runs/{run_id}/repro", json=provenance)

    def log_current(
        self,
        run_id: str,
        *,
        cwd: str | None = None,
        data_path: str | os.PathLike[str] | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        """Capture the git commit, installed packages and (optionally) the data hash here and log them."""
        return self.log(run_id, **{**capture_provenance(cwd=cwd, data_path=data_path), **extra})

    def environment(self, run_id: str, *, format: str = "requirements", trial_id: str | None = None) -> str:
        """The environment the run trained in: ``requirements`` (pip), ``conda`` or ``json`` text."""
        if format not in ENVIRONMENT_FORMATS:
            raise ValueError(f"format must be one of {', '.join(ENVIRONMENT_FORMATS)}")
        params: dict[str, Any] = {"format": format}
        if trial_id:
            params["trial_id"] = trial_id
        return self._http.request("GET", f"/runs/{run_id}/environment", params=params).text

    def reproduce(
        self,
        run_id: str,
        *,
        rtol: float | None = None,
        atol: float | None = None,
        allow_data_change: bool = False,
    ) -> dict[str, Any]:
        """Run it again with the same inputs. Returns the reproduction (``status`` ``running``)."""
        body: dict[str, Any] = {"allow_data_change": allow_data_change}
        if rtol is not None:
            body["rtol"] = rtol
        if atol is not None:
            body["atol"] = atol
        return self._http.json("POST", f"/runs/{run_id}/reproduce", json=body)

    def reproductions(self, run_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"/runs/{run_id}/reproductions") or [])

    def reproduction(self, reproduction_id: str) -> dict[str, Any]:
        """One reproduction; its comparison report is present once the repeated run ended."""
        return self._http.json("GET", f"/reproductions/{reproduction_id}")

    def wait(
        self,
        reproduction_id: str,
        *,
        timeout: float = 3600.0,
        poll_interval: float = 2.0,
        max_poll_interval: float = 30.0,
        backoff: float = 1.5,
        on_poll: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Poll until it is ``reproduced``, ``diverged``, ``failed`` or ``cancelled``.

        ``diverged`` is an answer, not an error: read ``report["explanations"]`` for the likely causes.
        Raises :class:`~mlflow_es.errors.WaitTimeoutError` after ``timeout`` seconds.
        """
        out = _poll(
            lambda: self.reproduction(reproduction_id),
            lambda r: r.get("status") in _DONE,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=backoff,
            sleep=self._http.sleep,
            what=f"reproduction {reproduction_id}",
            on_poll=on_poll,
        )
        return out


class Costs(_Resource):
    """Cost of your own compute: usage, prices, budgets, idle resources."""

    def summary(
        self,
        workspace_id: str,
        *,
        start: str | date | datetime | None = None,
        end: str | date | datetime | None = None,
        group_by: str = "kind",
        **filters: Any,
    ) -> dict[str, Any]:
        """Cost over a period grouped by ``kind``, ``project``, ``experiment``, ``user``, ``target``, ``day`` or ``month``.

        ``filters``: ``project_id``, ``experiment_id``, ``user_id``, ``kind``.
        """
        params = {"group_by": group_by, "start": _iso(start), "end": _iso(end), **filters}
        return self._http.json(
            "GET",
            f"/workspaces/{workspace_id}/costs/summary",
            params={k: v for k, v in params.items() if v is not None},
        )

    def export_csv(
        self,
        workspace_id: str,
        *,
        start: str | date | datetime | None = None,
        end: str | date | datetime | None = None,
        **filters: Any,
    ) -> str:
        """One CSV row per usage slice."""
        params = {"start": _iso(start), "end": _iso(end), **filters}
        return self._http.request(
            "GET",
            f"/workspaces/{workspace_id}/costs/export.csv",
            params={k: v for k, v in params.items() if v is not None},
        ).text

    def run(self, run_id: str) -> dict[str, Any]:
        """What a run cost, one line per trial."""
        return self._http.json("GET", f"/runs/{run_id}/cost")

    def deployment(self, deployment_id: str) -> dict[str, Any]:
        """What a deployment costs to serve: this month, last 30 days, per day."""
        return self._http.json("GET", f"/deployments/{deployment_id}/cost")

    def idle(self, workspace_id: str, **params: Any) -> dict[str, Any]:
        """Deployments without traffic and idle notebooks (admin). ``deployment_days``, ``notebook_hours``."""
        return self._http.json("GET", f"/workspaces/{workspace_id}/costs/idle", params=params or None)

    def prices(self, workspace_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/workspaces/{workspace_id}/costs/prices")

    def set_price(
        self,
        workspace_id: str,
        target: str,
        *,
        cpu_hour: float = 0.0,
        gpu_hour: float = 0.0,
        mem_gb_hour: float = 0.0,
        currency: str = "USD",
        **extra: Any,
    ) -> dict[str, Any]:
        """Set the unit prices of ``default``, ``server``, ``agent``, ``agent:<id>``, ``notebook`` or ``deployment`` (admin)."""
        body = {
            "cpu_hour": cpu_hour, "gpu_hour": gpu_hour, "mem_gb_hour": mem_gb_hour,
            "currency": currency, **extra,
        }
        return self._http.json("PUT", f"/workspaces/{workspace_id}/costs/prices/{target}", json=body)

    def delete_price(self, workspace_id: str, target: str) -> None:
        self._http.json("DELETE", f"/workspaces/{workspace_id}/costs/prices/{target}")

    def budgets(self, workspace_id: str) -> list[dict[str, Any]]:
        """Budgets with this month's spending and state (``ok`` / ``warn`` / ``exceeded``) (admin)."""
        return list(self._http.json("GET", f"/workspaces/{workspace_id}/costs/budgets") or [])

    def create_budget(
        self,
        workspace_id: str,
        name: str,
        amount: float,
        *,
        scope_kind: str = "workspace",
        scope_id: str | None = None,
        warn_pct: int = 80,
        block_new_jobs: bool = False,
        include_llm: bool = True,
        currency: str = "USD",
    ) -> dict[str, Any]:
        """A monthly budget on the workspace, a project, an experiment or a user (admin)."""
        body: dict[str, Any] = {
            "name": name, "amount": amount, "scope_kind": scope_kind, "warn_pct": warn_pct,
            "block_new_jobs": block_new_jobs, "include_llm": include_llm, "currency": currency,
        }
        if scope_id:
            body["scope_id"] = scope_id
        return self._http.json("POST", f"/workspaces/{workspace_id}/costs/budgets", json=body)

    def update_budget(self, budget_id: str, **changes: Any) -> dict[str, Any]:
        """Change ``name``, ``amount``, ``warn_pct``, ``block_new_jobs``, ``include_llm`` or ``enabled``."""
        return self._http.json("PATCH", f"/costs/budgets/{budget_id}", json=changes)

    def delete_budget(self, budget_id: str) -> None:
        self._http.json("DELETE", f"/costs/budgets/{budget_id}")

    def alerts(self, workspace_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        return list(
            self._http.json("GET", f"/workspaces/{workspace_id}/costs/alerts", params={"limit": limit}) or []
        )


__all__ = ["Costs", "Repro", "capture_provenance", "file_sha256"]
