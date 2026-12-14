"""Combination generators for the Studio bug-bash.

``build_all(groups)`` returns a list of :class:`harness.Combo`. Group names:
frames_cls frames_reg frames_feat frames_unsup frames_ts steps_cls steps_reg
step_pairs step_params algos_cls algos_reg algos_unsup algos_ts tuning ensembles
cvgroups kitchen ts_steps
"""

from __future__ import annotations

import itertools
from typing import Any

from frames import FEATURES
from harness import Combo

BASIC = ["num1", "num2"]  # numeric only: raw categoricals are exercised separately
FAST_CLS = ["lr", "dt"]
FAST_REG = ["lr", "dt"]

CLS_ALL = ["lr", "knn", "nb", "dt", "svm", "rbfsvm", "gpc", "mlp", "ridge", "rf", "qda", "ada",
           "gbc", "lda", "et", "dummy"]  # fmt: skip
REG_ALL = ["lr", "lasso", "ridge", "en", "lar", "llar", "omp", "br", "ard", "par", "ransac", "tr",
           "huber", "kr", "svm", "knn", "dt", "rf", "et", "ada", "gbr", "mlp", "dummy"]  # fmt: skip
CLU_ALL = ["kmeans", "ap", "meanshift", "sc", "hclust", "dbscan", "optics", "birch"]
ANO_ALL = ["abod", "cluster", "cof", "iforest", "histogram", "knn", "lof", "svm", "pca", "mcd",
           "sod", "sos"]  # fmt: skip
TS_ALL = ["naive", "grand_means", "polytrend", "arima", "auto_arima", "exp_smooth", "ets", "theta",
          "croston", "lr_cds_dt", "en_cds_dt", "ridge_cds_dt", "lasso_cds_dt", "llar_cds_dt",
          "br_cds_dt", "huber_cds_dt", "omp_cds_dt", "knn_cds_dt", "dt_cds_dt", "rf_cds_dt",
          "et_cds_dt", "gbr_cds_dt", "ada_cds_dt"]  # fmt: skip

STEP_TYPES = [
    "date_extraction", "cyclical_encoding", "pca", "low_variance_removal", "correlation_removal",
    "feature_selection", "one_hot_encoding", "ordinal_encoding", "label_encoding",
    "frequency_encoding", "target_encoding", "binary_encoding", "imputation", "winsorization",
    "outlier_treatment", "standard_scaler", "minmax_scaler", "robust_scaler", "maxabs_scaler",
    "normalizer", "quantile_transformer", "power_transformer", "log_transform", "drop_columns",
    "rename_columns", "change_dtype", "tfidf", "bag_of_words", "svd_text_features",
    "sentence_embeddings", "embeddings",
]  # fmt: skip
STEP_PARAMS: dict[str, dict[str, Any]] = {
    "rename_columns": {"mapping": {}},
    "change_dtype": {"dtype": "str"},
    "date_extraction": {"parts": ["year", "month", "day", "dayofweek"]},
}
COLKINDS = ["num1", "num_miss", "int_cnt", "cat_low", "cat_high", "cat_miss", "flag", "date",
            "datetime", "text", "allnull", "const", "const_cat", "num_as_str", "inf_num"]  # fmt: skip

_n = itertools.count()


def _id(group: str, *bits: Any) -> str:
    return f"{group}-" + "-".join(str(b).replace(" ", "_") for b in bits)


def prof(task_target: str | None, features: list[str], n: int = 120, **kw: Any) -> dict:
    d = {"n": n, "seed": 0, "features": features, "target": task_target, "target_name": "y"}
    d.update(kw)
    return d


def step(stype: str, columns: list[str], params: dict | None = None, sid: str | None = None) -> dict:
    return {
        "id": sid or f"s{next(_n)}", "type": stype, "columns": columns,
        "params": dict(STEP_PARAMS.get(stype, {}) if params is None else params), "enabled": True,
    }  # fmt: skip


def M(*ids: str, tuning: dict | None = None) -> list[dict]:
    return [{"id": i, **({"tuning": tuning} if tuning else {})} for i in ids]


def _uniq(features: list[str]) -> list[str]:
    return list(dict.fromkeys(features))


# ------------------------------------------------------------------ groups


def frames_cls() -> list[Combo]:
    out = []
    for tgt in ["bin", "multi", "str_bin", "str_multi", "imbalanced", "one_sample",
                "target_missing", "target_allnull", "target_const", "bin_bool", "reg_int"]:  # fmt: skip
        for m in FAST_CLS:
            out.append(Combo(_id("fc", tgt, m), "frames_cls", "classification",
                             prof(tgt, BASIC), models=M(m), explain=(m == "lr"), finalize=(m == "lr")))  # fmt: skip
    for n in (8, 12, 20, 40):
        for tgt in ("bin", "multi", "imbalanced"):
            for m in FAST_CLS:
                out.append(Combo(_id("fc-tiny", n, tgt, m), "frames_cls", "classification",
                                 prof(tgt, BASIC, n=n), models=M(m)))  # fmt: skip
    for m in FAST_CLS:
        out.append(Combo(_id("fc-rawcat", m), "frames_cls", "classification", prof("bin", ["num1", "cat_low"]), models=M(m)))  # fmt: skip
    out.append(Combo("fc-nofeatures", "frames_cls", "classification", prof("bin", []), models=M("lr")))  # fmt: skip
    out.append(Combo("fc-onecol", "frames_cls", "classification", prof("bin", ["num1"]), models=M("lr")))  # fmt: skip
    out.append(Combo("fc-500", "frames_cls", "classification", prof("bin", BASIC, n=500), models=M("lr", "dt")))  # fmt: skip
    return out


def frames_reg() -> list[Combo]:
    out = []
    for tgt in ["reg", "reg_int", "reg_missing", "reg_const", "target_allnull", "bin", "str_bin"]:
        for m in FAST_REG:
            out.append(Combo(_id("fr", tgt, m), "frames_reg", "regression", prof(tgt, BASIC),
                             models=M(m), explain=(m == "lr"), finalize=(m == "lr")))  # fmt: skip
    for n in (8, 12, 20):
        for m in FAST_REG:
            out.append(Combo(_id("fr-tiny", n, m), "frames_reg", "regression", prof("reg", BASIC, n=n), models=M(m)))  # fmt: skip
    return out


