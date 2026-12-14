"""ONNX export of real pipelines: the graph must compute what the pipeline computes.

Every case fits an engine pipeline (the same compiler the Pipeline Studio uses),
exports it, runs the graph in onnxruntime on real rows, the same rows with gaps
and the same rows with unseen categories, and compares with
``pipeline.predict_proba`` / ``predict``: probabilities within 1e-4, identical
labels. Nothing is loosened and no row is dropped to get green.
"""

from __future__ import annotations

import io
from collections.abc import Generator

import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
from fastapi.testclient import TestClient
from sklearn.base import is_classifier
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

pytest.importorskip("skl2onnx")
pytest.importorskip("onnx")
ort = pytest.importorskip("onnxruntime")

TOL = 1e-4


# ----------------------------------------------------------------- helpers


def _ctx(pipeline, X: pd.DataFrame, task: str, frame: bool = False):  # noqa: N803
    from pycaret_server.exports.common import ExportContext

    return ExportContext(
        run_id="r",
        trial_id="t",
        model_id="m",
        task=task,
        target="y",
        metrics={},
        params={},
        pipeline=pipeline,
        columns=[{"name": str(c), "dtype": str(X[c].dtype)} for c in X.columns],
        frame=X if frame else None,
    )


def _eval_frames(X: pd.DataFrame) -> list[tuple[str, pd.DataFrame]]:  # noqa: N803
    from pycaret_server.exports.onnx_export import _variants

    return _variants(X)


def _assert_same(pipeline, onnx_bytes: bytes, X: pd.DataFrame, label: str = "") -> None:  # noqa: N803
    from pycaret_server.exports.onnx_export import onnx_feed

    session = ort.InferenceSession(onnx_bytes, providers=["CPUExecutionProvider"])
    classifier = is_classifier(pipeline.steps[-1][1])
    checked = 0
    for name, rows in _eval_frames(X):
        try:
            expected = np.asarray(pipeline.predict(rows))
        except Exception:  # noqa: BLE001 - the pipeline itself rejects these rows
            assert name != "rows", "the pipeline cannot predict its own rows"
            continue
        got = session.run(None, onnx_feed(session, rows))
        pred = np.asarray(got[0]).ravel()
        if classifier:
            assert np.array_equal(expected.astype(str), pred.astype(str)), (label, name)
            if hasattr(pipeline, "predict_proba") and len(got) > 1:
                proba = np.asarray(pipeline.predict_proba(rows), dtype=np.float64)
                diff = np.max(np.abs(proba - np.asarray(got[1], dtype=np.float64)))
                assert diff <= TOL, (label, name, diff)
        else:
            exp = expected.astype(np.float64).ravel()
            assert np.allclose(exp, pred.astype(np.float64), rtol=TOL, atol=TOL), (
                label,
                name,
                float(np.max(np.abs(exp - pred))),
            )
        checked += 1
    assert checked >= 2, "gaps and unseen categories must be compared too"


def _synthetic(n: int = 320, seed: int = 0) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2024-01-03 08:15:00")
    stamps = [start + pd.Timedelta(hours=int(h) * 7) for h in rng.integers(0, 4000, n)]
    X = pd.DataFrame(  # noqa: N806
        {
            "n1": rng.normal(10, 3, n),
            "n2": rng.exponential(2, n) + 0.1,
            "n3": rng.integers(0, 50, n).astype(float),
            "c1": rng.choice(["a", "b", "c"], n).astype(object),
            "c2": rng.choice(["x", "y", "z", "w"], n).astype(object),
            "d": pd.Series([t.strftime("%Y-%m-%d %H:%M:%S") for t in stamps], dtype=object),
            "d2": pd.Series([t.strftime("%Y-%m-%d") for t in stamps], dtype=object),
            "flag": rng.integers(0, 2, n).astype(bool),
            "ident": [f"R{i:04d}" for i in range(n)],
        }
    )
    score = X["n1"] + 3 * (X["c1"] == "a") + 0.05 * X["n3"] + rng.normal(0, 1, n)
    y_cls = pd.Series((score > score.median()).astype(int))
    y_reg = pd.Series(score.to_numpy() * 100.0)
    for col, rate in (("n1", 0.06), ("n3", 0.05), ("c1", 0.06), ("d", 0.05), ("d2", 0.04)):
        X.loc[rng.random(n) < rate, col] = np.nan
    X["c1"] = X["c1"].astype(object)
    return X, y_cls, y_reg


