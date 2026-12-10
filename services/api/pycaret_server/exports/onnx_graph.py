"""Compiles a fitted engine pipeline into an ONNX graph, stage by stage.

``skl2onnx`` converts a pipeline by propagating *column names* through it, which
the engine's name-based ``ColumnTransformer`` stages, its pandas-only custom
steps and its automatic guards defeat. This module walks the fitted pipeline
itself and keeps an explicit table ``column name -> tensor``:

* every raw feature column is one graph input (``double`` or ``string``, shape
  ``[N, 1]``); the arithmetic is done in ``double`` like the pandas / numpy
  pipeline (a float32 input would already move a value across a tree split),
  and only the feature matrix of a tree model is cast to float32, as scikit-learn does;
* a missing number is ``NaN`` and a missing string is the empty string (the
  tokens ``nan`` / ``NaN`` / ``None`` / ``<NA>`` / ``NaT`` read as missing too,
  unless the pipeline itself knows them as a category);
* each supported stage (imputers, encoders, scalers, power transforms, PCA,
  outlier clipping, date parts, the engine's automatic stages ...) is emitted
  as ONNX nodes that reproduce what the fitted stage does, unseen and missing
  categories included;
* the final estimator alone is converted with ``skl2onnx`` on the feature
  matrix and spliced in; classifiers answer with the original labels.

Anything not reproducible exactly raises :class:`OnnxNotSupportedError` naming
the step, so the route answers a coded 422 instead of a wrong model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import onnx
from onnx import TensorProto as TP
from onnx import helper as oh
from onnx import numpy_helper as onh

from pycaret_server.exports.onnx_errors import (
    OnnxNotSupportedError,
    refuse_model,
    refuse_step,
)

#: Strings a client may send for a missing value.
MISSING_TOKENS = ("", "nan", "NaN", "<NA>", "NaT", "None")
#: ``AutoImputer``'s bound beyond which a number is unusable (read as missing).
LARGEST_VALUE = 1e37
_EPS = float(np.spacing(1.0))


@dataclass
class Col:
    """One column of the evolving table: name, tensor name, ``num`` or ``str``."""

    name: str
    t: str
    kind: str


class Builder:
    """Accumulates nodes and initializers with unique ``pc_`` names."""

    def __init__(self) -> None:
        self.nodes: list[Any] = []
        self.inits: list[Any] = []
        self._n = 0

    def uid(self, prefix: str = "t") -> str:
        self._n += 1
        return f"pc_{prefix}_{self._n}"

    def const(self, value: Any, dtype: Any = None) -> str:
        if dtype == "str":
            arr = np.asarray(value, dtype=object)
        else:
            arr = np.asarray(value, dtype=dtype)
        name = self.uid("c")
        self.inits.append(onh.from_array(arr, name))
        return name

    def op(self, op_type: str, inputs: list[str], n_out: int = 1, domain: str = "", **attrs: Any):
        outs = [self.uid(op_type.lower()) for _ in range(n_out)]
        self.nodes.append(
            oh.make_node(op_type, inputs, outs, name=self.uid("n"), domain=domain, **attrs)
        )
        return outs[0] if n_out == 1 else outs

    # --- numeric helpers (double tensors) ---------------------------------
    def f(self, value: float) -> str:
        return self.const(np.array([value], dtype=np.float64))

    def vec(self, values: Any) -> str:
        return self.const(np.asarray(values, dtype=np.float64).reshape(1, -1))

    def cast(self, x: str, to: int) -> str:
        return self.op("Cast", [x], to=to)

    def where(self, cond: str, a: str, b: str) -> str:
        return self.op("Where", [cond, a, b])

    def isnan(self, x: str) -> str:
        return self.op("IsNaN", [x])

    def fill_nan(self, x: str, value: float) -> str:
        return self.where(self.isnan(x), self.f(value), x)

    def keep_nan(self, x: str, y: str) -> str:
        """``y`` where ``x`` is a number, NaN where ``x`` is NaN."""
        return self.where(self.isnan(x), x, y)

    # --- string helpers ----------------------------------------------------
    def lookup(self, x: str, keys: list[str], default: int) -> str:
        """int64 ``[N,1]``: index of the string in ``keys``, else ``default``."""
        return self.op(
            "LabelEncoder",
            [x],
            domain="ai.onnx.ml",
            keys_strings=list(keys),
            values_int64s=list(range(len(keys))),
            default_int64=default,
        )

    def flag(self, x: str, keys: list[str]) -> str:
        """bool ``[N,1]``: the string is one of ``keys``."""
        ids = self.op(
            "LabelEncoder",
            [x],
            domain="ai.onnx.ml",
            keys_strings=list(keys),
            values_int64s=[1] * len(keys),
            default_int64=0,
        )
        return self.op("Equal", [ids, self.const(np.array([1], dtype=np.int64))])

    def take(self, idx: str, table: Any) -> str:
        """double ``[N,1]``: ``table[idx]`` (the table ends with the default)."""
        return self.op("Gather", [self.const(np.asarray(table, dtype=np.float64)), idx], axis=0)

    # --- column blocks -------------------------------------------------------
    def stack(self, cols: list[Col]) -> str:
        if len(cols) == 1:
            return cols[0].t
        return self.op("Concat", [c.t for c in cols], axis=1)

    def unstack(self, mat: str, names: list[str]) -> list[Col]:
        if len(names) == 1:
            return [Col(names[0], mat, "num")]
        split = self.const(np.ones(len(names), dtype=np.int64))
        outs = self.op("Split", [mat, split], n_out=len(names), axis=1)
        return [Col(n, t, "num") for n, t in zip(names, outs, strict=True)]


# ------------------------------------------------------------------ naming

_DISPLAY = {
    "QuantileTransformer": "Quantile Transformer",
    "_TextColumnAdapter": "Text features (TF-IDF, bag of words, SVD)",
    "FunctionTransformer": "Custom function",
    "KBinsDiscretizer": "Binning",
    "PolynomialFeatures": "Polynomial features",
    "SplineTransformer": "Spline features",
    "TargetEncoder": "Target Encoding",
    "_SentenceEmbeddingsTransformer": "Sentence embeddings",
    "_TargetEncodingPlusTransformer": "Target encoding (advanced)",
    "_LagFeaturesTransformer": "Lag features",
    "_StabilitySelectionTransformer": "Stability selection",
}

#: Why a transformer has no ONNX equivalent, when it is a known one (shown as the error's ``detail``).
_NO_ONNX_REASON = {
    "_TargetEncodingPlusTransformer": "its encoding of the training rows is computed out of fold",
    "_LagFeaturesTransformer": "it remembers the latest rows of each series, which a graph cannot hold",
    "_StabilitySelectionTransformer": "it selects columns by a bootstrap that is fitted on the data",
}


def display_name(obj: Any) -> str:
    """Catalogue-style name of a fitted stage."""
    cls = type(obj).__name__
    if cls in _DISPLAY:
        return _DISPLAY[cls]
    return cls.lstrip("_").replace("Transformer", " Transformer").strip() or cls


def _names(cols: list[Col]) -> list[str]:
    return [c.name for c in cols]


def _is_nan(v: Any) -> bool:
    """A missing marker: NaN or ``None`` (both read as missing text here)."""
    return v is None or (isinstance(v, float | np.floating) and math.isnan(float(v)))


# ----------------------------------------------------------------- compiler


class Compiler:
    """Emits the preprocessing graph of a fitted pipeline (all but its estimator)."""

    def __init__(self, builder: Builder, missing_tokens: tuple[str, ...]) -> None:
        self.b = builder
        self.tokens = missing_tokens
        #: String values the pipeline itself treats as categories / fills.
        self.known: set[str] = set()

    # --- entry ----------------------------------------------------------
    def run(self, steps: list[tuple[str, Any]], cols: list[Col]) -> list[Col]:
        for name, stage in steps:
            cols = self.stage(name, stage, cols)
            names = _names(cols)
            if len(set(names)) != len(names):
                raise refuse_step(name, "two columns would share a name")
        return cols

    def stage(self, name: str, stage: Any, cols: list[Col]) -> list[Col]:
        from pycaret.steps.auto_impute import AutoImputer
        from pycaret.steps.autoprep import AutoFeaturePrep, BoolToInt
        from pycaret.steps.recipes import AutoScaler, NonNegativeShift
        from sklearn.compose import ColumnTransformer
        from sklearn.pipeline import Pipeline

        if stage is None or (isinstance(stage, str) and stage == "passthrough"):
            return cols
        if isinstance(stage, str):  # "drop"
            return []
        if isinstance(stage, Pipeline):
            return self.run(list(stage.steps), cols)
        if isinstance(stage, AutoImputer):
            return self.auto_impute(name, stage, cols)
        if isinstance(stage, BoolToInt):
            return cols
        if isinstance(stage, ColumnTransformer):
            return self.column_transformer(name, stage, cols)
        if isinstance(stage, AutoFeaturePrep):
            return self.auto_prep(stage, cols)
        if isinstance(stage, AutoScaler):
            return self.auto_scale(stage, cols)
        if isinstance(stage, NonNegativeShift):
            return self.non_negative(stage, cols)
        return self.transform(stage, cols)

    # --- inputs ----------------------------------------------------------
    def input_cols(self, inputs: list[tuple[str, str, str]]) -> list[Col]:
        """``[(column name, tensor name, 'num'|'str')]`` -> table columns."""
        b = self.b
        out: list[Col] = []
        for name, tensor, kind in inputs:
            if kind == "num":
                out.append(Col(name, tensor, "num"))
            else:
                tokens = [t for t in self.tokens if t != ""]
                x = tensor
                if tokens:
                    x = b.where(
                        b.flag(tensor, tokens), b.const(np.array([""], dtype=object)), tensor
                    )
                out.append(Col(name, x, "str"))
        return out

    # --- the engine's automatic stages --------------------------------------
    def auto_impute(self, name: str, st: Any, cols: list[Col]) -> list[Col]:
        if st.time_ordered:
            raise refuse_step("Automatic missing-value guard", "carries values forward in time")
        b = self.b
        table = {c.name: c for c in cols}
        expected = [str(c) for c in st.feature_names_in_]
        absent = [n for n in expected if n not in table]
        if absent:
            raise refuse_step("Automatic missing-value guard", f"columns {absent} are not inputs")
        out: list[Col] = []
        for n in expected:
            c = table[n]
            kind = st.kinds_.get(n, st.kinds_.get(c.name))
            if c.kind == "num":
                t = b.where(
                    b.op("Greater", [b.op("Abs", [c.t]), b.f(LARGEST_VALUE)]), b.f(math.nan), c.t
                )
                if kind == "numeric":
                    t = b.fill_nan(t, float(st.fill_values_[n]))
                elif kind == "boolean":
                    fill = st.fill_values_.get(n)
                    if fill is not None:
                        t = b.fill_nan(t, float(bool(fill)))
                elif kind == "empty":
                    t = b.where(b.isnan(t), b.f(0.0), b.f(0.0))
                elif kind == "categorical":
                    raise refuse_step("Automatic missing-value guard", f"column {n!r} changed type")
                out.append(Col(n, t, "num"))
            else:
                if kind in ("numeric", "boolean"):
                    raise refuse_step(
                        "Automatic missing-value guard", f"column {n!r} must be numeric"
                    )
                out.append(c)
        return out

    def auto_prep(self, st: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        table = {c.name: c for c in cols}
        out: list[Col] = []
        for c, action, info in st._plan:  # noqa: SLF001 - the fitted plan is the contract
            c = str(c)
            if action == "drop" or c not in table:
                continue
            col = table[c]
            if action == "keep":
                if col.kind != "num":
                    raise refuse_step("Automatic preparation", f"column {c!r} must be numeric")
                out.append(col)
            elif action == "bool":
                if col.kind == "num":
                    out.append(col)
                else:
                    keys = ["true", "True", "TRUE", "false", "False", "FALSE"]
                    self.known.update(keys)
                    idx = b.lookup(col.t, keys, 6)
                    t = b.take(idx, [1, 1, 1, 0, 0, 0, math.nan])
                    out.append(Col(c, t, "num"))
            elif action == "date":
                if col.kind != "str":
                    raise refuse_step("Automatic preparation", f"date column {c!r} must be text")
                parts = list(info)
                values = self.date_parts(col, parts)
                for part in parts:
                    t = b.fill_nan(values[part], -1.0)
                    out.append(Col(f"{c}_{part}", t, "num"))
            else:  # cat
                if col.kind != "str":
                    raise refuse_step("Automatic preparation", f"column {c!r} must be text")
                keys = list(info.keys())
                if "" in keys:
                    raise refuse_step(
                        "Automatic preparation", f"column {c!r} has an empty category"
                    )
                self.known.update(keys)
                idx = b.lookup(col.t, keys, len(keys))
                table_values = [float(info[k]) for k in keys] + [-1.0]
                out.append(Col(c, b.take(idx, table_values), "num"))
        return out

    def auto_scale(self, st: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        out = []
        for c in cols:
            stats = st.stats_.get(c.name)
            if stats is None or c.kind != "num":
                out.append(c)
                continue
            mean, std = stats
            out.append(Col(c.name, b.op("Div", [b.op("Sub", [c.t, b.f(mean)]), b.f(std)]), "num"))
        return out

    def non_negative(self, st: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        out = []
        for c in cols:
            if c.name not in st.shifts_ or c.kind != "num":
                out.append(c)
                continue
            shifted = b.op("Sub", [c.t, b.f(st.shifts_[c.name])])
            clipped = b.op("Max", [shifted, b.f(0.0)])
            out.append(Col(c.name, b.keep_nan(shifted, clipped), "num"))
        return out

    # --- ColumnTransformer ---------------------------------------------------
    def column_transformer(self, name: str, ct: Any, cols: list[Col]) -> list[Col]:
        table = {c.name: c for c in cols}
        used: set[str] = set()
        out: list[Col] = []
        for tname, trans, selection in ct.transformers_:
            if tname == "remainder":
                continue
            if isinstance(selection, slice) or (
                getattr(selection, "dtype", None) is np.dtype(bool)
            ):
                raise refuse_step(tname, "column selection by position or mask")
            sel = list(selection) if not isinstance(selection, str) else [selection]
            if len(sel) == 0:
                continue
            sub: list[Col] = []
            for s in sel:
                key = cols[int(s)].name if isinstance(s, int | np.integer) else str(s)
                if key not in table:
                    raise refuse_step(tname, f"column {key!r} is not available")
                sub.append(table[key])
                used.add(key)
            if isinstance(trans, str):
                if trans == "passthrough":
                    out.extend(sub)
                continue
            out.extend(self.transform(trans, sub, step=tname))
        if isinstance(ct.remainder, str):
            if ct.remainder == "passthrough":
                out.extend(c for c in cols if c.name not in used)
        else:
            raise refuse_step(name, "a transformer on the remaining columns")
        names = _names(out)
        if len(set(names)) != len(names):
            raise refuse_step(name, "two columns would share a name")
        return out

    # --- column-level transformers ----------------------------------------------
    def transform(self, trans: Any, cols: list[Col], step: str | None = None) -> list[Col]:
        from sklearn.pipeline import Pipeline

        if isinstance(trans, Pipeline):
            return self.run(list(trans.steps), cols)
        handler = self._handler(trans)
        if handler is None:
            raise refuse_step(
                display_name(trans),
                _NO_ONNX_REASON.get(type(trans).__name__, "no ONNX equivalent"),
            )
        return handler(trans, cols)

    def _handler(self, trans: Any):  # noqa: C901 - one dispatch table
        from pycaret.steps import autofe as afe
        from pycaret.steps import datetime_features as dtf
        from pycaret.steps import (
            dimensionality,
            encoding,
            outliers,
            scaling,
            structural,
        )
        from sklearn import decomposition, feature_selection, impute, preprocessing

        t = type(trans)
        if isinstance(trans, impute.SimpleImputer):
            return self.simple_imputer
        if isinstance(trans, preprocessing.OneHotEncoder):
            return self.one_hot
        if isinstance(trans, preprocessing.OrdinalEncoder):
            return self.ordinal
        if isinstance(trans, preprocessing.StandardScaler):
            return self.standard_scaler
        if isinstance(trans, preprocessing.MinMaxScaler):
            return self.minmax_scaler
        if isinstance(trans, preprocessing.RobustScaler):
            return self.robust_scaler
        if isinstance(trans, preprocessing.MaxAbsScaler):
            return self.maxabs_scaler
        if isinstance(trans, preprocessing.Normalizer):
            return self.normalizer
        if isinstance(trans, preprocessing.PowerTransformer):
            return self.power_transformer
        if isinstance(trans, decomposition.PCA):
            return self.pca
        if isinstance(trans, feature_selection.SelectorMixin):
            return self.selector
        if t is scaling._Log1pTransformer:  # noqa: SLF001
            return self.log1p
        if t in (outliers._WinsorizationTransformer, outliers._OutlierTreatmentTransformer):  # noqa: SLF001
            return self.clip
        if t is dtf._DateExtractionTransformer:  # noqa: SLF001
            return self.date_extraction
        if t is dtf._CyclicalEncodingTransformer:  # noqa: SLF001
            return self.cyclical
        if t is afe._DateFeaturesTransformer:  # noqa: SLF001
            return self.date_features
        if t is afe._NumericCombinationTransformer:  # noqa: SLF001
            return self.numeric_combination
        if t is afe._GroupStatisticsTransformer:  # noqa: SLF001
            return self.group_statistics
        if t is afe._MissingIndicatorTransformer:  # noqa: SLF001
            return self.missing_indicator
        if t is afe._NumericTransformTransformer:  # noqa: SLF001
            return self.numeric_transform
        if t is afe._QuantileBinningTransformer:  # noqa: SLF001
            return self.quantile_binning
        if t is encoding._FrequencyEncodingTransformer:  # noqa: SLF001
            return self.frequency
        if t is encoding._TargetEncodingTransformer:  # noqa: SLF001
            return self.target_encoding
        if t is encoding._BinaryEncodingTransformer:  # noqa: SLF001
            return self.binary
        if t is dimensionality._CorrelationRemovalTransformer:  # noqa: SLF001
            return self.correlation_removal
        if t is structural._RenameColumnsTransformer:  # noqa: SLF001
            return self.rename
        if t is structural._ChangeDtypeTransformer:  # noqa: SLF001
            return self.change_dtype
        return None

    def _need_num(self, trans: Any, cols: list[Col]) -> None:
        bad = [c.name for c in cols if c.kind != "num"]
        if bad:
            raise refuse_step(display_name(trans), f"columns {bad} are text, not numbers")

    def _affine(
        self, cols: list[Col], sub: Any = None, mul: Any = None, div: Any = None, add: Any = None
    ) -> list[Col]:
        b = self.b
        m = b.stack(cols)
        if sub is not None:
            m = b.op("Sub", [m, b.vec(sub)])
        if mul is not None:
            m = b.op("Mul", [m, b.vec(mul)])
        if div is not None:
            m = b.op("Div", [m, b.vec(div)])
        if add is not None:
            m = b.op("Add", [m, b.vec(add)])
        return b.unstack(m, _names(cols))

    # --- imputation --------------------------------------------------------------
    def simple_imputer(self, trans: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        if not _is_nan(trans.missing_values):
            raise refuse_step("Imputation", "a custom missing-value marker")
        if getattr(trans, "add_indicator", False):
            raise refuse_step("Imputation", "missing-value indicator columns")
        out: list[Col] = []
        for c, stat in zip(cols, trans.statistics_, strict=True):
            stat_is_text = isinstance(stat, str)
            if not stat_is_text and _is_nan(stat):
                if getattr(trans, "keep_empty_features", False):
                    raise refuse_step("Imputation", "an all-empty column kept as constant")
                continue  # sklearn drops a column with no value to learn from
            if c.kind == "num":
                if stat_is_text:
                    raise refuse_step("Imputation", f"text fill for the numeric column {c.name!r}")
                out.append(Col(c.name, b.fill_nan(c.t, float(stat)), "num"))
            else:
                if not stat_is_text:
                    stat = str(stat)  # noqa: PLW2901
                self.known.add(stat)
                miss = b.flag(c.t, [""])
                fill = b.const(np.array([stat], dtype=object))
                out.append(Col(c.name, b.where(miss, fill, c.t), "str"))
        return out

    # --- encoders ------------------------------------------------------------------
    def _cat_keys(self, categories: Any, who: str) -> list[str]:
        keys = []
        for k in categories:
            if _is_nan(k):
                continue
            if not isinstance(k, str):
                raise refuse_step(who, "categories that are not text")
            keys.append(k)
        self.known.update(keys)
        return keys

    def _numeric_match(self, x: str, values: list[float]) -> str:
        """double ``[N,K]`` 0/1 matrix: ``x == value_k`` (NaN matches nothing)."""
        b = self.b
        eq = b.op("Equal", [x, b.vec(values)])
        return b.cast(eq, TP.DOUBLE)

    def one_hot(self, trans: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        who = "One-Hot Encoding"
        if getattr(trans, "_infrequent_enabled", False):
            raise refuse_step(who, "grouping of infrequent categories")
        drop = getattr(trans, "drop_idx_", None)
        out_names = [str(n) for n in trans.get_feature_names_out([c.name for c in cols])]
        out: list[Col] = []
        pos = 0
        for i, (c, cats) in enumerate(zip(cols, trans.categories_, strict=True)):
            k = len(cats)
            nan_pos = next((j for j, v in enumerate(cats) if _is_nan(v)), None)
            if c.kind == "str":
                keys = self._cat_keys(cats, who)
                if "" in keys:
                    raise refuse_step(who, "an empty-text category")
                key_pos = [j for j, v in enumerate(cats) if not _is_nan(v)]
                raw = b.lookup(c.t, keys, len(keys))
                table = b.const(np.array([*key_pos, k], dtype=np.int64))
                mapped = b.op("Gather", [table, raw], axis=0)
                if nan_pos is not None:
                    blank = b.flag(c.t, [""])
                    mapped = b.where(blank, b.const(np.array([nan_pos], dtype=np.int64)), mapped)
                eq = b.op("Equal", [mapped, b.const(np.arange(k, dtype=np.int64).reshape(1, -1))])
                block = b.cast(eq, TP.DOUBLE)
            else:
                if nan_pos is not None:
                    raise refuse_step(who, "missing numbers as a category")
                block = self._numeric_match(c.t, [float(v) for v in cats])
            width = k
            if drop is not None and drop[i] is not None:
                keep = [j for j in range(k) if j != int(drop[i])]
                block = b.op("Gather", [block, b.const(np.array(keep, dtype=np.int64))], axis=1)
                width = len(keep)
            names = out_names[pos : pos + width]
            pos += width
            if width:
                out.extend(b.unstack(block, names))
        if pos != len(out_names):
            raise refuse_step(who, "unexpected output layout")
        return out

    def ordinal(self, trans: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        who = "Ordinal Encoding"
        if getattr(trans, "handle_unknown", "error") == "use_encoded_value":
            unknown = trans.unknown_value
            unknown = math.nan if unknown is None else float(unknown)
        else:
            unknown = math.nan
        missing = getattr(trans, "encoded_missing_value", math.nan)
        missing = math.nan if missing is None else float(missing)
        out: list[Col] = []
        for c, cats in zip(cols, trans.categories_, strict=True):
            # NaN as a category gets ``encoded_missing_value``; None is an ordinary category;
            # with neither a missing value is unknown to the encoder.
            none_pos = next((j for j, v in enumerate(cats) if v is None), None)
            has_nan = any(isinstance(v, float | np.floating) and math.isnan(float(v)) for v in cats)
            blank_value = (
                float(none_pos) if none_pos is not None else (missing if has_nan else unknown)
            )
            if c.kind == "str":
                keys = self._cat_keys(cats, who)
                if "" in keys:
                    raise refuse_step(who, "an empty-text category")
                pos = [float(j) for j, v in enumerate(cats) if not _is_nan(v)]
                idx = b.lookup(c.t, keys, len(keys))
                t = b.take(idx, [*pos, unknown])
                blank = b.flag(c.t, [""])
                t = b.where(blank, b.f(blank_value), t)
            else:
                vals = [float(v) for v in cats if not _is_nan(v)]
                pos = [float(j) for j, v in enumerate(cats) if not _is_nan(v)]
                match = self._numeric_match(c.t, vals)
                code = b.op(
                    "MatMul", [match, b.const(np.array(pos, dtype=np.float64).reshape(-1, 1))]
                )
                hit = b.op("MatMul", [match, b.const(np.ones((len(vals), 1), dtype=np.float64))])
                t = b.where(b.op("Greater", [hit, b.f(0.5)]), code, b.f(unknown))
                t = b.where(b.isnan(c.t), b.f(blank_value), t)
            out.append(Col(c.name, t, "num"))
        return out

    def _value_lookup(self, c: Col, mapping: dict[Any, float], default: float, who: str) -> str:
        """The mapped value of each row's category, ``default`` when unknown."""
        b = self.b
        items = [(k, float(v)) for k, v in mapping.items() if not _is_nan(k)]
        if c.kind == "str":
            if any(not isinstance(k, str) for k, _ in items):
                raise refuse_step(who, "categories that are not text")
            keys = [k for k, _ in items]
            self.known.update(keys)
            idx = b.lookup(c.t, keys, len(keys))
            return b.take(idx, [*[v for _, v in items], default])
        keys_n = []
        for k, _ in items:
            try:
                keys_n.append(float(k))
            except (TypeError, ValueError):
                raise refuse_step(who, "categories that are not numbers") from None
        match = self._numeric_match(c.t, keys_n or [math.nan])
        vals = np.array([v for _, v in items] or [0.0], dtype=np.float64).reshape(-1, 1)
        got = b.op("MatMul", [match, b.const(vals)])
        hit = b.op("MatMul", [match, b.const(np.ones((len(vals), 1), dtype=np.float64))])
        return b.where(b.op("Greater", [hit, b.f(0.5)]), got, b.f(default))

    def frequency(self, trans: Any, cols: list[Col]) -> list[Col]:
        return [
            Col(c.name, self._value_lookup(c, m, 0.0, "Frequency Encoding"), "num")
            for c, m in zip(cols, trans.freq_maps_, strict=True)
        ]

    def target_encoding(self, trans: Any, cols: list[Col]) -> list[Col]:
        return [
            Col(
                c.name,
                self._value_lookup(c, m, float(trans.global_mean_), "Target Encoding"),
                "num",
            )
            for c, m in zip(cols, trans.category_means_, strict=True)
        ]

    def binary(self, trans: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        codes = self.ordinal(trans.ordinal_, cols)
        out: list[Col] = []
        for c in codes:
            for bit in range(trans.n_bits_):
                shifted = b.op("Div", [c.t, b.f(float(2**bit))])
                v = b.op("Mod", [b.op("Floor", [shifted]), b.f(2.0)], fmod=1)
                v = b.where(b.op("Less", [c.t, b.f(0.0)]), b.f(1.0), v)  # unknown -> all bits set
                v = b.where(
                    b.isnan(c.t), b.f(0.0), v
                )  # a missing value casts to int min: no bit set
                out.append(Col(f"{c.name}_bit{bit}", v, "num"))
        return out

    # --- scalers & numeric transforms ---------------------------------------------------
    def standard_scaler(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        return self._affine(
            cols,
            sub=trans.mean_ if trans.with_mean else None,
            div=trans.scale_ if trans.with_std else None,
        )

    def minmax_scaler(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        if trans.clip:
            raise refuse_step("Min-Max Scaler", "clipping to the feature range")
        return self._affine(cols, mul=trans.scale_, add=trans.min_)

    def robust_scaler(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        return self._affine(
            cols,
            sub=trans.center_ if trans.with_centering else None,
            div=trans.scale_ if trans.with_scaling else None,
        )

    def maxabs_scaler(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        return self._affine(cols, div=trans.scale_)

    def normalizer(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        m = b.stack(cols)
        ones = b.const(np.ones((len(cols), 1), dtype=np.float64))
        if trans.norm == "l2":
            norm = b.op("Sqrt", [b.op("MatMul", [b.op("Mul", [m, m]), ones])])
        elif trans.norm == "l1":
            norm = b.op("MatMul", [b.op("Abs", [m]), ones])
        else:
            parts = [b.op("Abs", [c.t]) for c in cols]
            norm = parts[0] if len(parts) == 1 else b.op("Max", parts)
        norm = b.where(b.op("Equal", [norm, b.f(0.0)]), b.f(1.0), norm)
        return b.unstack(b.op("Div", [m, norm]), _names(cols))

    def power_transformer(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        out: list[Col] = []
        for c, lam in zip(cols, trans.lambdas_, strict=True):
            lam = float(lam)  # noqa: PLW2901
            x = c.t
            if trans.method == "yeo-johnson":
                xp1 = b.op("Add", [x, b.f(1.0)])
                if abs(lam) < _EPS:
                    pos = b.op("Log", [xp1])
                else:
                    pos = b.op(
                        "Div",
                        [b.op("Sub", [b.op("Pow", [xp1, b.f(lam)]), b.f(1.0)]), b.f(lam)],
                    )
                one_minus = b.op("Sub", [b.f(1.0), x])
                if abs(lam - 2.0) < _EPS:
                    neg = b.op("Neg", [b.op("Log", [one_minus])])
                else:
                    p = b.op("Pow", [one_minus, b.f(2.0 - lam)])
                    neg = b.op("Neg", [b.op("Div", [b.op("Sub", [p, b.f(1.0)]), b.f(2.0 - lam)])])
                y = b.where(b.op("Less", [x, b.f(0.0)]), neg, pos)
            else:  # box-cox
                if abs(lam) < _EPS:
                    y = b.op("Log", [x])
                else:
                    y = b.op("Div", [b.op("Sub", [b.op("Pow", [x, b.f(lam)]), b.f(1.0)]), b.f(lam)])
            out.append(Col(c.name, y, "num"))
        if trans.standardize:
            sc = trans._scaler  # noqa: SLF001
            out = self._affine(
                out,
                sub=sc.mean_ if sc.with_mean else None,
                div=sc.scale_ if sc.with_std else None,
            )
        return out

    def pca(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        m = b.op("Sub", [b.stack(cols), b.vec(trans.mean_)])
        comp = np.asarray(trans.components_, dtype=np.float64).T
        if trans.whiten:
            comp = comp / np.sqrt(np.asarray(trans.explained_variance_, dtype=np.float64))
        y = b.op("MatMul", [m, b.const(comp)])
        names = [str(n) for n in trans.get_feature_names_out([c.name for c in cols])]
        return b.unstack(y, names)

    def selector(self, trans: Any, cols: list[Col]) -> list[Col]:
        mask = np.asarray(trans.get_support())
        if len(mask) != len(cols):
            raise refuse_step(display_name(trans), "unexpected column count")
        return [c for c, keep in zip(cols, mask, strict=True) if keep]

    def correlation_removal(self, trans: Any, cols: list[Col]) -> list[Col]:
        keep = set(map(str, trans.keep_cols_))
        return [c for c in cols if c.name in keep]

    def rename(self, trans: Any, cols: list[Col]) -> list[Col]:
        return [Col(str(trans.mapping.get(c.name, c.name)), c.t, c.kind) for c in cols]

    def change_dtype(self, trans: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        who = "Change data type"
        if trans.dtype in ("float", "float64", "float32"):
            out = []
            for c in cols:
                if c.kind == "num":
                    out.append(c)
                else:
                    raise refuse_step(who, "text to number conversion")
            return out
        if trans.dtype in ("int", "int64", "int32") and all(c.kind == "num" for c in cols):
            return [Col(c.name, b.cast(b.cast(c.t, TP.INT64), TP.DOUBLE), "num") for c in cols]
        raise refuse_step(who, f"conversion to {trans.dtype}")

    def log1p(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        return [Col(c.name, b.op("Log", [b.op("Add", [c.t, b.f(1.0)])]), "num") for c in cols]

    def clip(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        out = []
        for c in cols:
            lo = float(trans.lower_[c.name])
            hi = float(trans.upper_[c.name])
            y = b.op("Max", [b.op("Min", [c.t, b.f(hi)]), b.f(lo)])
            out.append(Col(c.name, b.keep_nan(c.t, y), "num"))
        return out

    def cyclical(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        out = []
        for c in cols:
            rad = b.op("Div", [b.op("Mul", [c.t, b.f(2 * math.pi)]), b.f(float(trans.period))])
            out.append(Col(f"{c.name}_sin", b.op("Sin", [rad]), "num"))
            # Cos has no float64 kernel in onnxruntime: cos(x) = sin(x + pi/2).
            out.append(
                Col(f"{c.name}_cos", b.op("Sin", [b.op("Add", [rad, b.f(math.pi / 2)])]), "num")
            )
        return out

    # --- dates --------------------------------------------------------------------------
    def date_extraction(self, trans: Any, cols: list[Col]) -> list[Col]:
        out: list[Col] = []
        for c in cols:
            if c.kind != "str":
                raise refuse_step("Date Extraction", f"column {c.name!r} must hold dates as text")
            values = self.date_parts(c, list(trans.parts))
            out.extend(Col(f"{c.name}_{p}", values[p], "num") for p in trans.parts)
        return out

    # --- automatic feature engineering (steps that add columns) -------------------
    def date_features(self, trans: Any, cols: list[Col]) -> list[Col]:
        from pycaret.steps.autofe import CYCLES, DATE_PARTS

        b = self.b
        p = trans._params()  # noqa: SLF001
        if p["days_since_latest"]:
            raise refuse_step("Date features", "days since the latest date")
        need = {x for x in (*p["parts"], *p["cyclical"]) if x in DATE_PARTS or x in CYCLES}
        base = {"year", "month", "day", "dayofweek", "hour"} & need
        if "is_weekend" in need:
            base.add("dayofweek")
        out: list[Col] = []
        for c in cols:
            if c.kind != "str":
                raise refuse_step("Date features", f"column {c.name!r} must hold dates as text")
            vals = dict(self.date_parts(c, sorted(base)))
            if "is_weekend" in need:
                dow = vals["dayofweek"]
                vals["is_weekend"] = b.keep_nan(
                    dow, b.cast(b.op("Greater", [dow, b.f(4.5)]), TP.DOUBLE)
                )
            for part in p["parts"]:
                out.append(Col(f"{c.name}_{part}", vals[part], "num"))
            for part in p["cyclical"]:
                rad = b.op(
                    "Div", [b.op("Mul", [vals[part], b.f(2 * math.pi)]), b.f(CYCLES[part])]
                )
                out.append(Col(f"{c.name}_{part}_sin", b.op("Sin", [rad]), "num"))
                out.append(
                    Col(
                        f"{c.name}_{part}_cos",
                        b.op("Sin", [b.op("Add", [rad, b.f(math.pi / 2)])]),
                        "num",
                    )
                )
        return out

    def numeric_combination(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        from pycaret.steps.autofe import pairs

        b = self.b
        table = {c.name: c for c in cols}
        out = list(cols)
        for a_name, z_name in pairs([c.name for c in cols]):
            x, z = table[a_name], table[z_name]
            for op in trans._ops():  # noqa: SLF001
                if op == "ratio":
                    zero = b.op("Equal", [z.t, b.f(0.0)])
                    t = b.where(zero, b.f(math.nan), b.op("Div", [x.t, z.t]))
                    name = f"{x.name}_div_{z.name}"
                elif op == "difference":
                    t, name = b.op("Sub", [x.t, z.t]), f"{x.name}_minus_{z.name}"
                else:
                    t, name = b.op("Mul", [x.t, z.t]), f"{x.name}_times_{z.name}"
                out.append(Col(name, t, "num"))
        return out

    def group_statistics(self, trans: Any, cols: list[Col]) -> list[Col]:
        table = {c.name: c for c in cols}
        by = table[trans.by_]
        stats = trans._stats()  # noqa: SLF001
        out = list(cols)
        if "mean" in stats:
            for v in trans.values_:
                if table[v].kind != "num":
                    raise refuse_step("Group statistics", f"column {v!r} must be numeric")
                t = self._value_lookup(by, trans.means_[v], trans.overall_[v], "Group statistics")
                out.append(Col(f"{v}_mean_by_{trans.by_}", t, "num"))
        if "count" in stats:
            t = self._value_lookup(by, trans.counts_, 0.0, "Group statistics")
            out.append(Col(f"{trans.by_}_count", t, "num"))
        return out

    def numeric_transform(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        out = list(cols)
        for c in cols:
            mag = b.op("Abs", [c.t])
            neg = b.op("Less", [c.t, b.f(0.0)])
            for op in trans._ops():  # noqa: SLF001
                v = (
                    b.op("Log", [b.op("Add", [mag, b.f(1.0)])])
                    if op == "log"
                    else b.op("Sqrt", [mag])
                )
                out.append(Col(f"{c.name}_{op}", b.where(neg, b.op("Neg", [v]), v), "num"))
        return out

    def quantile_binning(self, trans: Any, cols: list[Col]) -> list[Col]:
        self._need_num(trans, cols)
        b = self.b
        out = list(cols)
        for c in cols:
            total = b.f(0.0)
            for edge in trans.edges_.get(c.name, []):
                # bin = number of edges <= value  (np.searchsorted side="right")
                below = b.op("Less", [c.t, b.f(float(edge))])
                total = b.op("Add", [total, b.cast(b.op("Not", [below]), TP.DOUBLE)])
            out.append(Col(f"{c.name}_bin", b.keep_nan(c.t, total), "num"))
        return out

    def missing_indicator(self, trans: Any, cols: list[Col]) -> list[Col]:
        b = self.b
        out = list(cols)
        for c in cols:
            if c.kind == "num":
                miss = b.isnan(c.t)
            else:
                miss = b.flag(c.t, [""])
            out.append(Col(f"{c.name}_was_missing", b.cast(miss, TP.DOUBLE), "num"))
        return out

    def date_parts(self, col: Col, parts: list[str]) -> dict[str, str]:
        """NaN-able double tensors of the requested parts of an ISO-8601 date text."""
        from pycaret_server.exports.onnx_dates import date_parts

        return date_parts(self, col, parts)


def sanitize_inputs(columns: list[dict[str, str]]) -> list[tuple[str, str]]:
    """``[(name, 'num'|'str')]`` from the trial's ``{"name", "dtype"}`` list."""
    numeric = ("int", "float", "bool", "uint")
    return [
        (c["name"], "num" if c["dtype"].lower().startswith(numeric) else "str") for c in columns
    ]


__all__ = [
    "Builder",
    "Col",
    "Compiler",
    "OnnxNotSupportedError",
    "display_name",
    "onnx",
    "refuse_model",
    "sanitize_inputs",
]