def frames_feat() -> list[Combo]:
    """Every raw feature kind, no steps, supervised (cls + reg) and unsupervised."""
    out = []
    feats = ["cat_high", "cat_rare", "cat_miss", "flag", "flag_miss", "date", "datetime", "text",
             "allnull", "const", "const_cat", "num_dup", "weird name (%)", "num_as_str",
             "neg_num", "huge_num", "inf_num", "num_miss", "int_cnt"]  # fmt: skip
    for f in feats:
        for task, tgt, m in (("classification", "bin", "lr"), ("classification", "bin", "dt"),
                              ("regression", "reg", "lr"), ("regression", "reg", "dt")):  # fmt: skip
            out.append(Combo(_id("ff", task[:3], m, f), "frames_feat", task,
                             prof(tgt, _uniq(["num1", f])), models=M(m), finalize=(m == "lr")))  # fmt: skip
    return out


def frames_unsup() -> list[Combo]:
    out = []
    feats = ["cat_low", "cat_high", "cat_miss", "flag", "date", "text", "allnull", "const",
             "num_miss", "const_cat", "inf_num", "num_as_str"]  # fmt: skip
    for task, m in (("clustering", "kmeans"), ("anomaly", "iforest")):
        for f in [None, *feats]:
            fs = ["num1", "num2"] + ([f] if f else [])
            out.append(Combo(_id("fu", task[:3], f or "plain"), "frames_unsup", task,
                             prof(None, _uniq(fs)), models=M(m)))  # fmt: skip
        for n in (6, 12, 30):
            out.append(Combo(_id("fu-tiny", task[:3], n), "frames_unsup", task,
                             prof(None, ["num1", "num2"], n=n), models=M(m)))  # fmt: skip
        out.append(Combo(_id("fu-onecol", task[:3]), "frames_unsup", task, prof(None, ["num1"]), models=M(m)))  # fmt: skip
    return out


def frames_ts() -> list[Combo]:
    out = []
    for shape in ["ok", "no_date", "const", "missing", "dup_dates", "unsorted", "neg", "str_target"]:
        for m in ("naive", "ets", "arima"):
            out.append(Combo(_id("ft", shape, m), "frames_ts", "time_series",
                             prof("ts", [], n=60, ts_shape=shape), models=M(m),
                             forecast={"fh": 3, "fold": 2}))  # fmt: skip
    for n in (6, 10, 14, 24):
        out.append(Combo(_id("ft-tiny", n), "frames_ts", "time_series", prof("ts", [], n=n), models=M("naive", "ets"),
                         forecast={"fh": 3, "fold": 2}))  # fmt: skip
    for f in ("cat_low", "num2", "text", "flag", "allnull", "num_miss", "date"):
        out.append(Combo(_id("ft-exo", f), "frames_ts", "time_series",
                         prof("ts", [f], n=60), models=M("naive", "lr_cds_dt"), forecast={"fh": 3, "fold": 2}))  # fmt: skip
    out.append(Combo("ft-bigfh", "frames_ts", "time_series", prof("ts", [], n=30), models=M("naive"), forecast={"fh": 40, "fold": 3}))  # fmt: skip
    out.append(Combo("ft-datecol-bad", "frames_ts", "time_series", prof("ts", [], n=40), models=M("naive"),
                     forecast={"fh": 3, "fold": 2, "date_column": "nope"}))  # fmt: skip
    return out


def _step_cases(kinds: list[str]) -> list[tuple[str, str]]:
    return [(s, k) for s in STEP_TYPES for k in kinds]


def steps_cls() -> list[Combo]:
    out = []
    for s, col in _step_cases(COLKINDS):
        feats = _uniq(["num1", "num2", col])
        out.append(Combo(_id("sc", s, col), "steps_cls", "classification", prof("bin", feats),
                         steps=[step(s, [col])], models=M("dt"), predict=True))  # fmt: skip
    for s in STEP_TYPES:  # empty column selection (the 2026-11-22 prod shape)
        out.append(Combo(_id("sc-empty", s), "steps_cls", "classification", prof("bin", BASIC),
                         steps=[step(s, [])], models=M("dt")))  # fmt: skip
    for s in STEP_TYPES:  # a column that does not exist
        out.append(Combo(_id("sc-missingcol", s), "steps_cls", "classification", prof("bin", BASIC),
                         steps=[step(s, ["no_such_col"])], models=M("dt")))  # fmt: skip
    return out


def steps_reg() -> list[Combo]:
    out = []
    for s in STEP_TYPES:
        for col in ("num1", "cat_low", "num_miss", "date", "text"):
            feats = _uniq(["num1", "num2", col])
            out.append(Combo(_id("sr", s, col), "steps_reg", "regression", prof("reg", feats),
                             steps=[step(s, [col])], models=M("lr"), finalize=False))  # fmt: skip
    return out