def _step(sid: str, kind: str, columns: list[str], **params):
    return {"id": sid, "type": kind, "columns": columns, "params": params, "enabled": True}


def _fit(steps, X, y, model):  # noqa: N803
    from pycaret.steps.compiler import compile_pipeline_spec

    pipe = compile_pipeline_spec(steps, list(X.columns))
    pipe.steps.append(("model", model))
    return pipe.fit(X, y)


def _classifier():
    from sklearn.linear_model import LogisticRegression

    return LogisticRegression(max_iter=1000)


def _regressor():
    from sklearn.linear_model import Ridge

    return Ridge(alpha=1.0)


NUM = ["n1", "n2", "n3"]
STEP_CASES: dict[str, list[dict]] = {
    "no_steps": [],
    "drop": [_step("s", "drop_columns", ["ident", "c2"])],
    "impute_mean": [_step("s", "imputation", ["n1", "n3"], strategy="mean")],
    "impute_median": [_step("s", "imputation", ["n1", "n3"], strategy="median")],
    "impute_mode_text": [_step("s", "imputation", ["c1"], strategy="most_frequent")],
    "impute_constant_text": [
        _step("s", "imputation", ["c1"], strategy="constant", fill_value="zz")
    ],
    "impute_constant_num": [_step("s", "imputation", ["n1"], strategy="constant", fill_value="-1")],
    "one_hot": [_step("s", "one_hot_encoding", ["c1", "c2"])],
    "one_hot_after_mode": [
        _step("m", "imputation", ["c1"], strategy="most_frequent"),
        _step("s", "one_hot_encoding", ["c1", "c2"]),
    ],
    "ordinal": [_step("s", "ordinal_encoding", ["c1", "c2"])],
    "label_encoding": [_step("s", "label_encoding", ["c2"])],
    "frequency": [_step("s", "frequency_encoding", ["c1", "c2"])],
    "target": [_step("s", "target_encoding", ["c1", "c2"])],
    "binary": [_step("s", "binary_encoding", ["c1", "c2"])],
    "standard": [_step("s", "standard_scaler", NUM)],
    "minmax": [_step("s", "minmax_scaler", NUM)],
    "robust": [_step("s", "robust_scaler", NUM)],
    "maxabs": [_step("s", "maxabs_scaler", NUM)],
    "normalizer": [_step("s", "normalizer", ["n2", "n3"])],
    "power_yeo_johnson": [_step("s", "power_transformer", NUM, method="yeo-johnson")],
    "power_box_cox": [_step("s", "power_transformer", ["n2"], method="box-cox")],
    "log": [_step("s", "log_transform", ["n2", "n3"])],
    "winsorization": [_step("s", "winsorization", NUM, limits=0.1)],
    "outlier_clip": [_step("s", "outlier_treatment", NUM)],
    "date_extraction": [
        _step(
            "s",
            "date_extraction",
            ["d"],
            parts=["year", "month", "day", "dayofweek", "hour", "quarter"],
        )
    ],
    "date_extraction_dateonly": [
        _step("s", "date_extraction", ["d2"], parts=["month", "dayofweek"])
    ],
    "cyclical": [_step("s", "cyclical_encoding", ["n3"], period=50.0)],
    "pca": [_step("s", "pca", NUM, n_components=2)],
    "low_variance": [_step("s", "low_variance_removal", NUM, threshold=3.0)],
    "correlation_removal": [_step("s", "correlation_removal", NUM, threshold=0.2)],
    "feature_selection": [_step("s", "feature_selection", NUM)],
    "rename": [_step("s", "rename_columns", ["n1"], mapping={"n1": "renamed"})],
    "change_dtype_float": [_step("s", "change_dtype", ["n3"], dtype="float")],
    "chain": [
        _step("a", "drop_columns", ["ident", "d2"]),
        _step("b", "imputation", ["n1"], strategy="median"),
        _step("c", "imputation", ["c1"], strategy="most_frequent"),
        _step("e", "one_hot_encoding", ["c1", "c2"]),
        _step("f", "log_transform", ["n2"]),
        _step("g", "date_extraction", ["d"], parts=["month", "hour"]),
        _step("h", "standard_scaler", ["n1", "n2", "n3"]),
    ],
}


