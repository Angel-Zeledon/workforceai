"""Pipelines as code: build a DAG definition in Python, or manage it from a shell.

The definition is the same JSON the web editor and the REST API use::

    from mlflow_es.pipelines import Pipeline, param, ref

    p = Pipeline("churn-weekly", params={"data_source_id": {"type": "string", "required": True},
                                         "min_auc": 0.8})
    load = p.step("load", "data_load", data_source_id=p.param("data_source_id"))
    train = p.step("train", "train", needs=[load], mode="automl", pipeline_spec_id="...",
                   retry={"max_attempts": 2}, timeout_seconds=3600)
    gate = p.step("gate", "evaluate", needs=[train], run_from="train", metric="AUC",
                  min=p.param("min_auc"))
    p.step("register", "register", needs=[gate], when=ref(gate, "passed"), **{"from": "train"})

Decorator style (the function receives the builder)::

    @pipeline(name="nightly", params={"threshold": 0.8})
    def nightly(p):
        load = p.step("load", "data_load", data_source_id="...")

        @python_step(p, repo_id="...", entrypoint="tests.run:main", needs=[load])
        def tests(): ...

    nightly.to_yaml()

Shell (``PYCARET_URL`` and ``PYCARET_TOKEN``, or the ``MLFLOW_ES_*`` variables)::

    python -m mlflow_es.pipelines validate pipeline.yaml
    python -m mlflow_es.pipelines apply pipeline.yaml --workspace WS
    python -m mlflow_es.pipelines run --name churn-weekly --workspace WS --param min_auc=0.85 --wait
    python -m mlflow_es.pipelines export PIPELINE_ID --format github-actions

``run --wait`` exits 1 when the run failed or was cancelled (and prints the failed
step), 2 when it did not finish within ``--timeout``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from mlflow_es.errors import MlflowEsError, PipelineRunFailedError, WaitTimeoutError

__all__ = [
    "Pipeline",
    "PipelineFactory",
    "Step",
    "main",
    "param",
    "pipeline",
    "python_step",
    "ref",
    "to_yaml",
]

#: Keyword arguments of ``Pipeline.step`` that are step fields, not step params.
_STEP_FIELDS = (
    "name",
    "needs",
    "when",
    "foreach",
    "max_parallel",
    "retry",
    "timeout_seconds",
    "cache",
    "on_failure",
)
_KEY_ORDER = ("id", "type", "name", "needs", "when", "foreach", "max_parallel", "retry",
              "timeout_seconds", "cache", "on_failure", "params")


def param(name: str) -> str:
    """Expression for a run parameter: ``{{ params.<name> }}``."""
    return "{{ params." + name + " }}"


def ref(step: Step | str, key: str | None = None) -> str:
    """Expression for a step output (or the whole output): ``{{ steps.<id>.output.<key> }}``."""
    sid = step.id if isinstance(step, Step) else str(step)
    tail = f".output.{key}" if key else ".output"
    return "{{ steps." + sid + tail + " }}"


class Step:
    """A step of a pipeline; usable wherever a step id is expected (``needs=[load]``)."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    @property
    def id(self) -> str:
        return str(self.data["id"])

    def ref(self, key: str | None = None) -> str:
        return ref(self, key)

    def __str__(self) -> str:
        return self.id

    def __repr__(self) -> str:
        return f"Step({self.id!r}, type={self.data.get('type')!r})"


def _param_def(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, bool):
        kind = "boolean"
    elif isinstance(value, (int, float)):
        kind = "number"
    elif isinstance(value, (list, tuple)):
        kind = "list"
    elif isinstance(value, Mapping):
        kind = "object"
    else:
        kind = "string"
    return {"type": kind, "default": list(value) if isinstance(value, tuple) else value}