def step_params() -> list[Combo]:
    """Edge parameters of single steps."""
    c: list[Combo] = []

    def add(name, steps, feats, task="classification", tgt="bin", m="dt", n=120, **kw):
        c.append(Combo(_id("sp", name), "step_params", task, prof(tgt, feats, n=n),
                       steps=steps, models=M(m), **kw))  # fmt: skip

    f2 = ["num1", "num2"]
    add("pca-too-many", [step("pca", ["num1", "num2"], {"n_components": 10})], f2)
    add("pca-zero", [step("pca", ["num1", "num2"], {"n_components": 0})], f2)
    add("pca-float", [step("pca", ["num1", "num2"], {"n_components": 0.9})], f2)
    add("pca-nan", [step("pca", ["num1", "num_miss"], {"n_components": 1})], ["num1", "num_miss"])
    add("pca-one-col", [step("pca", ["num1"], {"n_components": 1})], ["num1", "cat_low"])
    add("pca-str", [step("pca", ["num1", "num2"], {"n_components": "two"})], f2)
    add("svd-too-many", [step("svd_text_features", ["text"], {"n_components": 500})], ["num1", "text"])
    add("tfidf-maxfeat-0", [step("tfidf", ["text"], {"max_features": 0})], ["num1", "text"])
    add("tfidf-neg", [step("tfidf", ["text"], {"max_features": -5})], ["num1", "text"])
    add("tfidf-allnull", [step("tfidf", ["allnull"], {"max_features": 10})], ["num1", "allnull"])
    add("tfidf-const", [step("tfidf", ["const_cat"], {"max_features": 10})], ["num1", "const_cat"])
    add("tfidf-twocols", [step("tfidf", ["text", "cat_low"], {"max_features": 10})], ["num1", "text", "cat_low"])
    add("bow-twocols", [step("bag_of_words", ["text", "cat_low"], {})], ["num1", "text", "cat_low"])
    add("power-boxcox-neg", [step("power_transformer", ["neg_num"], {"method": "box-cox"})], ["num1", "neg_num"])
    add("power-boxcox-pos", [step("power_transformer", ["num2"], {"method": "box-cox"})], ["num1", "num2"])
    add("power-bad-method", [step("power_transformer", ["num1"], {"method": "bogus"})], ["num1"])
    add("log-neg", [step("log_transform", ["neg_num"])], ["num1", "neg_num"])
    add("log-zero", [step("log_transform", ["int_cnt"])], ["num1", "int_cnt"])
    add("log-nan", [step("log_transform", ["num_miss"])], ["num1", "num_miss"])
    add("impute-mean-cat", [step("imputation", ["cat_miss"], {"strategy": "mean"})], ["num1", "cat_miss"])
    add("impute-median-cat", [step("imputation", ["cat_miss"], {"strategy": "median"})], ["num1", "cat_miss"])
    add("impute-mode-cat", [step("imputation", ["cat_miss"], {"strategy": "most_frequent"})], ["num1", "cat_miss"])
    add("impute-const-num", [step("imputation", ["num_miss"], {"strategy": "constant", "fill_value": 0})], ["num1", "num_miss"])
    add("impute-const-nofill", [step("imputation", ["num_miss"], {"strategy": "constant"})], ["num1", "num_miss"])
    add("impute-const-strfill-num", [step("imputation", ["num_miss"], {"strategy": "constant", "fill_value": "x"})], ["num1", "num_miss"])
    add("impute-bad-strategy", [step("imputation", ["num_miss"], {"strategy": "bogus"})], ["num1", "num_miss"])
    add("impute-allnull", [step("imputation", ["allnull"], {"strategy": "mean"})], ["num1", "allnull"])
    add("impute-both-types", [step("imputation", ["num_miss", "cat_miss"], {"strategy": "mean"})], ["num1", "num_miss", "cat_miss"])
    add("winsor-0", [step("winsorization", ["num1"], {"limits": 0})], ["num1"])
    add("winsor-0.6", [step("winsorization", ["num1"], {"limits": 0.6})], ["num1"])
    add("winsor-neg", [step("winsorization", ["num1"], {"limits": -1})], ["num1"])
    add("winsor-nan", [step("winsorization", ["num_miss"], {"limits": 0.05})], ["num1", "num_miss"])
    add("outlier-bad-method", [step("outlier_treatment", ["num1"], {"method": "bogus"})], ["num1"])
    for meth in ("clip", "remove", "drop", "iqr", "zscore", "median", "nan"):
        add(f"outlier-{meth}", [step("outlier_treatment", ["num1"], {"method": meth})], ["num1", "cat_low"])
    add("corr-thr-0", [step("correlation_removal", ["num1", "num2"], {"threshold": 0})], f2)
    add("corr-thr-2", [step("correlation_removal", ["num1", "num2"], {"threshold": 2})], f2)
    add("corr-dup-cols", [step("correlation_removal", ["num1", "num1.1"], {"threshold": 0.9})], ["num1", "num_dup"])
    add("lowvar-thr-neg", [step("low_variance_removal", ["num1", "const"], {"threshold": -1})], ["num1", "const"])
    add("lowvar-all-removed", [step("low_variance_removal", ["const"], {"threshold": 0.5})], ["const", "cat_low"])
    add("featsel-1col", [step("feature_selection", ["num1"], {})], ["num1", "cat_low"])
    add("featsel-const", [step("feature_selection", ["const", "num1"], {})], ["num1", "const"])
    add("rename-collide", [step("rename_columns", ["num1"], {"mapping": {"num1": "num2"}})], ["num1", "num2"])
    add("rename-to-target", [step("rename_columns", ["num1"], {"mapping": {"num1": "y"}})], ["num1", "num2"])
    add("rename-from-target", [step("rename_columns", ["num1"], {"mapping": {"y": "z"}})], ["num1", "num2"])
    add("rename-empty-name", [step("rename_columns", ["num1"], {"mapping": {"num1": ""}})], ["num1", "num2"])
    add("rename-ok", [step("rename_columns", ["num1"], {"mapping": {"num1": "renamed"}})], ["num1", "num2"])
    add("rename-nonstr", [step("rename_columns", ["num1"], {"mapping": {"num1": 5}})], ["num1", "num2"])
    add("drop-all", [step("drop_columns", ["num1", "num2", "cat_low"])], f2)
    add("drop-target", [step("drop_columns", ["y"])], f2)
    add("drop-twice", [step("drop_columns", ["num1"]), step("drop_columns", ["num1"])], f2)
    add("dtype-int-text", [step("change_dtype", ["text"], {"dtype": "int"})], ["num1", "text"])
    add("dtype-int-cat", [step("change_dtype", ["cat_low"], {"dtype": "int"})], ["num1", "cat_low"])
    add("dtype-float-str", [step("change_dtype", ["num_as_str"], {"dtype": "float"})], ["num1", "num_as_str"])
    add("dtype-category", [step("change_dtype", ["cat_low"], {"dtype": "category"})], ["num1", "cat_low"])
    add("dtype-datetime", [step("change_dtype", ["date"], {"dtype": "datetime64[ns]"})], ["num1", "date"])
    add("dtype-bool", [step("change_dtype", ["num1"], {"dtype": "bool"})], ["num1", "num2"])
    add("dtype-bogus", [step("change_dtype", ["num1"], {"dtype": "bogus"})], ["num1", "num2"])
    add("dtype-int-nan", [step("change_dtype", ["num_miss"], {"dtype": "int"})], ["num1", "num_miss"])
    add("dateext-bad-part", [step("date_extraction", ["date"], {"parts": ["century"]})], ["num1", "date"])
    add("dateext-empty-parts", [step("date_extraction", ["date"], {"parts": []})], ["num1", "date"])
    add("dateext-nonparts", [step("date_extraction", ["date"], {"parts": "year"})], ["num1", "date"])
    add("dateext-unparsable", [step("date_extraction", ["cat_low"], {"parts": ["year"]})], ["num1", "cat_low"])
    add("dateext-twocols", [step("date_extraction", ["date", "datetime"], {"parts": ["year", "hour"]})], ["num1", "date", "datetime"])
    add("cyc-period-0", [step("cyclical_encoding", ["int_cnt"], {"period": 0})], ["num1", "int_cnt"])
    add("cyc-period-neg", [step("cyclical_encoding", ["int_cnt"], {"period": -3})], ["num1", "int_cnt"])
    add("cyc-nan", [step("cyclical_encoding", ["num_miss"], {"period": 12})], ["num1", "num_miss"])
    add("te-smooth-neg", [step("target_encoding", ["cat_low"], {"smoothing": -1})], ["num1", "cat_low"])
    add("te-smooth-0", [step("target_encoding", ["cat_low"], {"smoothing": 0})], ["num1", "cat_low"])
    add("te-regression", [step("target_encoding", ["cat_high"])], ["num1", "cat_high"], task="regression", tgt="reg", m="lr")
    add("te-multiclass", [step("target_encoding", ["cat_high"])], ["num1", "cat_high"], tgt="multi")
    add("te-strlabels", [step("target_encoding", ["cat_low"])], ["num1", "cat_low"], tgt="str_multi")
    add("te-target-missing", [step("target_encoding", ["cat_low"])], ["num1", "cat_low"], tgt="target_missing")
    add("te-tiny", [step("target_encoding", ["cat_high"])], ["num1", "cat_high"], n=12)
    add("ohe-highcard", [step("one_hot_encoding", ["cat_high"])], ["num1", "cat_high"], n=300)
    add("ohe-rare", [step("one_hot_encoding", ["cat_rare"])], ["num1", "cat_rare"])
    add("ohe-twice", [step("one_hot_encoding", ["cat_low"]), step("one_hot_encoding", ["cat_low"])], ["num1", "cat_low"])
    add("ohe-unseen-finalize", [step("one_hot_encoding", ["cat_low", "cat_miss"])], ["num1", "cat_low", "cat_miss"], m="lr", finalize=True)
    add("ord-unseen-finalize", [step("ordinal_encoding", ["cat_low", "cat_miss"])], ["num1", "cat_low", "cat_miss"], m="lr", finalize=True)
    add("label-unseen-finalize", [step("label_encoding", ["cat_low", "cat_miss"])], ["num1", "cat_low", "cat_miss"], m="lr", finalize=True)
    add("freq-unseen-finalize", [step("frequency_encoding", ["cat_low", "cat_miss"])], ["num1", "cat_low", "cat_miss"], m="lr", finalize=True)
    add("bin-unseen-finalize", [step("binary_encoding", ["cat_low", "cat_miss"])], ["num1", "cat_low", "cat_miss"], m="lr", finalize=True)
    add("te-unseen-finalize", [step("target_encoding", ["cat_low", "cat_miss"])], ["num1", "cat_low", "cat_miss"], m="lr", finalize=True)
    add("step-disabled", [{**step("standard_scaler", ["cat_low"]), "enabled": False}], f2)
    add("step-unknown-type", [step("bogus_step", ["num1"])], f2)
    add("step-no-id", [{"type": "standard_scaler", "columns": ["num1"]}], f2)
    add("step-params-none", [{**step("standard_scaler", ["num1"]), "params": None}], f2)
    add("step-dup-ids", [step("standard_scaler", ["num1"], sid="x"), step("minmax_scaler", ["num2"], sid="x")], f2)
    add("step-colname-weird", [step("standard_scaler", ["weird name (%)"])], ["num1", "weird name (%)"])
    add("step-dupheader", [step("standard_scaler", ["num1.1"])], ["num1", "num_dup"])
    add("step-dupheader-orig", [step("standard_scaler", ["num1"])], ["num1", "num_dup"])
    add("scaler-on-target", [step("standard_scaler", ["y"])], f2)
    add("ohe-on-target", [step("one_hot_encoding", ["y"])], f2)
    add("encode-target-str", [step("label_encoding", ["y"])], f2, tgt="str_bin")
    add("sentemb-unavailable", [step("sentence_embeddings", ["text"], {})], ["num1", "text"])
    return c


