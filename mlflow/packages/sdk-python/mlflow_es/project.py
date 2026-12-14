"""Project files: ``mymlflow.yaml`` (own format) and, for convenience, ``MLproject``-style files.

A project file says what to run, in which environment and on what compute, so that
``mymlflow run`` can package the folder and submit a training job. Own parser and schema.

``mymlflow.yaml``::

    name: churn
    project: <project id>              # optional, or --project
    command: python train.py --lr {lr} --epochs {epochs}
    parameters:
      lr: {type: float, default: 0.01}
      epochs: 5                        # a bare value is the default
    environment:
      pip: [scikit-learn, pandas]      # or requirements: reqs.txt | conda: env.yml | image: ref | name: existing
      python: "3.12"
    compute: {cpu: 4, memory_gb: 16, gpu: 1, gpu_type: A100, nodes: 1}
    inputs: [{name: train, dataset: <id>}]
    env: {SEED: "7"}
    exclude: [data/, "*.parquet"]
    register: churn-model
    entry_points:                      # optional extra named commands
      evaluate: {command: python evaluate.py, parameters: {split: {type: string, default: test}}}

``MLproject``-style files (``name``, ``conda_env`` / ``python_env`` / ``docker_env``,
``entry_points`` with ``parameters`` and ``command``) are read into the same structure.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mlflow_es import _miniyaml

PROJECT_FILES = ("mymlflow.yaml", "mymlflow.yml", "MLproject", "MLproject.yaml", "MLproject.yml")
PARAM_TYPES = ("string", "int", "float", "bool", "path", "uri")
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.\-]*)\}")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,127}$")
MAIN = "main"


class ProjectError(ValueError):
    """The project file is missing or invalid (the message names the field)."""


@dataclass
class Parameter:
    name: str
    type: str = "string"
    default: Any = None
    required: bool = False
    description: str = ""


@dataclass
class EntryPoint:
    name: str
    command: str
    parameters: dict[str, Parameter] = field(default_factory=dict)


@dataclass
class EnvSpec:
    """Either a reference to an existing environment (``name``) or an inline spec."""

    name: str | None = None
    version: int | None = None
    kind: str | None = None  # pip | conda | image
    spec: str | None = None
    python_version: str | None = None
    gpu: bool = False


@dataclass
class Project:
    name: str
    root: Path
    source_file: Path | None
    entry_points: dict[str, EntryPoint]
    environment: EnvSpec | None = None
    compute: dict[str, Any] = field(default_factory=dict)
    inputs: list[dict[str, str]] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    connections: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    register: str | None = None
    timeout_minutes: int | None = None
    retries: int | None = None
    workspace: str | None = None
    project: str | None = None
    format: str = "mymlflow"

    def entry_point(self, name: str | None = None) -> EntryPoint:
        key = name or MAIN
        if key not in self.entry_points:
            known = ", ".join(sorted(self.entry_points)) or "none"
            raise ProjectError(f"no entry point {key!r} (available: {known})")
        return self.entry_points[key]


# ------------------------------------------------------------------ loading


def find_project_file(path: str | Path) -> Path | None:
    p = Path(path)
    if p.is_file():
        return p
    for name in PROJECT_FILES:
        if (p / name).is_file():
            return p / name
    return None


def load_project(path: str | Path = ".", *, file: str | Path | None = None) -> Project:
    """Load the project in folder ``path`` (or the file ``file``)."""
    if file is not None:
        f = Path(file)
        if not f.is_file():
            f = Path(path) / f
        if not f.is_file():
            raise ProjectError(f"project file not found: {file}")
    else:
        found = find_project_file(path)
        if found is None:
            raise ProjectError(f"no mymlflow.yaml or MLproject file in {Path(path).resolve()}")
        f = found
    try:
        data = _miniyaml.loads(f.read_text(encoding="utf-8"))
    except _miniyaml.YamlError as exc:
        raise ProjectError(f"{f.name}: {exc}") from exc
    except OSError as exc:
        raise ProjectError(f"cannot read {f}: {exc}") from exc
    return parse_project(data, root=f.parent, source_file=f)


def parse_project(data: Any, *, root: Path, source_file: Path | None = None) -> Project:
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ProjectError("the project file must be a mapping of settings")
    ml_style = source_file is not None and source_file.name.startswith("MLproject")
    if ml_style:
        return _from_mlproject(data, root, source_file)
    return _from_native(data, root, source_file)


def _str(data: dict[str, Any], key: str, where: str = "") -> str | None:
    v = data.get(key)
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        raise ProjectError(f"{where}{key} must be a text value")
    return str(v)


def _int(data: dict[str, Any], key: str, lo: int, hi: int, where: str = "") -> int | None:
    v = data.get(key)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ProjectError(f"{where}{key} must be a whole number from {lo} to {hi}")
    return v


def _params(raw: Any, where: str) -> dict[str, Parameter]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ProjectError(f"{where}parameters must be a mapping")
    out: dict[str, Parameter] = {}
    for name, spec in raw.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.\-]*", str(name)):
            raise ProjectError(f"{where}parameter name {name!r} is not valid")
        if isinstance(spec, dict):
            unknown = set(spec) - {"type", "default", "description"}
            if unknown:
                raise ProjectError(f"{where}parameter {name}: unknown keys {sorted(unknown)}")
            typ = str(spec.get("type") or "string")
            if typ not in PARAM_TYPES:
                raise ProjectError(f"{where}parameter {name}: type must be one of {', '.join(PARAM_TYPES)}")
            p = Parameter(str(name), typ, spec.get("default"), "default" not in spec, str(spec.get("description") or ""))
            if "default" in spec and spec["default"] is not None:
                p.default = convert(p, spec["default"])
        else:
            typ = "bool" if isinstance(spec, bool) else "int" if isinstance(spec, int) else (
                "float" if isinstance(spec, float) else "string")
            p = Parameter(str(name), typ, spec, spec is None)
        out[str(name)] = p
    return out


def _entry_points(raw: Any) -> dict[str, EntryPoint]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ProjectError("entry_points must be a mapping")
    out: dict[str, EntryPoint] = {}
    for name, spec in raw.items():
        where = f"entry_points.{name}."
        if isinstance(spec, str):
            spec = {"command": spec}
        if not isinstance(spec, dict) or not isinstance(spec.get("command"), str) or not spec["command"].strip():
            raise ProjectError(f"{where}command is required")
        out[str(name)] = EntryPoint(str(name), spec["command"].strip(), _params(spec.get("parameters"), where))
    return out


def _from_native(data: dict[str, Any], root: Path, source_file: Path | None) -> Project:
    known = {"name", "project", "workspace", "command", "parameters", "environment", "compute", "inputs", "env",
             "connections", "exclude", "register", "timeout_minutes", "retries", "entry_points"}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ProjectError(f"unknown setting(s): {', '.join(map(str, unknown))}")
    name = _str(data, "name") or root.resolve().name or "project"
    if not _NAME.match(name):
        raise ProjectError("name may use letters, digits, spaces, dot, dash and underscore (max 128)")
    eps = _entry_points(data.get("entry_points"))
    cmd = _str(data, "command")
    if cmd:
        eps[MAIN] = EntryPoint(MAIN, cmd.strip(), _params(data.get("parameters"), ""))
    elif data.get("parameters"):
        raise ProjectError("parameters need a command")
    if not eps:
        raise ProjectError("command is required (or entry_points with a main entry)")
    proj = _common(data, root, source_file, name, eps)
    proj.environment = _environment(data.get("environment"))
    return proj


def _common(data: dict[str, Any], root: Path, source_file: Path | None, name: str,
            eps: dict[str, EntryPoint]) -> Project:
    compute = data.get("compute") or {}
    if not isinstance(compute, dict):
        raise ProjectError("compute must be a mapping")
    bad = set(compute) - {"cpu", "memory_gb", "gpu", "gpu_type", "agents", "nodes", "processes_per_node", "launcher"}
    if bad:
        raise ProjectError(f"compute: unknown keys {sorted(map(str, bad))}")
    if compute.get("launcher") not in (None, "torchrun", "none"):
        raise ProjectError("compute.launcher must be torchrun or none")
    inputs = data.get("inputs") or []
    if not isinstance(inputs, list):
        raise ProjectError("inputs must be a list")
    norm_inputs: list[dict[str, str]] = []
    for i, it in enumerate(inputs):
        if not isinstance(it, dict) or not it.get("name") or not (it.get("dataset") or it.get("data_source")):
            raise ProjectError(f"inputs[{i}] needs a name and a dataset or data_source id")
        norm_inputs.append({"name": str(it["name"]), "kind": "dataset" if it.get("dataset") else "data_source",
                            "id": str(it.get("dataset") or it.get("data_source"))})
    env = data.get("env") or {}
    if not isinstance(env, dict):
        raise ProjectError("env must be a mapping")
    conns = data.get("connections") or []
    excl = data.get("exclude") or []
    if not isinstance(conns, list) or not isinstance(excl, list):
        raise ProjectError("connections and exclude must be lists")
    return Project(
        name=name, root=root, source_file=source_file, entry_points=eps, compute=dict(compute), inputs=norm_inputs,
        env={str(k): str(v) for k, v in env.items()}, connections=[str(c) for c in conns],
        exclude=[str(e) for e in excl], register=_str(data, "register"),
        timeout_minutes=_int(data, "timeout_minutes", 1, 10080), retries=_int(data, "retries", 0, 5),
        workspace=_str(data, "workspace"), project=_str(data, "project"),
    )


def _environment(raw: Any) -> EnvSpec | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return EnvSpec(name=raw)
    if not isinstance(raw, dict):
        raise ProjectError("environment must be a name or a mapping")
    bad = set(raw) - {"name", "version", "pip", "requirements", "conda", "image", "python", "gpu"}
    if bad:
        raise ProjectError(f"environment: unknown keys {sorted(map(str, bad))}")
    kinds = [k for k in ("pip", "requirements", "conda", "image") if raw.get(k) is not None]
    if len(kinds) > 1:
        raise ProjectError(f"environment: give only one of pip, requirements, conda, image (got {', '.join(kinds)})")
    env = EnvSpec(name=_str(raw, "name"), python_version=_str(raw, "python"), gpu=bool(raw.get("gpu", False)))
    if raw.get("version") is not None:
        env.version = _int(raw, "version", 1, 10**6, "environment.")
    if kinds:
        k = kinds[0]
        v = raw[k]
        if k == "pip":
            if not isinstance(v, list) or not all(isinstance(x, (str, int, float)) for x in v):
                raise ProjectError("environment.pip must be a list of requirement lines")
            env.kind, env.spec = "pip", "\n".join(str(x) for x in v)
        elif k == "requirements":
            env.kind, env.spec = "pip", f"@file:{v}"
        elif k == "conda":
            env.kind, env.spec = "conda", f"@file:{v}"
        else:
            env.kind, env.spec = "image", str(v).strip()
    return env


def _from_mlproject(data: dict[str, Any], root: Path, source_file: Path | None) -> Project:
    name = _str(data, "name") or root.resolve().name or "project"
    if not _NAME.match(name):
        name = re.sub(r"[^A-Za-z0-9 _.\-]", "-", name).strip("-") or "project"
    eps = _entry_points(data.get("entry_points"))
    if not eps:
        raise ProjectError("entry_points is required in an MLproject file")
    proj = _common({}, root, source_file, name, eps)
    proj.format = "mlproject"
    if data.get("conda_env"):
        proj.environment = EnvSpec(kind="conda", spec=f"@file:{data['conda_env']}")
    elif data.get("python_env"):
        proj.environment = EnvSpec(kind="pip", spec=f"@pyenv:{data['python_env']}")
    elif data.get("docker_env"):
        d = data["docker_env"]
        image = d.get("image") if isinstance(d, dict) else None
        if not image:
            raise ProjectError("docker_env needs an image")
        proj.environment = EnvSpec(kind="image", spec=str(image).strip())
    return proj


def resolve_env_spec(project: Project, env: EnvSpec) -> EnvSpec:
    """Replace ``@file:`` / ``@pyenv:`` markers by the text of the file they name."""
    if not env.spec or not env.spec.startswith("@"):
        return env
    marker, _, rel = env.spec.partition(":")
    path = (project.root / rel).resolve()
    if project.root.resolve() not in path.parents and path != project.root.resolve():
        raise ProjectError(f"{rel} is outside the project folder")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProjectError(f"cannot read {rel}: {exc}") from exc
    if marker == "@pyenv":
        try:
            doc = _miniyaml.loads(text) or {}
        except _miniyaml.YamlError as exc:
            raise ProjectError(f"{rel}: {exc}") from exc
        deps = [str(d) for d in (doc.get("dependencies") or []) if isinstance(d, (str, int, float))]
        return EnvSpec(name=env.name, kind="pip", spec="\n".join(deps),
                       python_version=str(doc["python"]) if doc.get("python") else env.python_version, gpu=env.gpu)
    return EnvSpec(name=env.name, version=env.version, kind=env.kind, spec=text, python_version=env.python_version,
                   gpu=env.gpu)


# --------------------------------------------------------------- parameters


def convert(p: Parameter, value: Any) -> Any:
    """``value`` as the parameter's type (strings from the command line are parsed)."""
    try:
        if p.type == "int":
            if isinstance(value, bool):
                raise ValueError
            return int(value)
        if p.type == "float":
            if isinstance(value, bool):
                raise ValueError
            return float(value)
        if p.type == "bool":
            if isinstance(value, bool):
                return value
            s = str(value).strip().lower()
            if s in ("true", "1", "yes"):
                return True
            if s in ("false", "0", "no"):
                return False
            raise ValueError
    except (TypeError, ValueError):
        raise ProjectError(f"parameter {p.name} must be {p.type}, got {value!r}") from None
    return str(value)