@pytest.mark.parametrize("task", ["classification", "regression"])
@pytest.mark.parametrize("case", sorted(STEP_CASES))
def test_each_step_matches_the_pipeline(case: str, task: str) -> None:
    from pycaret_server.exports.onnx_export import render

    X, y_cls, y_reg = _synthetic()  # noqa: N806
    if task == "classification":
        pipe = _fit(STEP_CASES[case], X, y_cls, _classifier())
    else:
        pipe = _fit(STEP_CASES[case], X, y_reg, _regressor())
    blob = render(_ctx(pipe, X, task))
    _assert_same(pipe, blob, X, f"{case}/{task}")


def test_automatic_scaling_and_shift_stages_match() -> None:
    from pycaret.steps.compiler import compile_pipeline_spec
    from pycaret.steps.recipes import auto_non_negative_step, auto_scale_step
    from sklearn.naive_bayes import MultinomialNB

    from pycaret_server.exports.onnx_export import render

    X, y, _ = _synthetic()  # noqa: N806
    steps = [_step("a", "drop_columns", ["ident", "d", "d2"]), auto_scale_step([])]
    pipe = compile_pipeline_spec(steps, list(X.columns))
    pipe.steps.append(("model", _classifier()))
    pipe.fit(X, y)
    _assert_same(pipe, render(_ctx(pipe, X, "classification")), X, "auto_scale")

    steps = [_step("a", "drop_columns", ["ident", "d", "d2"]), auto_non_negative_step()]
    pipe = compile_pipeline_spec(steps, list(X.columns))
    pipe.steps.append(("model", MultinomialNB()))
    pipe.fit(X, y)
    _assert_same(pipe, render(_ctx(pipe, X, "classification")), X, "auto_non_negative")


def test_the_non_studio_preprocessing_converts() -> None:
    """The experiment's own ColumnTransformer (imputer + ordinal encoder)."""
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OrdinalEncoder, PowerTransformer, StandardScaler

    from pycaret_server.exports.onnx_export import render

    X, y, _ = _synthetic()  # noqa: N806
    X = X[["n1", "n2", "n3", "c1", "c2"]]  # noqa: N806
    ct = ColumnTransformer(
        [
            (
                "numerical_pipeline",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="mean")),
                        ("transformer", PowerTransformer(method="yeo-johnson", standardize=False)),
                        ("scaler", StandardScaler()),
                    ]
                ),
                ["n1", "n2", "n3"],
            ),
            (
                "categorical_pipeline",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="most_frequent")),
                        (
                            "encoder",
                            OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1),
                        ),
                    ]
                ),
                ["c1", "c2"],
            ),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )
    pipe = Pipeline([("preprocess", ct), ("model", _classifier())]).fit(X, y)
    _assert_same(pipe, render(_ctx(pipe, X, "classification")), X, "non_studio")


# ------------------------------------------------------------------- models

_CLASSIFIERS = [
    "LogisticRegression",
    "RandomForestClassifier",
    "GradientBoostingClassifier",
    "KNeighborsClassifier",
    "MLPClassifier",
    "DecisionTreeClassifier",
    "ExtraTreesClassifier",
    "AdaBoostClassifier",
    "GaussianNB",
    "SGDClassifier",
    "SVC",
    "LinearSVC",
    "RidgeClassifier",
]
_REGRESSORS = [
    "LinearRegression",
    "Ridge",
    "Lasso",
    "RandomForestRegressor",
    "GradientBoostingRegressor",
    "KNeighborsRegressor",
    "MLPRegressor",
    "DecisionTreeRegressor",
    "ExtraTreesRegressor",
    "AdaBoostRegressor",
]