def step_pairs() -> list[Combo]:
    out: list[Combo] = []

    def add(name, steps, feats, task="classification", tgt="bin", m="dt", **kw):
        out.append(Combo(_id("pr", name), "step_pairs", task, prof(tgt, feats), steps=steps,
                         models=M(m), **kw))  # fmt: skip

    for task, tgt, m in (("classification", "bin", "lr"), ("regression", "reg", "lr")):
        t = task[:3]
        add(f"{t}-imp-scale", [step("imputation", ["num_miss"], {"strategy": "mean"}), step("standard_scaler", ["num_miss"])], ["num1", "num_miss"], task, tgt, m)
        add(f"{t}-imp-cat-ohe", [step("imputation", ["cat_miss"], {"strategy": "most_frequent"}), step("one_hot_encoding", ["cat_miss"])], ["num1", "cat_miss"], task, tgt, m)
        add(f"{t}-ohe-scale-same", [step("one_hot_encoding", ["cat_low"]), step("standard_scaler", ["cat_low"])], ["num1", "cat_low"], task, tgt, m)
        add(f"{t}-ohe-scale-all", [step("one_hot_encoding", ["cat_low"]), step("standard_scaler", ["num1", "num2"])], ["num1", "num2", "cat_low"], task, tgt, m)
        add(f"{t}-ohe-pca", [step("one_hot_encoding", ["cat_low"]), step("pca", ["num1", "num2"], {"n_components": 2})], ["num1", "num2", "cat_low"], task, tgt, m)
        add(f"{t}-ord-scale-same", [step("ordinal_encoding", ["cat_low"]), step("minmax_scaler", ["cat_low"])], ["num1", "cat_low"], task, tgt, m)
        add(f"{t}-freq-power", [step("frequency_encoding", ["cat_high"]), step("power_transformer", ["cat_high"])], ["num1", "cat_high"], task, tgt, m)
        add(f"{t}-te-scale-same", [step("target_encoding", ["cat_low"]), step("standard_scaler", ["cat_low"])], ["num1", "cat_low"], task, tgt, m)
        add(f"{t}-date-then-scale", [step("date_extraction", ["date"], {"parts": ["year", "month"]}), step("standard_scaler", ["num1", "num2"])], ["num1", "num2", "date"], task, tgt, m)
        add(f"{t}-date-then-cyc", [step("date_extraction", ["date"], {"parts": ["month", "day"]}), step("cyclical_encoding", ["date_month"])], ["num1", "date"], task, tgt, m)
        add(f"{t}-tfidf-svd", [step("tfidf", ["text"], {"max_features": 20}), step("pca", ["num1"], {"n_components": 1})], ["num1", "text"], task, tgt, m)
        add(f"{t}-bow-lowvar", [step("bag_of_words", ["text"], {"max_features": 20}), step("low_variance_removal", ["num1"])], ["num1", "text"], task, tgt, m)
        add(f"{t}-drop-then-use", [step("drop_columns", ["num2"]), step("standard_scaler", ["num2"])], ["num1", "num2"], task, tgt, m)
        add(f"{t}-rename-then-use-old", [step("rename_columns", ["num2"], {"mapping": {"num2": "n2"}}), step("standard_scaler", ["num2"])], ["num1", "num2"], task, tgt, m)
        add(f"{t}-rename-then-use-new", [step("rename_columns", ["num2"], {"mapping": {"num2": "n2"}}), step("standard_scaler", ["n2"])], ["num1", "num2"], task, tgt, m)
        add(f"{t}-outlier-log", [step("outlier_treatment", ["num2"], {"method": "clip"}), step("log_transform", ["num2"])], ["num1", "num2"], task, tgt, m)
        add(f"{t}-binary-corr", [step("binary_encoding", ["cat_high"]), step("correlation_removal", ["num1", "num2"])], ["num1", "num2", "cat_high"], task, tgt, m)
        add(f"{t}-ohe-lowvar-feat", [step("one_hot_encoding", ["cat_low"]), step("low_variance_removal", ["num1", "num2"]), step("feature_selection", ["num1", "num2"])], ["num1", "num2", "cat_low"], task, tgt, m)
        add(f"{t}-dup-scaler", [step("standard_scaler", ["num1"]), step("standard_scaler", ["num1"])], ["num1", "num2"], task, tgt, m)
        add(f"{t}-scale-diff-same-col", [step("standard_scaler", ["num1"]), step("minmax_scaler", ["num1"]), step("robust_scaler", ["num1"])], ["num1", "num2"], task, tgt, m)
        add(f"{t}-imp-after-ohe", [step("one_hot_encoding", ["cat_miss"]), step("imputation", ["cat_miss"], {"strategy": "mean"})], ["num1", "cat_miss"], task, tgt, m)
        add(f"{t}-kitchen", [step("imputation", ["num_miss"], {"strategy": "median"}), step("date_extraction", ["date"]), step("one_hot_encoding", ["cat_low"]), step("target_encoding", ["cat_high"]), step("tfidf", ["text"], {"max_features": 10}), step("standard_scaler", ["num1", "num_miss"]), step("pca", ["num2"], {"n_components": 1})], ["num1", "num2", "num_miss", "cat_low", "cat_high", "date", "text"], task, tgt, m, finalize=True)
    # ordering with unsupervised / strings
    add("str-multi-ohe-te", [step("one_hot_encoding", ["cat_low"]), step("target_encoding", ["cat_high"])], ["num1", "cat_low", "cat_high"], tgt="str_multi")
    add("imbalanced-te", [step("target_encoding", ["cat_high"])], ["num1", "cat_high"], tgt="imbalanced")
    add("one-sample-ohe", [step("one_hot_encoding", ["cat_low"])], ["num1", "cat_low"], tgt="one_sample")
    add("tiny-ohe-scale", [step("one_hot_encoding", ["cat_low"]), step("standard_scaler", ["num1"])], ["num1", "cat_low"])
    for task, m in (("clustering", "kmeans"), ("anomaly", "iforest")):
        t = task[:3]
        add(f"{t}-scale", [step("standard_scaler", ["num1", "num2"])], ["num1", "num2"], task, None, m)
        add(f"{t}-ohe", [step("one_hot_encoding", ["cat_low"])], ["num1", "num2", "cat_low"], task, None, m)
        add(f"{t}-imp", [step("imputation", ["num_miss"], {"strategy": "mean"})], ["num1", "num_miss"], task, None, m)
        add(f"{t}-pca", [step("pca", ["num1", "num2"], {"n_components": 1})], ["num1", "num2"], task, None, m)
        add(f"{t}-date", [step("date_extraction", ["date"])], ["num1", "date"], task, None, m)
        add(f"{t}-tfidf", [step("tfidf", ["text"], {"max_features": 10})], ["num1", "text"], task, None, m)
        add(f"{t}-te", [step("target_encoding", ["cat_low"])], ["num1", "cat_low"], task, None, m)
        add(f"{t}-scale-cat", [step("standard_scaler", ["cat_low"])], ["num1", "cat_low"], task, None, m)
        add(f"{t}-allnull-drop", [step("drop_columns", ["allnull"])], ["num1", "allnull"], task, None, m)
    return out