class Pipeline:
    """Builder of a pipeline definition (``to_dict`` / ``to_yaml``)."""

    def __init__(
        self,
        name: str,
        *,
        description: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.description = description
        self.params: dict[str, dict[str, Any]] = {
            k: _param_def(v) for k, v in (params or {}).items()
        }
        self.steps: list[Step] = []

    def param(self, name: str) -> str:
        """Expression for run parameter ``name`` (must be declared in ``params``)."""
        if name not in self.params:
            raise KeyError(f"parameter {name!r} is not declared; declared: {sorted(self.params)}")
        return param(name)

    def step(
        self,
        id: str,  # noqa: A002 - the definition's field name
        type: str,  # noqa: A002
        *,
        params: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> Step:
        """Add a step. Keywords named like step fields (``needs``, ``when``, ``retry``,
        ``timeout_seconds``, ``cache``, ``foreach``, ``max_parallel``, ``on_failure``,
        ``name``) set those; every other keyword is a step parameter (``params=`` is
        merged in; use it for a parameter named like a field)."""
        if any(s.id == id for s in self.steps):
            raise ValueError(f"duplicate step id {id!r}")
        data: dict[str, Any] = {"id": id, "type": type}
        step_params: dict[str, Any] = dict(params or {})
        for key, value in kwargs.items():
            if key in _STEP_FIELDS:
                data[key] = value
            else:
                step_params[key] = value
        if "needs" in data:
            data["needs"] = [str(n) for n in data["needs"]]
        if step_params:
            data["params"] = step_params
        step = Step(data)
        self.steps.append(step)
        return step

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name}
        if self.description:
            out["description"] = self.description
        if self.params:
            out["params"] = {k: dict(v) for k, v in self.params.items()}
        out["steps"] = [_ordered(s.data) for s in self.steps]
        return out

    def to_yaml(self) -> str:
        return to_yaml(self.to_dict())

    def validate(self) -> None:
        """Cheap local checks (the server validates fully): known ``needs``, no cycles."""
        ids = {s.id for s in self.steps}
        deps = {s.id: list(s.data.get("needs", [])) for s in self.steps}
        for sid, needs in deps.items():
            missing = [n for n in needs if n not in ids]
            if missing:
                raise ValueError(f"step {sid!r} needs unknown step(s) {missing}")
        state: dict[str, int] = {}

        def visit(node: str) -> None:
            if state.get(node) == 2:
                return
            if state.get(node) == 1:
                raise ValueError(f"cycle through step {node!r}")
            state[node] = 1
            for n in deps[node]:
                visit(n)
            state[node] = 2

        for sid in deps:
            visit(sid)


def _ordered(step: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: step[k] for k in _KEY_ORDER if k in step}
    out.update({k: v for k, v in step.items() if k not in out})
    return out


class PipelineFactory:
    """What ``@pipeline`` returns: calling ``to_dict`` builds the pipeline from the function."""

    def __init__(self, fn: Callable[[Pipeline], Any], builder: Callable[[], Pipeline]) -> None:
        self._fn = fn
        self._builder = builder
        self.__doc__ = fn.__doc__
        self.__name__ = getattr(fn, "__name__", "pipeline")

    def build(self) -> Pipeline:
        p = self._builder()
        self._fn(p)
        p.validate()
        return p

    def to_dict(self) -> dict[str, Any]:
        return self.build().to_dict()

    def to_yaml(self) -> str:
        return self.build().to_yaml()

    def __call__(self) -> Pipeline:
        return self.build()


def pipeline(
    name: str | None = None,
    *,
    description: str | None = None,
    params: Mapping[str, Any] | None = None,
) -> Callable[[Callable[[Pipeline], Any]], PipelineFactory]:
    """Decorator: the function receives a :class:`Pipeline` and adds its steps."""

    def wrap(fn: Callable[[Pipeline], Any]) -> PipelineFactory:
        pname = name or getattr(fn, "__name__", "pipeline").replace("_", "-")
        desc = description if description is not None else (fn.__doc__ or "").strip() or None
        return PipelineFactory(fn, lambda: Pipeline(pname, description=desc, params=params))

    return wrap


def python_step(
    p: Pipeline,
    *,
    repo_id: str,
    entrypoint: str | None = None,
    id: str | None = None,  # noqa: A002
    **kwargs: Any,
) -> Callable[[Callable[..., Any]], Step]:
    """Decorator: a ``python`` step (a function of a git repository, run on a compute agent).

    The function body is NOT shipped: the step runs ``entrypoint`` (``module:function``, default
    the decorated function's own module path) from the repository ``repo_id`` on the agent.
    The decorator returns the :class:`Step`, so it can be listed in ``needs``.
    """

    def wrap(fn: Callable[..., Any]) -> Step:
        target = entrypoint or f"{fn.__module__}:{fn.__name__}"
        return p.step(
            id or fn.__name__,
            "python",
            repo_id=repo_id,
            entrypoint=target,
            **kwargs,
        )

    return wrap


# ------------------------------------------------------------------ YAML

_PLAIN = re.compile(r"^[A-Za-z_][A-Za-z0-9_./-]*$")
_RESERVED = {"true", "false", "null", "yes", "no", "on", "off", "~"}


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    text = str(value)
    if _PLAIN.match(text) and text.lower() not in _RESERVED:
        return text
    return json.dumps(text, ensure_ascii=False)  # a JSON string is a valid YAML double-quoted scalar


def _emit(value: Any, indent: int, out: list[str]) -> None:
    pad = "  " * indent
    if isinstance(value, Mapping):
        if not value:
            out.append(pad + "{}")
            return
        for k, v in value.items():
            key = _scalar(str(k))
            if isinstance(v, Mapping) and v:
                out.append(f"{pad}{key}:")
                _emit(v, indent + 1, out)
            elif isinstance(v, (list, tuple)) and v:
                out.append(f"{pad}{key}:")
                _emit(list(v), indent + 1, out)
            elif isinstance(v, Mapping):
                out.append(f"{pad}{key}: {{}}")
            elif isinstance(v, (list, tuple)):
                out.append(f"{pad}{key}: []")
            else:
                out.append(f"{pad}{key}: {_scalar(v)}")
    elif isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, Mapping) and item:
                sub: list[str] = []
                _emit(item, indent + 1, sub)
                first = sub[0].lstrip()
                out.append(f"{pad}- {first}")
                out.extend(sub[1:])
            elif isinstance(item, (list, tuple)) and item:
                sub = []
                _emit(list(item), indent + 1, sub)
                out.append(f"{pad}- {sub[0].lstrip()}")
                out.extend(sub[1:])
            elif isinstance(item, Mapping):
                out.append(f"{pad}- {{}}")
            elif isinstance(item, (list, tuple)):
                out.append(f"{pad}- []")
            else:
                out.append(f"{pad}- {_scalar(item)}")
    else:
        out.append(pad + _scalar(value))