def _make_model(name: str):
    import sklearn.discriminant_analysis as da
    import sklearn.ensemble as en
    import sklearn.linear_model as lm
    import sklearn.naive_bayes as nb
    import sklearn.neighbors as kn
    import sklearn.neural_network as nn
    import sklearn.svm as sv
    import sklearn.tree as tr

    for mod in (lm, en, kn, nn, tr, nb, sv, da):
        if hasattr(mod, name):
            cls = getattr(mod, name)
            break
    else:
        raise AssertionError(name)
    kwargs: dict = {}
    if name in (
        "RandomForestClassifier",
        "RandomForestRegressor",
        "ExtraTreesClassifier",
        "ExtraTreesRegressor",
        "GradientBoostingClassifier",
        "GradientBoostingRegressor",
        "AdaBoostClassifier",
        "AdaBoostRegressor",
    ):
        kwargs = {"n_estimators": 25, "random_state": 0}
    if name.startswith("MLP"):
        kwargs = {"max_iter": 300, "random_state": 0, "hidden_layer_sizes": (16,)}
    if name == "SVC":
        kwargs = {"probability": True, "random_state": 0}
    if name == "LogisticRegression":
        kwargs = {"max_iter": 1000}
    if name == "HistGradientBoostingClassifier" or name == "HistGradientBoostingRegressor":
        kwargs = {"max_iter": 30, "random_state": 0}
    if name in ("DecisionTreeClassifier", "DecisionTreeRegressor"):
        kwargs = {"random_state": 0, "max_depth": 6}
    return cls(**kwargs)


_USE_CASE_LIKE = [
    _step("a", "drop_columns", ["ident", "d2"]),
    _step("b", "imputation", ["n1"], strategy="median"),
    _step("c", "one_hot_encoding", ["c1", "c2"]),
    _step("g", "date_extraction", ["d"], parts=["month", "dayofweek"]),
    _step("h", "standard_scaler", ["n1", "n2", "n3"]),
]


@pytest.mark.parametrize("name", _CLASSIFIERS)
def test_classifier_families_match(name: str) -> None:
    from pycaret_server.exports.onnx_export import render

    X, y, _ = _synthetic()  # noqa: N806
    pipe = _fit(_USE_CASE_LIKE, X, y, _make_model(name))
    _assert_same(pipe, render(_ctx(pipe, X, "classification")), X, name)


@pytest.mark.parametrize("name", _REGRESSORS)
def test_regressor_families_match(name: str) -> None:
    from pycaret_server.exports.onnx_export import render

    X, _, y = _synthetic()  # noqa: N806
    pipe = _fit(_USE_CASE_LIKE, X, y, _make_model(name))
    _assert_same(pipe, render(_ctx(pipe, X, "regression")), X, name)


@pytest.mark.parametrize("labels", [["no", "yes"], [3, 7], ["a", "b", "c"]])
def test_labels_of_the_training_data_come_back(labels: list) -> None:
    from pycaret.core.label_pipeline import LabelPipeline, _as

    from pycaret_server.exports.onnx_export import onnx_feed, render

    X, y, _ = _synthetic()  # noqa: N806
    codes = pd.Series(np.arange(len(y)) % len(labels)) if len(labels) > 2 else y
    pipe = _fit(_USE_CASE_LIKE, X, codes, _make_model("RandomForestClassifier"))
    labelled = _as(LabelPipeline, pipe)
    labelled.target_labels_ = np.asarray(labels)
    blob = render(_ctx(labelled, X, "classification"))
    session = ort.InferenceSession(blob, providers=["CPUExecutionProvider"])
    got = session.run(None, onnx_feed(session, X))
    assert np.array_equal(np.asarray(got[0]).astype(str), labelled.predict(X).astype(str))
    proba = np.asarray(labelled.predict_proba(X), dtype=np.float64)
    assert np.max(np.abs(proba - np.asarray(got[1], dtype=np.float64))) <= TOL


def test_inputs_keep_the_column_names_and_types() -> None:
    from pycaret_server.exports.onnx_export import render

    X, y, _ = _synthetic()  # noqa: N806
    pipe = _fit(_USE_CASE_LIKE, X, y, _classifier())
    session = ort.InferenceSession(render(_ctx(pipe, X, "classification")))
    inputs = session.get_inputs()
    assert [i.name for i in inputs] == list(X.columns)
    kinds = {i.name: i.type for i in inputs}
    assert kinds["n1"] == "tensor(double)" and kinds["flag"] == "tensor(double)"
    assert kinds["c1"] == "tensor(string)" and kinds["d"] == "tensor(string)"