def _algo_group(group, task, tgt, ids, feats, extra=None):
    out = []
    for m in ids:
        kw = extra or {}
        out.append(Combo(_id(group, m), group, task, prof(tgt, feats), models=M(m), finalize=task in ("classification", "regression") and m in ("lr", "dt", "rf"), **kw))  # fmt: skip
    return out


def algos_cls() -> list[Combo]:
    out = _algo_group("algos_cls", "classification", "bin", CLS_ALL, ["num1", "num2"])
    out += _algo_group("algos_cls_multi", "classification", "str_multi", CLS_ALL, ["num1", "num2", "cat_low"])
    return out


def algos_reg() -> list[Combo]:
    out = _algo_group("algos_reg", "regression", "reg", REG_ALL, ["num1", "num2"])
    out += _algo_group("algos_reg_int", "regression", "reg_int", ["lr", "ridge", "dt", "kr", "svm", "ransac", "tr"], ["num1", "num2"])
    return out


def algos_unsup() -> list[Combo]:
    out = _algo_group("algos_clu", "clustering", None, CLU_ALL, ["num1", "num2", "cat_low"])
    out += _algo_group("algos_ano", "anomaly", None, ANO_ALL, ["num1", "num2", "cat_low"])
    out += _algo_group("algos_clu_num", "clustering", None, CLU_ALL, ["num1", "num2"])
    out += _algo_group("algos_ano_num", "anomaly", None, ANO_ALL, ["num1", "num2"])
    return out


def algos_ts() -> list[Combo]:
    out = []
    for m in TS_ALL:
        out.append(Combo(_id("algos_ts", m), "algos_ts", "time_series", prof("ts", [], n=60), models=M(m), forecast={"fh": 3, "fold": 2}))  # fmt: skip
    return out


