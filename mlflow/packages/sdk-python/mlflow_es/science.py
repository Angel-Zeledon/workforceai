"""Science tools (``client.science``): statistics, symbolic maths, numerics, units, DOE, chemistry,
signals, curve fitting and instrument files, run on the server and returned as typed results.

Notebook quickstart::

    c = Client.from_env()                       # MLFLOW_ES_WORKSPACE_ID picks the workspace
    r = c.science.stats.ttest(data=df, sample="weight", group="arm")
    r                                           # tables, numbers and equations render in Jupyter
    r.scalars()["p-value"], r.table(0)          # a dict and a DataFrame

    c.science.cas.simplify("sin(x)^2 + cos(x)^2").equations()      # ['1']
    c.science.run("numeric.ode_ivp", {"rhs": "-k*y", "y0": 1}, k=0.3)   # any tool by id

    sw = c.science.sweep("numeric.ode_ivp", base, {"k": [0.1, 0.2, 0.4]}, output_metric="y_end", wait=True)
    sw.to_dataframe()

The catalog (``science.tools()``) is the source of truth for tool ids and parameters;
``science.stats.load()`` adds one documented method per catalog tool to a namespace.
Errors keep the server's coded error: ``except ScienceError as e: e.code, e.params``.
Large inputs belong in a workspace dataset (``science.dataset(id, select=[...])``), not in the request.
"""

from __future__ import annotations

import base64
import html
import inspect
import json
import math
import os
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from mlflow_es.errors import APIError, ConfigurationError, MlflowEsError, WaitTimeoutError

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport

MAX_FILE_BYTES = 8 * 1024 * 1024
TERMINAL_SWEEP_STATES = frozenset({"succeeded", "failed", "cancelled"})
REPORT_FORMATS = ("md", "tex", "html")


# ------------------------------------------------------------------ errors


class ScienceError(APIError):
    """A coded ``science_*`` (or any coded) error of the server.

    ``code`` is the stable machine code (``science_bad_input``, ``science_cap_reached``...),
    ``params`` its parameters (``limit``, ``package``, ``seconds``...). ``message`` is the
    English sentence (``params["detail"]``); the Spanish one is ``params["detail_es"]``.
    """

    def __init__(self, status_code: int, detail: Any, *, code: str, params: Mapping[str, Any], **kw: Any) -> None:
        self.code = code
        self.params: dict[str, Any] = dict(params)
        super().__init__(status_code, detail, **kw)

    @property
    def message(self) -> str:
        return str(self.params.get("detail") or self.detail)


class ScienceInputError(MlflowEsError, ValueError):
    """The input was refused locally, before any request (too large, unreadable, wrong shape)."""

    def __init__(self, message: str, code: str = "science_bad_input") -> None:
        self.code = code
        super().__init__(message)


def _recode(exc: APIError) -> APIError:
    """The same error as :class:`ScienceError` when the body carries a ``code``."""
    resp = exc.response
    if resp is None:
        return exc
    try:
        body = resp.json()
    except ValueError:
        return exc
    if not isinstance(body, dict) or not isinstance(body.get("code"), str):
        return exc
    err = ScienceError(
        exc.status_code,
        exc.detail,
        code=body["code"],
        params=body.get("params") or {},
        request_id=exc.request_id,
        response=resp,
    )
    err.__class__ = type("ScienceError", (ScienceError, type(exc)), {})
    return err


# ------------------------------------------------------------------ input conversion


def _finite(x: float) -> bool:
    return not (math.isnan(x) or math.isinf(x))