def test_all_missing_row_and_missing_text_tokens() -> None:
    from pycaret_server.exports.onnx_export import render

    X, y, _ = _synthetic()  # noqa: N806
    pipe = _fit(_USE_CASE_LIKE, X, y, _make_model("RandomForestClassifier"))
    blob = render(_ctx(pipe, X, "classification"))
    rows = X.head(6).copy()
    rows.loc[rows.index[0], :] = np.nan
    rows.loc[rows.index[0], "flag"] = True
    rows.loc[rows.index[1], "c1"] = "never-seen"
    rows.loc[rows.index[2], "d"] = None
    rows.loc[rows.index[3], "d"] = "2024-02-29 23:59:59"
    session = ort.InferenceSession(blob)
    from pycaret_server.exports.onnx_export import onnx_feed

    feed = onnx_feed(session, rows)
    # A client that stringifies the frame sends "nan" / "None" for gaps: same answer.
    feed["c1"] = np.array([["nan"], ["never-seen"], ["None"], ["a"], ["b"], ["c"]], dtype=object)
    got = session.run(None, feed)
    rows2 = rows.copy()
    rows2["c1"] = [np.nan, "never-seen", np.nan, "a", "b", "c"]
    expected = np.asarray(pipe.predict_proba(rows2), dtype=np.float64)
    assert np.max(np.abs(expected - np.asarray(got[1], dtype=np.float64))) <= TOL


# ---------------------------------------------------------------- refusals


def test_steps_and_models_that_cannot_convert_are_refused_with_a_code() -> None:
    from pycaret_server.exports.onnx_export import OnnxNotSupportedError, render

    X, y, _ = _synthetic()  # noqa: N806
    pipe = _fit([_step("q", "quantile_transformer", NUM)], X, y, _classifier())
    with pytest.raises(OnnxNotSupportedError) as raised:
        render(_ctx(pipe, X, "classification"))
    assert raised.value.code == "onnx_step_unsupported"
    assert raised.value.params["step"] == "Quantile Transformer"

    X2 = X.assign(
        txt=[f"great product number {i % 7} from the store {i % 5}" for i in range(len(X))]
    )  # noqa: N806
    pipe = _fit([_step("t", "tfidf", ["txt"])], X2, y, _classifier())
    with pytest.raises(OnnxNotSupportedError) as raised:
        render(_ctx(pipe, X2, "classification"))
    assert raised.value.code == "onnx_step_unsupported"

    for task in ("clustering", "anomaly", "time_series"):
        with pytest.raises(OnnxNotSupportedError) as raised:
            render(_ctx(pipe, X2, task))
        assert raised.value.code == "onnx_task_unsupported"


@pytest.mark.parametrize("family", ["xgboost", "lightgbm", "catboost"])
def test_boosting_libraries_without_a_converter_are_refused(family: str) -> None:
    from pycaret_server.exports.onnx_export import OnnxNotSupportedError, support

    X, y, _ = _synthetic()  # noqa: N806
    model = {
        "xgboost": lambda: __import__("xgboost").XGBClassifier(n_estimators=5),
        "lightgbm": lambda: __import__("lightgbm").LGBMClassifier(n_estimators=5, verbose=-1),
        "catboost": lambda: __import__("catboost").CatBoostClassifier(iterations=5, verbose=0),
    }[family]()
    pipe = _fit(_USE_CASE_LIKE, X, y, model)
    with pytest.raises(OnnxNotSupportedError) as raised:
        support(_ctx(pipe, X, "classification"))
    assert raised.value.code == "onnx_model_unsupported"