def tuning() -> list[Combo]:
    out = []
    methods = [
        ("random", {"method": "random", "n_iter": 3, "folds": 2}),
        ("grid", {"method": "grid", "folds": 2}),
        ("optuna", {"method": "optuna", "n_trials": 3, "timeout": 20, "folds": 2}),
    ]
    for task, tgt, ids in (("classification", "bin", ["lr", "dt", "knn", "nb", "ridge", "lda", "qda", "svm", "rf", "et", "ada", "gbc", "mlp", "rbfsvm", "gpc"]),
                           ("regression", "reg", ["lr", "lasso", "ridge", "en", "lar", "omp", "br", "ard", "par", "huber", "svm", "knn", "dt", "rf", "ada", "gbr", "kr", "ransac", "tr", "llar", "et", "mlp"])):  # fmt: skip
        for m in ids:
            for name, tun in methods:
                if name == "optuna" and m not in ("lr", "dt", "ridge", "knn", "rf", "svm"):
                    continue
                if name == "grid" and m in ("rf", "et", "ada", "gbc", "gbr", "mlp"):
                    pass  # large grids on purpose: expect a clean refusal
                out.append(Combo(_id("tu", task[:3], m, name), "tuning", task, prof(tgt, ["num1", "num2"], n=100), models=M(m, tuning=tun)))  # fmt: skip
    # edge tuning
    base = prof("bin", ["num1", "num2"], n=100)
    for name, tun in {
        "iter-0": {"method": "random", "n_iter": 0, "folds": 2}, "iter-big": {"method": "random", "n_iter": 5000, "folds": 2},
        "folds-1": {"method": "random", "n_iter": 2, "folds": 1}, "folds-50": {"method": "random", "n_iter": 2, "folds": 50},
        "folds-str": {"method": "random", "n_iter": 2, "folds": "3"}, "method-bogus": {"method": "bogus"},
        "none": {"method": "none"}, "iter-float": {"method": "random", "n_iter": 2.5, "folds": 2},
        "folds-gt-rows": {"method": "random", "n_iter": 2, "folds": 10},
    }.items():
        out.append(Combo(_id("tu-edge", name), "tuning", "classification", base, models=M("dt", tuning=tun)))  # fmt: skip
    out.append(Combo("tu-edge-tiny-n", "tuning", "classification", prof("bin", BASIC, n=20), models=M("dt", tuning={"method": "random", "n_iter": 2, "folds": 5})))  # fmt: skip
    out.append(Combo("tu-edge-imbalanced", "tuning", "classification", prof("imbalanced", BASIC, n=100), models=M("lr", tuning={"method": "random", "n_iter": 2, "folds": 5})))  # fmt: skip
    out.append(Combo("tu-edge-onesample", "tuning", "classification", prof("one_sample", BASIC, n=100), models=M("lr", tuning={"method": "random", "n_iter": 2, "folds": 3})))  # fmt: skip
    out.append(Combo("tu-edge-strlabels", "tuning", "classification", prof("str_multi", BASIC, n=100), models=M("lr", tuning={"method": "random", "n_iter": 2, "folds": 3})))  # fmt: skip
    out.append(Combo("tu-edge-dummy", "tuning", "classification", base, models=M("dummy", tuning={"method": "random", "n_iter": 2, "folds": 2})))  # fmt: skip
    out.append(Combo("tu-edge-manual-fixed", "tuning", "classification", base, models=[{"id": "dt", "mode": "manual", "params": {"max_depth": 3}, "tuning": {"method": "random", "n_iter": 2, "folds": 2}}]))  # fmt: skip
    out.append(Combo("tu-edge-manual-badparam", "tuning", "classification", base, models=[{"id": "dt", "mode": "manual", "params": {"bogus": 3}}]))  # fmt: skip
    out.append(Combo("tu-edge-manual-badvalue", "tuning", "classification", base, models=[{"id": "dt", "mode": "manual", "params": {"max_depth": -4}}]))  # fmt: skip
    out.append(Combo("tu-edge-manual-badvalue2", "tuning", "classification", base, models=[{"id": "knn", "mode": "manual", "params": {"n_neighbors": 5000}}]))  # fmt: skip
    out.append(Combo("tu-edge-unknown-model", "tuning", "classification", base, models=M("bogus_model")))
    out.append(Combo("tu-edge-reg-model-in-cls", "tuning", "classification", base, models=M("lasso")))
    out.append(Combo("tu-edge-dup-model", "tuning", "classification", base, models=M("lr", "lr")))
    for task, tgt, m in (("clustering", None, "kmeans"), ("anomaly", None, "iforest")):
        out.append(Combo(_id("tu-unsup", task), "tuning", task, prof(tgt, ["num1", "num2"]), models=M(m, tuning={"method": "random", "n_iter": 2, "folds": 2})))  # fmt: skip
    out.append(Combo("tu-ts", "tuning", "time_series", prof("ts", [], n=60), models=M("ets", tuning={"method": "random", "n_iter": 2, "folds": 2}), forecast={"fh": 3, "fold": 2}))  # fmt: skip
    out.append(Combo("tu-multi-models", "tuning", "classification", base, models=[{"id": "lr", "tuning": {"method": "random", "n_iter": 2, "folds": 2}}, {"id": "dt", "tuning": {"method": "grid", "folds": 2}}, {"id": "nb"}]))  # fmt: skip
    return out