def to_yaml(data: Mapping[str, Any]) -> str:
    """YAML text of a definition: PyYAML when installed, else a built-in emitter.

    Both keep the key order of ``data``; the output of the built-in emitter loads back with
    any YAML parser to the same structure.
    """
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        out: list[str] = []
        _emit(data, 0, out)
        return "\n".join(out) + "\n"
    return yaml.safe_dump(json.loads(json.dumps(data)), sort_keys=False, allow_unicode=True)


# ------------------------------------------------------------------ CLI


def _load_definition(path: str) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """``(spec, yaml_text, name)`` from a ``.json``, ``.yaml`` / ``.yml`` or ``.py`` file."""
    if path.endswith(".py"):
        import runpy

        ns = runpy.run_path(path)
        found = [v for v in ns.values() if isinstance(v, (Pipeline, PipelineFactory))]
        if len(found) != 1:
            raise MlflowEsError(f"{path}: expected exactly one Pipeline, found {len(found)}")
        built = found[0].build() if isinstance(found[0], PipelineFactory) else found[0]
        built.validate()
        spec = built.to_dict()
        return spec, None, spec["name"]
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if path.endswith(".json"):
        spec = json.loads(text)
        return spec, None, spec.get("name")
    m = re.search(r"^name:\s*[\"']?([^\"'#\n]+?)[\"']?\s*(?:#.*)?$", text, re.MULTILINE)
    return None, text, (m.group(1).strip() if m else None)