def test_a_graph_that_does_not_reproduce_the_pipeline_is_not_exported(monkeypatch) -> None:
    """The self-check refuses a wrong graph instead of shipping it."""
    from pycaret_server.exports import onnx_export

    X, y, _ = _synthetic()  # noqa: N806
    pipe = _fit(_USE_CASE_LIKE, X, y, _make_model("RandomForestClassifier"))
    ctx = _ctx(pipe, X, "classification", frame=True)
    assert onnx_export.render(ctx)  # verified on the rows: fine

    real = onnx_export._build_model  # noqa: SLF001

    def broken(c, double=False):
        import onnx

        model = onnx.load_model_from_string(real(c, double))
        for init in model.graph.initializer:
            if (
                init.data_type == onnx.TensorProto.DOUBLE
                and init.float_data == []
                and init.raw_data
            ):
                init.raw_data = bytes(len(init.raw_data))
                break
        return model.SerializeToString()

    monkeypatch.setattr(onnx_export, "_build_model", broken)
    with pytest.raises(onnx_export.OnnxNotSupportedError) as raised:
        onnx_export.render(ctx)
    assert raised.value.code == "onnx_not_verified"


# ------------------------------------------------------------ real runs (API)


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


def _auth(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return headers, ws_id


SUPERVISED = [
    "churn-prediction",
    "credit-default",
    "lead-scoring",
    "price-regression",
    "product-demand",
]


@pytest.mark.parametrize("case_id", SUPERVISED)
def test_the_ready_made_cases_export_to_onnx_and_match(client: TestClient, case_id: str) -> None:
    import joblib

    from pycaret_server import use_case_data
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator
    from pycaret_server.use_case_templates import TEMPLATES

    template = next(t for t in TEMPLATES if t.id == case_id)
    headers, ws = _auth(client)
    used = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/{template.id}/use", headers=headers
    )
    assert used.status_code == 201, used.text
    frame, _ = use_case_data.generate(template.sample_dataset)
    # The case's own CSV (read the way an uploaded file is): gaps are NaN, as in real uploads.
    r = client.post(
        f"/api/v1/pipeline-specs/{used.json()['pipeline_spec_id']}/execute",
        json={"data_source_id": used.json()["data_source_id"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    get_orchestrator().wait_for(run_id, timeout=scaled(600))
    assert client.get(f"/api/v1/runs/{run_id}", headers=headers).json()["status"] == "succeeded"
    with sess_mod.session_factory() as db:
        trials = [
            t
            for t in db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
            if not t.is_baseline
        ]
    assert {t.model_id for t in trials} == set(template.algorithms)
    features = frame.drop(columns=[template.target])
    for t in trials:
        base = f"/api/v1/runs/{run_id}/trials/{t.id}"
        support = client.get(f"{base}/export/onnx/support", headers=headers)
        assert support.status_code == 200 and support.json()["supported"] is True, (
            t.model_id,
            support.text,
        )
        onnx_resp = client.get(f"{base}/export/onnx", headers=headers)
        assert onnx_resp.status_code == 200, (t.model_id, onnx_resp.text)
        pipeline = joblib.load(
            io.BytesIO(client.get(f"{base}/export/joblib", headers=headers).content)
        )
        _assert_same(pipeline, onnx_resp.content, features, f"{case_id}/{t.model_id}")


def test_an_unsupported_model_is_refused_and_flagged(client: TestClient) -> None:
    from test_exports import _create_fitted_trial

    headers, _ = _auth(client)
    run_id, trial_id = _create_fitted_trial(client, headers, "xgboost")
    base = f"/api/v1/runs/{run_id}/trials/{trial_id}"
    support = client.get(f"{base}/export/onnx/support", headers=headers).json()
    assert support["supported"] is False and support["code"] == "onnx_model_unsupported"
    assert support["params"]["model"]
    r = client.get(f"{base}/export/onnx", headers=headers)
    assert r.status_code == 422
    assert r.json()["code"] == "onnx_model_unsupported"
    assert "Python file" in r.json()["detail"]


@pytest.mark.parametrize(
    "name", ["HistGradientBoostingClassifier", "HistGradientBoostingRegressor"]
)
def test_models_whose_converter_is_broken_are_flagged_up_front(name: str) -> None:
    from pycaret_server.exports.onnx_export import OnnxNotSupportedError, support

    X, y_cls, y_reg = _synthetic()  # noqa: N806
    classifier = name.endswith("Classifier")
    pipe = _fit(_USE_CASE_LIKE, X, y_cls if classifier else y_reg, _make_model(name))
    with pytest.raises(OnnxNotSupportedError) as raised:
        support(_ctx(pipe, X, "classification" if classifier else "regression"))
    assert raised.value.code == "onnx_model_unsupported"