def ensembles() -> list[Combo]:
    out = []
    E = lambda kind, **kw: {"kind": kind, **kw}  # noqa: E731
    cls_feats = ["num1", "num2"]
    for tgt in ("bin", "multi", "str_bin", "imbalanced"):
        for name, e in (("blend-auto", E("blend")), ("blend-hard", E("blend", method="hard")), ("blend-soft", E("blend", method="soft")), ("stack", E("stack")), ("stack-dt", E("stack", meta_learner="dt"))):  # fmt: skip
            out.append(Combo(_id("en-cls", tgt, name), "ensembles", "classification", prof(tgt, cls_feats), models=M("lr", "dt", "knn"), ensemble=e))  # fmt: skip
    for name, e in (("blend-soft-svm", E("blend", method="soft")), ("blend-auto-svm", E("blend")), ("stack-svm", E("stack"))):
        out.append(Combo(_id("en-cls-nosoft", name), "ensembles", "classification", prof("bin", cls_feats), models=M("lr", "svm"), ensemble=e))  # fmt: skip
    for name, e in (("blend-avg", E("blend", method="average")), ("blend-auto", E("blend")), ("stack", E("stack")), ("stack-ridge", E("stack", meta_learner="ridge")), ("blend-soft", E("blend", method="soft")), ("stack-bogus-meta", E("stack", meta_learner="bogus"))):  # fmt: skip
        out.append(Combo(_id("en-reg", name), "ensembles", "regression", prof("reg", cls_feats), models=M("lr", "dt", "ridge"), ensemble=e))  # fmt: skip
    out.append(Combo("en-one-member", "ensembles", "classification", prof("bin", cls_feats), models=M("lr"), ensemble=E("blend")))  # fmt: skip
    out.append(Combo("en-with-dummy", "ensembles", "classification", prof("bin", cls_feats), models=M("lr", "dummy"), ensemble=E("blend")))  # fmt: skip
    out.append(Combo("en-with-tuned", "ensembles", "classification", prof("bin", cls_feats), models=[{"id": "lr", "tuning": {"method": "random", "n_iter": 2, "folds": 2}}, {"id": "dt"}], ensemble=E("stack")))  # fmt: skip
    out.append(Combo("en-with-steps", "ensembles", "classification", prof("bin", ["num1", "cat_low", "cat_high", "date"]), steps=[step("one_hot_encoding", ["cat_low"]), step("target_encoding", ["cat_high"]), step("date_extraction", ["date"]), step("standard_scaler", ["num1"])], models=M("lr", "dt"), ensemble=E("stack"), finalize=False))  # fmt: skip
    out.append(Combo("en-with-steps-unseen-blend", "ensembles", "classification", prof("bin", ["num1", "cat_low", "cat_high"]), steps=[step("ordinal_encoding", ["cat_low"]), step("frequency_encoding", ["cat_high"])], models=M("lr", "dt"), ensemble=E("blend")))  # fmt: skip
    out.append(Combo("en-groupcv", "ensembles", "classification", prof("bin", ["num1", "num2", "cat_low"], n=120), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, models=M("lr", "dt"), ensemble=E("blend")))  # fmt: skip
    out.append(Combo("en-groupcv-reg-stack", "ensembles", "regression", prof("reg", ["num1", "num2", "cat_low"], n=120), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, models=M("lr", "dt"), ensemble=E("stack")))  # fmt: skip
    out.append(Combo("en-tiny", "ensembles", "classification", prof("bin", cls_feats, n=20), models=M("lr", "dt"), ensemble=E("stack")))  # fmt: skip
    out.append(Combo("en-onesample-stack", "ensembles", "classification", prof("one_sample", cls_feats), models=M("lr", "dt"), ensemble=E("stack")))  # fmt: skip
    out.append(Combo("en-cluster", "ensembles", "clustering", prof(None, ["num1", "num2"]), models=M("kmeans", "birch"), ensemble=E("blend")))  # fmt: skip
    out.append(Combo("en-ts", "ensembles", "time_series", prof("ts", [], n=60), models=M("naive", "ets"), ensemble=E("blend"), forecast={"fh": 3, "fold": 2}))  # fmt: skip
    return out