def _parse_params(items: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            raise MlflowEsError(f"--param expects KEY=VALUE, got {item!r}")
        try:
            out[key] = json.loads(raw)
        except ValueError:
            out[key] = raw
    return out


def _make_client() -> Any:
    from mlflow_es import Client

    url = os.environ.get("PYCARET_URL") or os.environ.get("MLFLOW_ES_URL")
    token = os.environ.get("PYCARET_TOKEN") or os.environ.get("MLFLOW_ES_TOKEN")
    key = os.environ.get("PYCARET_API_KEY") or os.environ.get("MLFLOW_ES_API_KEY")
    if not url:
        raise MlflowEsError("set PYCARET_URL (and PYCARET_TOKEN)")
    return Client(url, token=token or None, api_key=key or "")


def _print(obj: Any) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m mlflow_es.pipelines", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="validate a definition on the server")
    v.add_argument("file")

    a = sub.add_parser("apply", help="create the pipeline or add a version (idempotent)")
    a.add_argument("file")
    a.add_argument("--workspace", required=True)
    a.add_argument("--note")

    r = sub.add_parser("run", help="start a run")
    r.add_argument("pipeline", nargs="?", help="pipeline id (or use --name with --workspace)")
    r.add_argument("--name")
    r.add_argument("--workspace")
    r.add_argument("--param", action="append", default=[], metavar="KEY=VALUE")
    r.add_argument("--version", type=int)
    r.add_argument("--wait", action="store_true")
    r.add_argument("--timeout", type=float, default=3600.0)

    e = sub.add_parser("export", help="export a pipeline (yaml, airflow, prefect, kubeflow, github-actions, gitlab-ci)")
    e.add_argument("pipeline")
    e.add_argument("--format", default="yaml")
    e.add_argument("--version", type=int)
    e.add_argument("--output", "-o")
    return ap


def main(argv: Sequence[str] | None = None, *, client: Any = None) -> int:
    """Entry point; ``client`` lets tests (or callers) supply a configured client."""
    args = _build_parser().parse_args(argv)
    try:
        c = client or _make_client()
        pl = c.pipelines
        if args.cmd == "validate":
            spec, text, _ = _load_definition(args.file)
            res = pl.validate(spec, yaml=text)
            _print(res)
            return 0 if res.get("valid", False) else 1
        if args.cmd == "apply":
            spec, text, name = _load_definition(args.file)
            res = pl.apply(args.workspace, spec, yaml=text, name=name, note=args.note)
            _print(res)
            return 0
        if args.cmd == "export":
            res = pl.export(args.pipeline, args.format, version=args.version)
            if args.output:
                with open(args.output, "w", encoding="utf-8") as fh:
                    fh.write(res["content"])
                print(f"wrote {args.output}")
            else:
                sys.stdout.write(res["content"])
            return 0
        # run
        pid = args.pipeline
        if not pid:
            if not (args.name and args.workspace):
                raise MlflowEsError("run needs a pipeline id, or --name with --workspace")
            found = pl.find(args.workspace, args.name)
            if found is None:
                raise MlflowEsError(f"no pipeline named {args.name!r}")
            pid = found["id"]
        run = pl.run(pid, _parse_params(args.param), version=args.version)
        _print(run)
        if not args.wait:
            return 0
        final = pl.wait(run["id"], timeout=args.timeout, raise_on_failure=False)
        _print(final)
        if final.get("status") == "succeeded":
            return 0
        err = PipelineRunFailedError(final)
        print(str(err), file=sys.stderr)
        return 1
    except WaitTimeoutError as exc:
        print(f"timeout: {exc}", file=sys.stderr)
        return 2
    except MlflowEsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