def _jsonable(value: Any, *, cell: bool = False) -> Any:
    """Plain JSON values from numpy / pandas / pathlib objects. Non-finite -> ``None`` in table cells."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if _finite(value):
            return value
        if cell:
            return None
        raise ScienceInputError("a non-finite number (NaN or inf) cannot be sent; clean the input first")
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v, cell=cell) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v, cell=cell) for v in value]
    if hasattr(value, "tolist"):  # numpy arrays and scalars, pandas Series
        return _jsonable(value.tolist(), cell=cell)
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value) if cell else value


def dataset(dataset_id: str, select: Sequence[str] | None = None) -> dict[str, Any]:
    """A ``table`` value that points at a workspace dataset instead of carrying the rows."""
    out: dict[str, Any] = {"dataset_id": str(dataset_id)}
    if select:
        out["select"] = [str(c) for c in select]
    return out


def to_table(value: Any) -> dict[str, Any]:
    """``{"columns": {...}}`` (or a dataset reference) from a DataFrame, dict, records or dataset id."""
    if isinstance(value, str):
        return dataset(value)
    if isinstance(value, Mapping):
        if "dataset_id" in value:
            return _jsonable(value)
        cols = value.get("columns")
        if isinstance(cols, Mapping) and len(value) == 1:
            return {"columns": {str(k): _jsonable(list(v), cell=True) for k, v in cols.items()}}
        return {"columns": {str(k): _jsonable(list(v), cell=True) for k, v in value.items()}}
    if hasattr(value, "columns") and hasattr(value, "to_dict"):  # pandas DataFrame
        return {"columns": {str(c): _jsonable(value[c].tolist(), cell=True) for c in value.columns}}
    if hasattr(value, "tolist") and hasattr(value, "name") and hasattr(value, "index"):  # Series
        return {"columns": {str(value.name if value.name is not None else "x"): _jsonable(value.tolist(), cell=True)}}
    if isinstance(value, Sequence) and value and all(isinstance(r, Mapping) for r in value):
        keys: list[str] = []
        for r in value:
            for k in r:
                if str(k) not in keys:
                    keys.append(str(k))
        return {"columns": {k: [_jsonable(r.get(k), cell=True) for r in value] for k in keys}}
    raise ScienceInputError(
        "a table is a DataFrame, a dict of columns, a list of row dicts or a dataset id; got "
        f"{type(value).__name__}"
    )


def to_numbers(value: Any) -> Any:
    """A list of numbers from a list / tuple / numpy array / Series; strings (``"1, 2.5"``) pass through."""
    if isinstance(value, str):
        return value
    out = _jsonable(list(value.tolist()) if hasattr(value, "tolist") else list(value))
    return out


def read_file(path: str | os.PathLike[str], *, max_bytes: int = MAX_FILE_BYTES) -> dict[str, str]:
    """``{"filename", "content_b64"}`` for a ``file`` parameter; refuses files over 8 MB."""
    p = os.fspath(path)
    try:
        size = os.path.getsize(p)
    except OSError as exc:
        raise ScienceInputError(f"cannot read {p}: {exc.strerror or exc}") from exc
    if size > max_bytes:
        raise ScienceInputError(
            f"{os.path.basename(p)} is {size / 1048576:.1f} MB; the limit is {max_bytes // 1048576} MB. "
            "Upload large files as a workspace dataset instead.",
            code="science_too_large",
        )
    with open(p, "rb") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:  # grew while reading
        raise ScienceInputError("file too large", code="science_too_large")
    return {"filename": os.path.basename(p), "content_b64": base64.b64encode(data).decode("ascii")}


def _coerce(kind: str | None, value: Any) -> Any:
    if value is None:
        return None
    if kind == "table":
        return to_table(value)
    if kind == "numbers":
        return to_numbers(value)
    if kind == "file":
        if isinstance(value, (str, os.PathLike)):
            return read_file(value)
        if isinstance(value, (bytes, bytearray)):
            if len(value) > MAX_FILE_BYTES:
                raise ScienceInputError("file too large (limit 8 MB)", code="science_too_large")
            return {"filename": "upload", "content_b64": base64.b64encode(bytes(value)).decode("ascii")}
        return _jsonable(value)
    if kind is None:  # tool not in the catalog: only unambiguous types
        if hasattr(value, "columns") and hasattr(value, "to_dict"):
            return to_table(value)
    if kind in ("column", "text", "textarea", "choice", "expression", "smiles") and isinstance(value, str):
        return value
    if kind == "smiles" and not isinstance(value, str):
        return "\n".join(str(s) for s in value)
    return _jsonable(value)


# ------------------------------------------------------------------ localized text helpers


def _t(x: Any, lang: str = "en") -> str:
    if isinstance(x, Mapping):
        return str(x.get(lang) or x.get("en") or next(iter(x.values()), ""))
    return "" if x is None else str(x)


# ------------------------------------------------------------------ catalog


@dataclass
class ToolSpec:
    """One catalog entry: id, area, title, summary and typed parameters."""

    raw: dict[str, Any]
    lang: str = "en"

    @property
    def id(self) -> str:
        return str(self.raw["id"])

    @property
    def area(self) -> str:
        return str(self.raw.get("area") or self.id.split(".")[0])

    @property
    def method_name(self) -> str:
        return self.id.split(".", 1)[-1].replace("-", "_")

    @property
    def title(self) -> str:
        return _t(self.raw.get("title"), self.lang)

    @property
    def summary(self) -> str:
        return _t(self.raw.get("summary"), self.lang)

    @property
    def params(self) -> list[dict[str, Any]]:
        return list(self.raw.get("params") or [])

    @property
    def example(self) -> dict[str, Any] | None:
        return self.raw.get("example")

    @property
    def dependencies(self) -> list[str]:
        return list(self.raw.get("dependencies") or [])

    def kinds(self) -> dict[str, str]:
        return {str(p["name"]): str(p.get("kind")) for p in self.params if "name" in p}

    def doc(self) -> str:
        """Docstring text: title, summary, parameters with their help."""
        lines = [f"{self.title} ({self.id})", "", self.summary, "", "Parameters", "----------"]
        for p in self.params:
            bits = [str(p.get("kind", ""))]
            if p.get("required"):
                bits.append("required")
            if p.get("default") is not None:
                bits.append(f"default {p['default']!r}")
            if p.get("choices"):
                bits.append("one of " + ", ".join(repr(c.get("value")) for c in p["choices"]))
            if p.get("unit"):
                bits.append(f"unit {p['unit']}")
            if p.get("min") is not None or p.get("max") is not None:
                bits.append(f"range {p.get('min')}..{p.get('max')}")
            if p.get("table_param"):
                bits.append(f"column of {p['table_param']}")
            lines.append(f"{p.get('name')} : {', '.join(b for b in bits if b)}")
            help_ = _t(p.get("help"), self.lang) or _t(p.get("label"), self.lang)
            if help_:
                lines.append(f"    {help_}")
        if self.dependencies:
            lines += ["", "Needs optional libraries: " + ", ".join(self.dependencies)]
        lines += ["", "Returns", "-------", "ScienceResult (blocks, metrics, warnings)."]
        return "\n".join(lines)

    def __repr__(self) -> str:
        return f"ToolSpec({self.id!r}, {self.title!r})"

    def _repr_html_(self) -> str:
        rows = "".join(
            f"<tr><td><code>{html.escape(str(p.get('name')))}</code></td><td>{html.escape(str(p.get('kind')))}</td>"
            f"<td>{'yes' if p.get('required') else ''}</td><td>{html.escape(_t(p.get('help'), self.lang))}</td></tr>"
            for p in self.params
        )
        return (
            f"<b>{html.escape(self.title)}</b> <code>{html.escape(self.id)}</code><p>{html.escape(self.summary)}</p>"
            f"<table><tr><th>param</th><th>kind</th><th>required</th><th>help</th></tr>{rows}</table>"
        )


class ToolFunction:
    """A catalog tool as a Python callable with its own docstring and signature (IDE / ``help()``)."""

    def __init__(self, science: Science, spec: ToolSpec) -> None:
        self._science = science
        self.spec = spec
        self.__name__ = spec.method_name
        self.__doc__ = spec.doc()
        params = [
            inspect.Parameter(
                str(p["name"]).replace("-", "_"), inspect.Parameter.KEYWORD_ONLY, default=None
            )
            for p in spec.params
            if str(p.get("name", "")).isidentifier()
        ]
        params.append(inspect.Parameter("name", inspect.Parameter.KEYWORD_ONLY, default=None))
        self.__signature__ = inspect.Signature(params)

    def __call__(self, **params: Any) -> ScienceResult:
        name = params.pop("name", None)
        clean = {k: v for k, v in params.items() if v is not None}
        return self._science.run(self.spec.id, clean, name=name)

    def __repr__(self) -> str:
        return f"<science tool {self.spec.id}>"


# ------------------------------------------------------------------ results


_MATHML_TAGS = frozenset(
    "math mrow mi mn mo ms mtext mspace msup msub msubsup mfrac msqrt mroot mover munder munderover mtable mtr mtd "
    "mfenced mstyle menclose mpadded mphantom mmultiscripts mprescripts none semantics annotation".split()
)
_MATHML_ATTRS = frozenset(
    "display mathvariant stretchy fence separator form lspace rspace linethickness open close separators "
    "columnalign rowalign accent accentunder scriptlevel displaystyle symmetric largeop movablelimits".split()
)


def _safe_mathml(src: str) -> str | None:
    """Re-serialize a server ``<math>`` element keeping only MathML tags/attributes; ``None`` if not safe."""
    if not src or "<!" in src or "<?" in src or len(src) > 200_000:
        return None
    try:
        root = ET.fromstring(src.replace("&nbsp;", " "))
    except ET.ParseError:
        return None

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    if local(root.tag) != "math":
        return None

    def emit(el: ET.Element) -> str:
        tag = local(el.tag)
        if tag not in _MATHML_TAGS:
            return html.escape("".join(el.itertext()))
        attrs = "".join(
            f' {local(k)}="{html.escape(str(v), quote=True)}"' for k, v in el.attrib.items() if local(k) in _MATHML_ATTRS
        )
        inner = html.escape(el.text or "") + "".join(emit(c) + html.escape(c.tail or "") for c in el)
        return f"<{tag}{attrs}>{inner}</{tag}>"

    return emit(root)


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    return "" if v is None else str(v)


class ScienceResult:
    """The envelope of one run: ``blocks``, ``metrics`` and ``warnings`` plus helpers to use them.

    In a notebook it renders as HTML (tables, numbers, MathML equations); every text is escaped.
    """

    def __init__(self, raw: Mapping[str, Any], *, lang: str = "en") -> None:
        self.raw: dict[str, Any] = dict(raw)
        self.lang = lang
        res = self.raw.get("result")
        self._result: dict[str, Any] = dict(res) if isinstance(res, Mapping) else {}

    # -- envelope
    @property
    def id(self) -> str | None:
        return self.raw.get("id")

    @property
    def tool(self) -> str | None:
        return self.raw.get("tool")

    @property
    def name(self) -> str | None:
        return self.raw.get("name")

    @property
    def params(self) -> dict[str, Any]:
        return dict(self.raw.get("params") or {})

    @property
    def duration_ms(self) -> int | None:
        return self.raw.get("duration_ms")

    @property
    def tracking_run_id(self) -> str | None:
        return self.raw.get("tracking_run_id")

    @property
    def blocks(self) -> list[dict[str, Any]]:
        return list(self._result.get("blocks") or [])

    @property
    def metrics(self) -> dict[str, float]:
        return dict(self._result.get("metrics") or {})

    @property
    def warnings(self) -> list[str]:
        return [_t(w, self.lang) for w in self._result.get("warnings") or []]

    def _of(self, kind: str) -> list[dict[str, Any]]:
        return [b for b in self.blocks if b.get("type") == kind]

    # -- helpers
    def table(self, i: int = 0) -> Any:
        """The ``i``-th table block as a pandas DataFrame (pandas is imported here, not at import time)."""
        import pandas as pd

        tables = self._of("table")
        if not tables:
            raise IndexError("this result has no table block")
        b = tables[i]
        cols = [_t(c, self.lang) for c in b.get("columns") or []]
        return pd.DataFrame([list(r) for r in b.get("rows") or []], columns=cols or None)

    def scalars(self) -> dict[str, Any]:
        """Every ``scalars`` block merged into ``{label: value}`` (later blocks win on equal labels)."""
        out: dict[str, Any] = {}
        for b in self._of("scalars"):
            for it in b.get("items") or []:
                out[_t(it.get("label"), self.lang)] = it.get("value")
        return out

    def equations(self) -> list[str]:
        """LaTeX source of every equation block."""
        return [str(b.get("latex") or "") for b in self._of("equation")]

    def plot_data(self) -> list[dict[str, Any]]:
        """Plot blocks as ``{"title", "x_label", "y_label", "series": [{name, kind, x, y, ...}]}``."""
        return [
            {
                "title": _t(b.get("title"), self.lang),
                "x_label": _t(b.get("x_label"), self.lang),
                "y_label": _t(b.get("y_label"), self.lang),
                "series": [dict(s) for s in b.get("series") or []],
            }
            for b in self._of("plot")
        ]

    def save_json(self, path: str | os.PathLike[str]) -> str:
        """Write the whole envelope as JSON; returns the path."""
        p = os.fspath(path)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(self.raw, fh, indent=2, ensure_ascii=False)
        return p

    # -- notebook display
    def _repr_html_(self) -> str:
        e = html.escape
        parts = [f"<div><b>{e(self.tool or 'science result')}</b>"]
        if self.duration_ms is not None:
            parts.append(f" <small>({e(str(self.duration_ms))} ms)</small>")
        parts.append("</div>")
        for w in self.warnings:
            parts.append(f"<div style='color:#a15c00'>warning: {e(w)}</div>")
        for b in self.blocks:
            kind = b.get("type")
            title = _t(b.get("title") or b.get("label"), self.lang)
            head = f"<div><i>{e(title)}</i></div>" if title else ""
            if kind == "table":
                cols = "".join(f"<th>{e(_t(c, self.lang))}</th>" for c in b.get("columns") or [])
                rows = "".join(
                    "<tr>" + "".join(f"<td>{e(_fmt(c))}</td>" for c in r) + "</tr>" for r in b.get("rows") or []
                )
                note = f"<div><small>{e(_t(b.get('note'), self.lang))}</small></div>" if b.get("note") else ""
                parts.append(f"{head}<table><tr>{cols}</tr>{rows}</table>{note}")
            elif kind == "scalars":
                rows = "".join(
                    f"<tr><td>{e(_t(i.get('label'), self.lang))}</td><td>{e(_fmt(i.get('value')))} "
                    f"{e(_t(i.get('unit'), self.lang))}</td></tr>"
                    for i in b.get("items") or []
                )
                parts.append(f"{head}<table>{rows}</table>")
            elif kind == "equation":
                ml = _safe_mathml(str(b.get("mathml") or ""))
                body = ml if ml else f"<code>{e(str(b.get('latex') or ''))}</code>"
                parts.append(f"{head}<div style='margin:4px 0'>{body}</div>")
            elif kind == "text":
                parts.append(f"<p>{e(_t(b.get('text'), self.lang))}</p>")
            elif kind == "plot":
                n = len(b.get("series") or [])
                parts.append(f"{head}<div>plot: {n} series (use <code>plot_data()</code>)</div>")
            elif kind == "heatmap":
                parts.append(f"{head}<div>heatmap {len(b.get('z') or [])} rows (see <code>raw</code>)</div>")
            elif kind == "molecule":
                parts.append(f"{head}<div><code>{e(str(b.get('smiles') or ''))}</code></div>")
            else:
                parts.append(f"<div>{e(str(kind))} block</div>")
        if self.metrics:
            items = ", ".join(f"{e(k)} = {e(_fmt(v))}" for k, v in self.metrics.items())
            parts.append(f"<div><small>metrics: {items}</small></div>")
        return "".join(parts)

    def _repr_latex_(self) -> str | None:
        eqs = self.equations()
        if not eqs:
            return None
        return "$$" + "$$\n$$".join(eqs) + "$$"

    def __repr__(self) -> str:
        return (
            f"ScienceResult(tool={self.tool!r}, blocks={len(self.blocks)}, "
            f"metrics={sorted(self.metrics)[:5]}, warnings={len(self.warnings)})"
        )


# ------------------------------------------------------------------ sweeps


class SweepHandle:
    """A parameter sweep: ``refresh()``, ``wait()``, ``points``, ``to_dataframe()``, ``cancel()``."""

    def __init__(self, science: Science, raw: Mapping[str, Any]) -> None:
        self._science = science
        self.raw: dict[str, Any] = dict(raw)

    @property
    def id(self) -> str:
        return str(self.raw["id"])

    @property
    def status(self) -> str:
        return str(self.raw.get("status") or "")

    @property
    def finished(self) -> bool:
        return self.status in TERMINAL_SWEEP_STATES

    @property
    def total(self) -> int:
        return int(self.raw.get("total") or 0)

    @property
    def done(self) -> int:
        return int(self.raw.get("done") or 0)

    @property
    def failed(self) -> int:
        return int(self.raw.get("failed") or 0)

    @property
    def points(self) -> list[dict[str, Any]]:
        return list(self.raw.get("points") or [])

    def refresh(self) -> SweepHandle:
        self.raw = self._science._call("GET", self._science._ws("science/sweeps/" + self.id))
        return self

    def wait(self, timeout: float = 3600.0, poll_interval: float = 1.0, max_poll_interval: float = 10.0) -> SweepHandle:
        """Poll until ``succeeded`` / ``failed`` / ``cancelled``; raises :class:`WaitTimeoutError`."""
        deadline = time.monotonic() + timeout
        interval = poll_interval
        self.refresh()
        while not self.finished:
            if time.monotonic() >= deadline:
                raise WaitTimeoutError(
                    f"sweep {self.id} still {self.status!r} after {timeout:.0f}s ({self.done}/{self.total} points)",
                    last=self.raw,
                )
            self._science._http.sleep(interval)
            interval = min(interval * 1.5, max_poll_interval)
            self.refresh()
        return self

    def cancel(self) -> SweepHandle:
        self.raw = {**self.raw, **(self._science._call("POST", self._science._ws(f"science/sweeps/{self.id}/cancel")) or {})}
        return self

    def delete(self) -> None:
        self._science._call("DELETE", self._science._ws(f"science/sweeps/{self.id}"))

    def track(self, project_id: str) -> dict[str, Any]:
        """Log the sweep as one tracking run with the table of points."""
        return self._science._call(
            "POST", self._science._ws(f"science/sweeps/{self.id}/track"), json={"project_id": project_id}
        )

    def to_dataframe(self) -> Any:
        """One row per point: ``index``, ``status``, varied parameters, metrics, ``error_code``."""
        import pandas as pd

        rows = []
        for p in self.points:
            row: dict[str, Any] = {"index": p.get("index"), "status": p.get("status")}
            row.update(p.get("params") or {})
            for k, v in (p.get("metrics") or {}).items():
                row[f"metric:{k}" if k in row else k] = v
            err = p.get("error")
            row["error_code"] = err.get("code") if isinstance(err, Mapping) else None
            rows.append(row)
        return pd.DataFrame(rows)

    def __repr__(self) -> str:
        return f"SweepHandle(id={self.id!r}, status={self.status!r}, {self.done}/{self.total})"


def _axis(param: str, spec: Any) -> dict[str, Any]:
    """An API axis from a dict, ``[values]``, ``(start, stop, count[, "log"])`` or ``(start, stop)``."""
    if isinstance(spec, Mapping):
        return {"param": param, **_jsonable(spec)}
    if isinstance(spec, tuple) and len(spec) in (2, 3, 4) and all(
        isinstance(x, (int, float, str)) for x in spec
    ):
        mode = "log" if spec[-1] == "log" else "linear"
        nums = [x for x in spec if not isinstance(x, str)]
        axis: dict[str, Any] = {"param": param, "mode": mode, "start": nums[0], "stop": nums[1]}
        if len(nums) > 2:
            axis["count"] = int(nums[2])
        return axis
    return {"param": param, "mode": "values", "values": _jsonable(list(spec))}


# ------------------------------------------------------------------ the sub-client


class Science:
    """``client.science``: the tool catalog, runs, sweeps and reports of one workspace."""

    def __init__(self, http: HTTPTransport, workspace_id: Callable[[], str | None] | None = None) -> None:
        self._http = http
        self._default_ws = workspace_id or (lambda: None)
        self.workspace_id: str | None = None
        self.lang = "en"
        self._catalog: dict[str, Any] | None = None
        self._specs: dict[str, ToolSpec] = {}
        self.stats = Stats(self, "stats")
        self.cas = Cas(self, "cas")
        self.numeric = Numeric(self, "numeric")
        self.units = Units(self, "units")
        self.doe = Doe(self, "doe")
        self.chem = Chem(self, "chem")
        self.signal = Signal(self, "signal")
        self.fitting = Fitting(self, "fitting")
        self.labio = Labio(self, "labio")

    # -- plumbing
    def use(self, workspace_id: str) -> Science:
        """Pin the workspace (default: ``MLFLOW_ES_WORKSPACE_ID`` / saved credentials / the only one)."""
        self.workspace_id = workspace_id
        return self

    def _resolve_ws(self) -> str:
        ws = self.workspace_id or self._default_ws()
        if ws:
            return ws
        items = self._http.json("GET", "/workspaces")
        if isinstance(items, Mapping):
            items = items.get("items") or []
        if len(items) == 1:
            self.workspace_id = str(items[0]["id"])
            return self.workspace_id
        raise ConfigurationError(
            "no workspace: call client.science.use(workspace_id) or set MLFLOW_ES_WORKSPACE_ID"
        )

    def _ws(self, path: str) -> str:
        return f"workspaces/{self._resolve_ws()}/{path}"

    def _call(self, method: str, path: str, **kw: Any) -> Any:
        try:
            return self._http.json(method, path, **kw)
        except APIError as exc:
            coded = _recode(exc)
            if coded is exc:
                raise
            raise coded from exc

    # -- catalog
    def catalog(self, refresh: bool = False) -> dict[str, Any]:
        """The raw catalog (areas, tools, optional libraries), cached per client."""
        if self._catalog is None or refresh:
            self._catalog = self._call("GET", "science/catalog")
            self._specs = {
                t["id"]: ToolSpec(t, self.lang) for t in (self._catalog or {}).get("tools") or [] if "id" in t
            }
        return self._catalog or {}

    def areas(self) -> list[dict[str, Any]]:
        return list(self.catalog().get("areas") or [])

    def tools(self, area: str | None = None) -> list[ToolSpec]:
        """Catalog tools, optionally of one area (``"stats"``)."""
        self.catalog()
        return [s for s in self._specs.values() if area is None or s.area == area]

    def describe(self, tool_id: str) -> ToolSpec:
        """One tool's spec; raises :class:`ScienceError` ``science_tool_not_found`` when unknown."""
        self.catalog()
        spec = self._specs.get(tool_id)
        if spec is None:
            raise ScienceError(
                404,
                f"unknown science tool {tool_id!r}",
                code="science_tool_not_found",
                params={"detail": f"unknown science tool {tool_id!r}", "tool": tool_id},
            )
        return spec

    def limits(self) -> dict[str, Any]:
        """Evaluation caps of the workspace (``None`` = unlimited)."""
        return self._call("GET", self._ws("science/limits"))

    def dataset(self, dataset_id: str, select: Sequence[str] | None = None) -> dict[str, Any]:
        """A table value that references a workspace dataset (see :func:`dataset`)."""
        return dataset(dataset_id, select)

    def dataset_columns(self, dataset_id: str) -> dict[str, Any]:
        return self._call("GET", self._ws(f"science/datasets/{dataset_id}/columns"))

    # -- runs
    def _prepare(self, tool_id: str, params: Mapping[str, Any]) -> dict[str, Any]:
        try:
            kinds = self.describe(tool_id).kinds()
        except ScienceError as exc:
            if exc.code != "science_tool_not_found":
                raise
            kinds = {}  # unknown to this SDK/catalog: let the server answer
        except APIError:
            kinds = {}
        return {k: _coerce(kinds.get(k), v) for k, v in params.items()}

    def run(
        self, tool_id: str, params: Mapping[str, Any] | None = None, *, name: str | None = None, **kwargs: Any
    ) -> ScienceResult:
        """Run one tool. Keyword arguments are merged into ``params`` (they win)."""
        merged = {**(params or {}), **kwargs}
        body: dict[str, Any] = {"tool": tool_id, "params": self._prepare(tool_id, merged)}
        if name:
            body["name"] = name
        return ScienceResult(self._call("POST", self._ws("science/run"), json=body), lang=self.lang)

    def runs(
        self, *, tool: str | None = None, area: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        """Stored runs (summaries: id, tool, name, metrics, created_at)."""
        page = self._call(
            "GET",
            self._ws("science/runs"),
            params={"tool": tool, "area": area, "limit": limit, "offset": offset},
        )
        return list(page.get("items") or [])

    def get_run(self, run_id: str) -> ScienceResult:
        return ScienceResult(self._call("GET", self._ws(f"science/runs/{run_id}")), lang=self.lang)

    def rename_run(self, run_id: str, name: str) -> dict[str, Any]:
        return self._call("PATCH", self._ws(f"science/runs/{run_id}"), json={"name": name})

    def delete_run(self, run_id: str) -> None:
        self._call("DELETE", self._ws(f"science/runs/{run_id}"))

    def track(self, run_id: str, project: str, *, name: str | None = None) -> dict[str, Any]:
        """Save a run as a tracking run (params, metrics, ``result.json`` and ``result.tex``)."""
        body: dict[str, Any] = {"project_id": project}
        if name:
            body["name"] = name
        return self._call("POST", self._ws(f"science/runs/{run_id}/track"), json=body)

    # -- sweeps
    def sweep(
        self,
        tool_id: str,
        base_params: Mapping[str, Any] | None,
        axes: Mapping[str, Any] | Sequence[Mapping[str, Any]],
        *,
        method: str = "grid",
        samples: int | None = None,
        seed: int = 0,
        output_metric: str | None = None,
        backend: str = "local",
        name: str | None = None,
        wait: bool = False,
        timeout: float = 3600.0,
    ) -> SweepHandle:
        """Start a parameter sweep.

        ``axes`` is ``{"k": [0.1, 0.2], "T": (1, 10, 5), "c": (1e-3, 1, 4, "log")}`` (values, or
        ``(start, stop, count[, "log"])``; with ``lhs``/``sobol``/``random`` use ``(start, stop)``), or
        the API's list of axis dicts.
        """
        if isinstance(axes, Mapping):
            ax = [_axis(p, s) for p, s in axes.items()]
        else:
            ax = [_jsonable(a) for a in axes]
        body: dict[str, Any] = {
            "name": name or f"{tool_id} sweep",
            "tool": tool_id,
            "base_params": self._prepare(tool_id, base_params or {}),
            "axes": ax,
            "method": method,
            "seed": seed,
            "output_metric": output_metric,
            "backend": backend,
        }
        if samples is not None:
            body["samples"] = samples
        handle = SweepHandle(self, self._call("POST", self._ws("science/sweeps"), json=body))
        return handle.wait(timeout=timeout) if wait else handle

    def sweeps(self) -> list[dict[str, Any]]:
        return list(self._call("GET", self._ws("science/sweeps")).get("items") or [])

    def get_sweep(self, sweep_id: str) -> SweepHandle:
        return SweepHandle(self, self._call("GET", self._ws(f"science/sweeps/{sweep_id}")))

    # -- reports
    def create_report(self, name: str, blocks: Sequence[Any] | None = None) -> dict[str, Any]:
        return self._call(
            "POST",
            self._ws("science/reports"),
            json={"name": name, "blocks": [_report_block(b) for b in blocks or []]},
        )

    def reports(self) -> list[dict[str, Any]]:
        return list(self._call("GET", self._ws("science/reports")).get("items") or [])

    def get_report(self, report_id: str) -> dict[str, Any]:
        return self._call("GET", self._ws(f"science/reports/{report_id}"))

    def add_to_report(self, report_id: str, *blocks: Any) -> dict[str, Any]:
        """Append blocks: a string (text), a :class:`ScienceResult` (embeds the stored run), or a block dict."""
        rep = self.get_report(report_id)
        new = list(rep.get("blocks") or []) + [_report_block(b) for b in blocks]
        return self._call("PATCH", self._ws(f"science/reports/{report_id}"), json={"blocks": new})

    def delete_report(self, report_id: str) -> None:
        self._call("DELETE", self._ws(f"science/reports/{report_id}"))

    def export_report(self, report_id: str, format: str = "md") -> str:
        """The report as text: ``md``, ``tex`` (compiles with amsmath) or ``html`` (MathML)."""
        if format not in REPORT_FORMATS:
            raise ScienceInputError(f"format must be one of {', '.join(REPORT_FORMATS)}", code="science_export_format")
        try:
            resp = self._http.request("GET", self._ws(f"science/reports/{report_id}/export"), params={"format": format})
        except APIError as exc:
            coded = _recode(exc)
            raise (coded if coded is not exc else exc) from exc
        return resp.text

    def render_latex(self, latex: str) -> str:
        """MathML for a LaTeX-subset formula (as the web page's live preview)."""
        return str(self._call("POST", self._ws("science/latex"), json={"latex": latex}).get("mathml") or "")

    def __repr__(self) -> str:
        return "Science(areas: stats, cas, numeric, units, doe, chem, signal, fitting, labio)"


def _report_block(b: Any) -> dict[str, Any]:
    if isinstance(b, ScienceResult):
        if not b.id:
            raise ScienceInputError("only stored runs (with an id) can be embedded in a report")
        return {"type": "run", "run_id": b.id}
    if isinstance(b, str):
        return {"type": "text", "text": b}
    if isinstance(b, Mapping):
        return _jsonable(b)
    raise ScienceInputError(f"a report block is a string, a ScienceResult or a dict; got {type(b).__name__}")


# ------------------------------------------------------------------ per-area namespaces


class AreaNamespace:
    """The tools of one area. Explicit wrappers for the most used ones; ``load()`` adds all the others.

    ``ns.tool("anova_oneway")`` returns the documented callable of any catalog tool without
    changing the namespace; ``ns.load()`` attaches them all as methods (fetches the catalog once).
    """

    def __init__(self, science: Science, area: str) -> None:
        self._science = science
        self.area = area
        self._loaded = False

    def _run(self, tool: str, params: Mapping[str, Any], name: str | None) -> ScienceResult:
        return self._science.run(f"{self.area}.{tool}", {k: v for k, v in params.items() if v is not None}, name=name)

    def tool(self, name: str) -> ToolFunction:
        return ToolFunction(self._science, self._science.describe(f"{self.area}.{name}"))

    def tools(self) -> list[ToolSpec]:
        return self._science.tools(self.area)

    def load(self) -> AreaNamespace:
        for spec in self.tools():
            if not hasattr(type(self), spec.method_name):
                setattr(self, spec.method_name, ToolFunction(self._science, spec))
        self._loaded = True
        return self

    def __dir__(self) -> list[str]:
        return sorted(set(super().__dir__()))

    def __repr__(self) -> str:
        return f"<science.{self.area}: call .load() to list every tool, or .tools()>"


class Stats(AreaNamespace):
    def ttest(self, data: Any = None, *, name: str | None = None, **params: Any) -> ScienceResult:
        """t-test (one sample, two samples, paired, Welch). ``data`` is a DataFrame, dict or dataset id;
        see ``client.science.describe("stats.ttest")`` for the other parameters."""
        return self._run("ttest", {"data": data, **params}, name)


class Cas(AreaNamespace):
    def simplify(self, expression: str, *, name: str | None = None, **params: Any) -> ScienceResult:
        """Simplify a formula: ``simplify("sin(x)^2 + cos(x)^2")``. Formulas are parsed by the server's
        own safe parser (no ``eval``)."""
        return self._run("simplify", {"expression": expression, **params}, name)


class Numeric(AreaNamespace):
    def ode_ivp(self, *, name: str | None = None, **params: Any) -> ScienceResult:
        """Solve an ODE initial value problem (``solve_ivp``). Parameters: ``client.science.describe("numeric.ode_ivp")``."""
        return self._run("ode_ivp", params, name)


class Units(AreaNamespace):
    def convert(self, value: Any = None, *, name: str | None = None, **params: Any) -> ScienceResult:
        """Convert a quantity between units (``value``, ``from_unit``/``to_unit`` as in the catalog)."""
        return self._run("convert", {"value": value, **params}, name)


class Doe(AreaNamespace):
    def full_factorial(self, *, name: str | None = None, **params: Any) -> ScienceResult:
        """Full factorial design (factors and levels as in the catalog)."""
        return self._run("full_factorial", params, name)


class Chem(AreaNamespace):
    def descriptors(self, smiles: Any = None, *, name: str | None = None, **params: Any) -> ScienceResult:
        """Molecular descriptors (needs RDKit on the server). ``smiles`` is a string or a list of strings."""
        return self._run("descriptors", {"smiles": smiles, **params}, name)


class Signal(AreaNamespace):
    def find_peaks(self, data: Any = None, *, name: str | None = None, **params: Any) -> ScienceResult:
        """Peak detection with widths and areas. ``data`` is a table (x/y columns)."""
        return self._run("find_peaks", {"data": data, **params}, name)


class Fitting(AreaNamespace):
    def curve_fit(self, data: Any = None, *, name: str | None = None, **params: Any) -> ScienceResult:
        """Fit a model (library or custom formula) to a table; returns parameters, intervals and fit statistics."""
        return self._run("curve_fit", {"data": data, **params}, name)


class Labio(AreaNamespace):
    def parse_jcamp(self, path: str | os.PathLike[str], *, name: str | None = None, **params: Any) -> ScienceResult:
        """Read a JCAMP-DX file (IR / NMR / UV / MS). The file is read here, sent base64-encoded (max 8 MB)."""
        return self._run("parse_jcamp", {"file": read_file(path), **params}, name)


__all__ = [
    "AreaNamespace",
    "Science",
    "ScienceError",
    "ScienceInputError",
    "ScienceResult",
    "SweepHandle",
    "ToolFunction",
    "ToolSpec",
    "dataset",
    "read_file",
    "to_numbers",
    "to_table",
]