def cvgroups() -> list[Combo]:
    out = []
    feats = ["num1", "num2"]
    for task, tgt, m in (("classification", "bin", "dt"), ("regression", "reg", "dt")):
        t = task[:3]
        for strat in ("groupkfold", "stratifiedgroupkfold", "kfold", "stratifiedkfold", "bogus"):
            for g in ("cat_low", "cat_high", "int_cnt"):
                gf = _uniq(feats + [g])
                out.append(Combo(_id("cv", t, strat, g), "cvgroups", task, prof(tgt, gf), validation={"fold_strategy": strat, "fold_groups": g}, models=M(m)))  # fmt: skip
        for g in ("cat_miss", "num_miss", "allnull", "const_cat", "y", "no_such", "num1", ""):
            out.append(Combo(_id("cv-badgroup", t, g or "empty"), "cvgroups", task, prof(tgt, _uniq(feats + ([g] if g in FEATURES else []))), validation={"fold_strategy": "groupkfold", "fold_groups": g}, models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-groups-only", t), "cvgroups", task, prof(tgt, feats + ["cat_low"]), validation={"fold_groups": "cat_low"}, models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-strategy-only", t), "cvgroups", task, prof(tgt, feats + ["cat_low"]), validation={"fold_strategy": "groupkfold"}, models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-group-in-step", t), "cvgroups", task, prof(tgt, feats + ["cat_low"]), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, steps=[step("one_hot_encoding", ["cat_low"])], models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-group-dropped", t), "cvgroups", task, prof(tgt, feats + ["cat_low"]), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, steps=[step("drop_columns", ["cat_low"])], models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-group-renamed", t), "cvgroups", task, prof(tgt, feats + ["cat_low"]), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, steps=[step("rename_columns", ["cat_low"], {"mapping": {"cat_low": "g"}})], models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-group-unseen-pred", t), "cvgroups", task, prof(tgt, feats + ["cat_low"]), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, models=M(m), finalize=True))  # fmt: skip
        out.append(Combo(_id("cv-2groups", t), "cvgroups", task, prof(tgt, ["num1", "flag"]), validation={"fold_strategy": "groupkfold", "fold_groups": "flag"}, models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-1group", t), "cvgroups", task, prof(tgt, ["num1", "const_cat"]), validation={"fold_strategy": "groupkfold", "fold_groups": "const_cat"}, models=M(m)))  # fmt: skip
        out.append(Combo(_id("cv-tiny", t), "cvgroups", task, prof(tgt, ["num1", "cat_low"], n=12), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, models=M(m)))  # fmt: skip
    out.append(Combo("cv-strat-onesample", "cvgroups", "classification", prof("one_sample", ["num1", "num2", "cat_high"]), validation={"fold_strategy": "stratifiedgroupkfold", "fold_groups": "cat_high"}, models=M("dt")))  # fmt: skip
    out.append(Combo("cv-strat-multi-str", "cvgroups", "classification", prof("str_multi", ["num1", "num2", "cat_high"]), validation={"fold_strategy": "stratifiedgroupkfold", "fold_groups": "cat_high"}, models=M("dt")))  # fmt: skip
    for task in ("clustering", "anomaly", "time_series"):
        out.append(Combo(_id("cv-unsup", task), "cvgroups", task, prof("ts" if task == "time_series" else None, ["num1", "cat_low"] if task != "time_series" else [], n=60), validation={"fold_strategy": "groupkfold", "fold_groups": "cat_low"}, models=M({"clustering": "kmeans", "anomaly": "iforest", "time_series": "naive"}[task]), forecast={"fh": 3, "fold": 2} if task == "time_series" else None))  # fmt: skip
    return out


def kitchen() -> list[Combo]:
    """Realistic wide frames with every encoder / unseen categories / finalize."""
    out = []
    feats = ["num1", "num2", "num_miss", "cat_low", "cat_high", "cat_rare", "cat_miss", "flag", "date", "text"]
    encs = ["one_hot_encoding", "ordinal_encoding", "label_encoding", "frequency_encoding", "target_encoding", "binary_encoding"]
    for task, tgt, m in (("classification", "bin", "lr"), ("classification", "str_multi", "rf"), ("regression", "reg", "ridge"), ("regression", "reg_int", "dt")):  # fmt: skip
        for enc in encs:
            st = [step("imputation", ["num_miss"], {"strategy": "median"}),
                  step("imputation", ["cat_miss"], {"strategy": "most_frequent"}),
                  step(enc, ["cat_low", "cat_high", "cat_rare", "cat_miss"]),
                  step("date_extraction", ["date"]), step("tfidf", ["text"], {"max_features": 10}),
                  step("standard_scaler", ["num1", "num2", "num_miss"])]  # fmt: skip
            out.append(Combo(_id("ki", task[:3], tgt, enc), "kitchen", task, prof(tgt, feats, n=150), steps=st, models=M(m), finalize=True, explain=(enc == "one_hot_encoding")))  # fmt: skip
    # no steps at all on the same wide frame (raw object columns)
    for task, tgt, m in (("classification", "bin", "lr"), ("classification", "bin", "dt"), ("regression", "reg", "lr")):
        out.append(Combo(_id("ki-raw", task[:3], m), "kitchen", task, prof(tgt, feats, n=150), models=M(m), finalize=True, explain=True))  # fmt: skip
    return out


def ts_steps() -> list[Combo]:
    out = []
    fc = {"fh": 3, "fold": 2}
    tp = prof("ts", ["num2", "cat_low", "num_miss"], n=60)
    for s in STEP_TYPES:
        for col in ("y", "num2", "cat_low"):
            if s in ("sentence_embeddings", "embeddings"):
                continue
            out.append(Combo(_id("tss", s, col), "ts_steps", "time_series", tp, steps=[step(s, [col])], models=M("lr_cds_dt"), forecast=fc))  # fmt: skip
    for col in ("ds",):
        for s in ("standard_scaler", "date_extraction", "drop_columns"):
            out.append(Combo(_id("tss-date", s), "ts_steps", "time_series", tp, steps=[step(s, [col])], models=M("naive"), forecast=fc))  # fmt: skip
    out.append(Combo("tss-mixed", "ts_steps", "time_series", tp, steps=[step("standard_scaler", ["y", "num2"])], models=M("naive"), forecast=fc))  # fmt: skip
    return out


def careless() -> list[Combo]:
    """Small, dirty uploads a first-time user brings, with the cheap models."""
    out = []
    feats = ["año ñandú", "\U0001f600", " padded ", "cat ü", "yes_no", "unique_str", "mixed", "euro",
             "weird name (%)", "num_dup", "inf_num", "huge_num", "allnull", "const", "flag_miss", "text", "date"]  # fmt: skip
    for f in feats:
        for task, tgt, m in (("classification", "str_bin", "lr"), ("regression", "reg", "lr"),
                             ("clustering", None, "kmeans"), ("anomaly", None, "iforest")):  # fmt: skip
            out.append(Combo(_id("ca", task[:3], f), "careless", task, prof(tgt, _uniq(["num1", f]), n=40), models=M(m)))  # fmt: skip
            if task != "classification":
                continue
            out.append(Combo(_id("ca-only", f), "careless", task, prof(tgt, [f], n=40), models=M("dt")))  # fmt: skip
    for n in (1, 2, 3, 4, 5, 8):
        for task, tgt, m in (("classification", "str_bin", "dt"), ("regression", "reg", "lr"),
                             ("clustering", None, "kmeans"), ("anomaly", None, "knn"), ("anomaly", None, "iforest")):  # fmt: skip
            out.append(Combo(_id("ca-n", n, task[:3], m), "careless", task, prof(tgt, ["num1", "cat_low"], n=n), models=M(m)))  # fmt: skip
    for tgt in ("str_bin", "str_multi", "bin_bool", "imbalanced", "one_sample", "target_const", "target_missing", "target_allnull"):
        for act in ("tune", "Bagging", "Boosting"):
            out.append(Combo(_id("ca-act", tgt, act), "careless", "classification", prof(tgt, ["num1", "cat_low"], n=60), models=M("dt"), action=act))  # fmt: skip
    for tgt in ("reg", "reg_missing", "reg_const", "str_bin"):
        for act in ("tune", "Bagging", "Boosting"):
            out.append(Combo(_id("ca-act-r", tgt, act), "careless", "regression", prof(tgt, ["num1", "cat_low"], n=60), models=M("dt"), action=act))  # fmt: skip
    for shape in ("irregular", "dup_dates", "bad_dates", "null_dates", "missing", "unsorted", "const", "str_target", "no_date", "neg"):
        for m in ("naive", "exp_smooth", "lr_cds_dt"):
            out.append(Combo(_id("ca-ts", shape, m), "careless", "time_series", prof("ts", [], n=36, ts_shape=shape), models=M(m), forecast={"fh": 3, "fold": 2}))  # fmt: skip
    return out


GROUPS = {
    "careless": careless,
    "frames_cls": frames_cls, "frames_reg": frames_reg, "frames_feat": frames_feat,
    "frames_unsup": frames_unsup, "frames_ts": frames_ts, "steps_cls": steps_cls,
    "steps_reg": steps_reg, "step_pairs": step_pairs, "step_params": step_params,
    "algos_cls": algos_cls, "algos_reg": algos_reg, "algos_unsup": algos_unsup,
    "algos_ts": algos_ts, "tuning": tuning, "ensembles": ensembles, "cvgroups": cvgroups,
    "kitchen": kitchen, "ts_steps": ts_steps,
}  # fmt: skip

SMOKE = ["fc-bin-lr", "ff-cla-lr-cat_high", "pr-cla-ohe-scale-same", "algos_cls-lr", "tu-cla-dt-random", "en-cls-bin-blend-auto", "ft-ok-naive", "fu-clu-plain"]  # fmt: skip


def build_all(groups: list[str] | None = None) -> list[Combo]:
    names = groups or list(GROUPS)
    out: list[Combo] = []
    seen: set[str] = set()
    for g in names:
        for c in GROUPS[g]():
            if c.id in seen:
                c.id = f"{c.id}-{next(_n)}"
            seen.add(c.id)
            out.append(c)
    return out
