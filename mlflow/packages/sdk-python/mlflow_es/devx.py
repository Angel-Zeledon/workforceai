"""Code-first workflow: package a folder or git ref, pick environment and compute, submit, stream logs.

This is the engine behind ``mymlflow run`` / ``submit`` / ``logs``; it can also be used
from Python::

    from mlflow_es import Client
    from mlflow_es.devx import RunOptions, load_and_submit

    job = load_and_submit(Client(), ".", RunOptions(params={"lr": 0.1}))
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from mlflow_es import _pack
from mlflow_es.project import (
    EnvSpec,
    Project,
    ProjectError,
    bind_parameters,
    load_project,
    render_command,
    resolve_env_spec,
)
from mlflow_es.resources import MAX_CODE_BYTES, MAX_CODE_FILES


@dataclass
class RunOptions:
    """What the command line (or a script) may override on top of the project file."""

    workspace: str | None = None
    project: str | None = None
    entry_point: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    env: str | None = None  # "name" or "name:version" of an existing environment
    git_ref: str | None = None  # package this ref of the local repository instead of the folder
    repository_id: str | None = None  # a linked repository the server clones (needs ref)
    ref: str | None = None
    subdir: str | None = None
    gpus: int | None = None
    cpus: int | None = None
    memory_gb: float | None = None
    agents: list[str] = field(default_factory=list)
    nodes: int | None = None
    name: str | None = None
    timeout_minutes: int | None = None
    register: str | None = None
    exclude: list[str] = field(default_factory=list)
    extra_env: dict[str, str] = field(default_factory=dict)
    retries: int | None = None
    include_secrets_files: bool = False  # upload .env files and private keys too (warned about)


@dataclass
class Plan:
    """The job the options resolve to without talking to the server."""

    project: Project
    name: str
    command: str
    hyperparameters: dict[str, Any]
    env: dict[str, str]
    resources: dict[str, Any]
    distribution: dict[str, Any]
    source_kind: str  # folder | git-ref | repository
    git: dict[str, Any]
    options: RunOptions


def plan(project: Project, opts: RunOptions) -> Plan:
    entry = project.entry_point(opts.entry_point)
    values = bind_parameters(entry, opts.params)
    command = render_command(entry, values)
    compute = dict(project.compute)
    gpus = opts.gpus if opts.gpus is not None else compute.get("gpu")
    nodes = opts.nodes if opts.nodes is not None else compute.get("nodes")
    resources: dict[str, Any] = {}
    for key, val in (("cpu", opts.cpus if opts.cpus is not None else compute.get("cpu")),
                     ("memory_gb", opts.memory_gb if opts.memory_gb is not None else compute.get("memory_gb")),
                     ("gpu_count", gpus), ("gpu_type", compute.get("gpu_type"))):
        if val is not None:
            resources[key] = val
    distribution: dict[str, Any] = {"kind": "none"}
    if (nodes and int(nodes) > 1) or compute.get("launcher") == "torchrun":
        distribution = {"kind": "torchrun", "nodes": int(nodes or 1)}
        if compute.get("processes_per_node"):
            distribution["processes_per_node"] = int(compute["processes_per_node"])
    git = _pack.git_info(project.root)
    env = dict(project.env)
    env.update(opts.extra_env)
    if git.get("commit"):
        env.setdefault("GIT_COMMIT", str(git["commit"]))
        env.setdefault("GIT_DIRTY", "true" if git.get("dirty") else "false")
        if git.get("branch"):
            env.setdefault("GIT_BRANCH", str(git["branch"]))
    name = opts.name or (project.name if entry.name == "main" else f"{project.name}-{entry.name}")
    if opts.repository_id:
        kind = "repository"
        if not opts.ref:
            raise ProjectError("--repository needs --ref (a branch, tag or commit)")
    elif opts.git_ref:
        kind = "git-ref"
    else:
        kind = "folder"
    return Plan(project, name[:128], command, values, env, resources, distribution, kind, git, opts)


# ------------------------------------------------------------------ resolution


def workspace_id(client: Any, opts: RunOptions, project: Project) -> str:
    ws = opts.workspace or project.workspace or getattr(client, "workspace_id", None)
    if not ws:
        raise ProjectError("no workspace: pass --workspace, set MLFLOW_ES_WORKSPACE_ID or add workspace: to the file")
    return str(ws)


def resolve_project_id(client: Any, ws: str, ref: str | None) -> str:
    projects = client.projects.list(ws)
    if ref:
        for p in projects:
            if p.id == ref:
                return p.id
        hits = [p for p in projects if (p.name or "").lower() == ref.lower()]
        if len(hits) == 1:
            return hits[0].id
        if len(hits) > 1:
            raise ProjectError(f"several projects are called {ref!r}; use the id")
        raise ProjectError(f"project {ref!r} not found in this workspace")
    if len(projects) == 1:
        return projects[0].id
    names = ", ".join(f"{p.name} ({p.id})" for p in projects[:8]) or "none"
    raise ProjectError(f"pick a project with --project or project: in the file. Available: {names}")


def resolve_environment(client: Any, ws: str, pl: Plan) -> tuple[str | None, str]:
    """``(environment id | None, description)``."""
    project, opts = pl.project, pl.options
    ref = opts.env
    if ref:
        name, _, ver = ref.partition(":")
        return _find_env(client, ws, name, int(ver) if ver.isdigit() else None)
    env = project.environment
    if env is None:
        return None, "agent default interpreter"
    if env.kind is None:
        if not env.name:
            raise ProjectError("environment needs a name or one of pip, requirements, conda, image")
        return _find_env(client, ws, env.name, env.version)
    env = resolve_env_spec(project, env)
    name = env.name or f"{project.name}-env"
    created = client.training_environments.create(
        ws, name[:128], kind=str(env.kind), spec=str(env.spec or ""), python_version=env.python_version,
        gpu=bool(env.gpu or (pl.resources.get("gpu_count") or 0) > 0),
    )
    return created.id, f"{created.name} v{created.version}"


def _find_env(client: Any, ws: str, name: str, version: int | None) -> tuple[str, str]:
    rows = [e for e in client.training_environments.list(ws) if e.name == name]
    if version is not None:
        rows = [e for e in rows if int(e.version) == version]
    if not rows:
        raise ProjectError(f"environment {name!r}{f' v{version}' if version else ''} not found")
    best = max(rows, key=lambda e: int(e.version))
    return best.id, f"{best.name} v{best.version}"


# ------------------------------------------------------------------- submit


def describe(pl: Plan) -> list[str]:
    r = pl.resources
    lines = [
        f"job:        {pl.name}",
        f"command:    {pl.command}",
        f"source:     {pl.source_kind}" + (f" {pl.options.git_ref}" if pl.options.git_ref else ""),
        f"parameters: {pl.hyperparameters or '-'}",
        f"compute:    {', '.join(f'{k}={v}' for k, v in r.items()) or 'default'}"
        + (f", {pl.distribution['nodes']} nodes (torchrun)" if pl.distribution["kind"] == "torchrun" else ""),
    ]
    if pl.git.get("commit"):
        lines.append(f"git:        {str(pl.git['commit'])[:12]}{' (uncommitted changes)' if pl.git.get('dirty') else ''}")
    return lines


def upload(client: Any, ws: str, pl: Plan, say: Callable[[str], None]) -> dict[str, Any]:
    """Package and upload the code; returns the source part of the job body."""
    root = pl.project.root
    opts = pl.options
    if opts.repository_id:
        src: dict[str, Any] = {"kind": "git", "repository_id": opts.repository_id, "ref": opts.ref}
    else:
        packed: _pack.Packed
        if opts.git_ref:
            packed, commit = _pack.pack_git_ref(root, opts.git_ref, max_bytes=MAX_CODE_BYTES)
            say(f"packaged git ref {opts.git_ref} ({commit[:12]}), {packed.size_bytes // 1024} KB")
            pl.git = {**pl.git, "commit": commit, "dirty": False}
            pl.env["GIT_COMMIT"] = commit
            pl.env["GIT_DIRTY"] = "false"
        else:
            packed = _pack.pack_folder(
                root, exclude=[*pl.project.exclude, *opts.exclude], max_files=MAX_CODE_FILES,
                max_bytes=MAX_CODE_BYTES, include_secrets=opts.include_secrets_files,
            )
            say(f"packaged {packed.files} files, {packed.size_bytes // 1024} KB")
            if opts.include_secrets_files:
                found = _pack.secret_files(root)
                if found:
                    say("WARNING: uploading files that may hold credentials: " + ", ".join(found[:10])
                        + ". Anyone who can read this job's code can read them.")
            elif packed.secrets_skipped:
                say(f"left out {len(packed.secrets_skipped)} file(s) that may hold credentials "
                    f"({', '.join(packed.secrets_skipped[:5])}); use connections or --include-secrets-files")
        try:
            bundle = client.training_jobs.upload_code(ws, packed.path)
        finally:
            packed.cleanup()
        src = {"kind": "upload", "bundle_id": bundle["id"]}
    sub = opts.subdir
    if sub:
        src["subdir"] = sub
    return src


def submit(client: Any, pl: Plan, say: Callable[[str], None] = lambda _m: None) -> Any:
    """Upload the code and create the job; returns the SDK ``TrainingJob``."""
    ws = workspace_id(client, pl.options, pl.project)
    project_id = resolve_project_id(client, ws, pl.options.project or pl.project.project)
    source = upload(client, ws, pl, say)
    env_id, env_desc = resolve_environment(client, ws, pl)
    say(f"environment: {env_desc}")
    reg = pl.options.register or pl.project.register
    timeout = pl.options.timeout_minutes or pl.project.timeout_minutes
    retries = pl.options.retries if pl.options.retries is not None else pl.project.retries
    return client.training_jobs.create(
        ws,
        project_id=project_id,
        name=pl.name,
        command=pl.command,
        source=source,
        environment_id=env_id,
        inputs=pl.project.inputs or None,
        hyperparameters=pl.hyperparameters or None,
        env=pl.env or None,
        connection_ids=pl.project.connections or None,
        resources=pl.resources or None,
        distribution=pl.distribution if pl.distribution["kind"] != "none" else None,
        agent_ids=(pl.options.agents or pl.project.compute.get("agents") or None),
        max_retries=retries,
        timeout_minutes=timeout,
        register=reg,
    )


def load_and_submit(client: Any, path: str | Path = ".", opts: RunOptions | None = None, *,
                    file: str | Path | None = None) -> Any:
    opts = opts or RunOptions()
    return submit(client, plan(load_project(path, file=file), opts))


# --------------------------------------------------------------------- logs


def print_log_line(line: dict[str, Any], out: TextIO, err: TextIO, *, multi_node: bool) -> None:
    text = str(line.get("text", ""))
    stream = line.get("stream")
    prefix = f"[{line.get('node', 0)}] " if multi_node else ""
    if stream == "system":
        print(f"[platform] {text}", file=out)
    elif stream == "stderr":
        print(f"{prefix}{text}", file=err)
    else:
        print(f"{prefix}{text}", file=out)


def follow(client: Any, job: Any, out: TextIO, err: TextIO, *, poll: float = 2.0) -> Any:
    """Print the job's logs until it ends; returns the final job."""
    multi = (getattr(job, "distribution", None) or {}).get("nodes", 1) > 1
    for line in client.training_jobs.follow_logs(job.id, poll_interval=poll):
        print_log_line(line, out, err, multi_node=bool(multi))
    # Logs are complete once the job is terminal; be patient for the last status flip.
    for _ in range(30):
        final = client.training_jobs.get(job.id)
        if final.is_terminal:
            return final
        time.sleep(min(poll, 1.0))
    return client.training_jobs.get(job.id)


def summary(job: Any, base_url: str, ws: str | None) -> list[str]:
    lines = [f"job {job.id}: {job.status}"]
    if job.error:
        lines.append(f"error: {job.error}")
    if job.tracking_run_id:
        lines.append(f"tracking run: {job.tracking_run_id}")
    if job.package_id:
        ver = f" (registry version {job.registered_model_version})" if job.registered_model_version else ""
        lines.append(f"model package: {job.package_id}{ver}")
    image = getattr(job, "image", None)
    if isinstance(image, dict) and image.get("digest"):
        lines.append(f"image: {image['digest']}")
    if ws and getattr(job, "project_id", None):
        lines.append(f"open: {base_url}/workspaces/{ws}/projects/{job.project_id}/training-jobs/{job.id}")
    return lines


__all__ = [
    "EnvSpec", "Plan", "RunOptions", "describe", "follow", "load_and_submit", "plan", "submit", "summary",
]