def bind_parameters(entry: EntryPoint, given: dict[str, Any]) -> dict[str, Any]:
    """Defaults + overrides, typed; unknown names and missing required values are errors."""
    unknown = sorted(set(given) - set(entry.parameters))
    if unknown:
        known = ", ".join(sorted(entry.parameters)) or "none"
        raise ProjectError(f"unknown parameter(s) {', '.join(unknown)} (declared: {known})")
    out: dict[str, Any] = {}
    for name, p in entry.parameters.items():
        if name in given:
            out[name] = convert(p, given[name])
        elif p.default is not None:
            out[name] = p.default
        elif p.required:
            raise ProjectError(f"parameter {name} has no default; pass -P {name}=VALUE")
    return out


def render_command(entry: EntryPoint, values: dict[str, Any]) -> str:
    """The command with ``{name}`` placeholders replaced by shell-quoted values."""

    def sub(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in values:
            raise ProjectError(f"the command uses {{{key}}}, which is not a declared parameter")
        v = values[key]
        return "true" if v is True else "false" if v is False else shlex.quote(str(v))

    return _PLACEHOLDER.sub(sub, entry.command)


STARTER = """\
# mymlflow project file. Run it with:  mymlflow run
name: {name}
command: python train.py --lr {{lr}} --epochs {{epochs}}
parameters:
  lr: {{type: float, default: 0.01}}
  epochs: 5
environment:
  pip: [scikit-learn, pandas]
  python: "3.12"
compute: {{cpu: 2, memory_gb: 4}}
# register: my-model        # a package written to $MLFLOW_OUTPUT_DIR becomes a registry version
# exclude: [data/, "*.parquet"]
"""
