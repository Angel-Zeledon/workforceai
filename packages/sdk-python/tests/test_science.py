"""client.science (mocked HTTP)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest
import respx

from mlflow_es import Client, ScienceError, ScienceInputError, ScienceResult, WaitTimeoutError
from mlflow_es.errors import APIError, ConfigurationError

BASE = "https://api.test"
API = f"{BASE}/api/v1"
WS = f"{API}/workspaces/w1/science"

CATALOG = {
    "areas": [{"id": "stats", "title": {"en": "Statistics", "es": "Estadistica"}}],
    "tools": [
        {
            "id": "stats.ttest",
            "area": "stats",
            "title": {"en": "t-test", "es": "Prueba t"},
            "summary": {"en": "Compare means.", "es": "Compara medias."},
            "params": [
                {"name": "data", "kind": "table", "required": True, "help": {"en": "Rows", "es": "Filas"}},
                {"name": "sample", "kind": "column", "table_param": "data", "help": {"en": "Column", "es": "Col"}},
                {"name": "values", "kind": "numbers"},
                {"name": "alpha", "kind": "number", "default": 0.05, "min": 0, "max": 1},
            ],
        },
        {
            "id": "stats.anova_oneway",
            "area": "stats",
            "title": {"en": "ANOVA", "es": "ANOVA"},
            "summary": {"en": "One-way.", "es": "Una via."},
            "params": [{"name": "data", "kind": "table"}],
        },
        {
            "id": "labio.parse_jcamp",
            "area": "labio",
            "title": {"en": "JCAMP"},
            "summary": {"en": "Read"},
            "params": [{"name": "file", "kind": "file"}],
        },
    ],
    "optional": {"rdkit": True},
}

RUN = {
    "id": "r1",
    "tool": "stats.ttest",
    "params": {},
    "duration_ms": 12,
    "result": {
        "blocks": [
            {"type": "table", "title": "Out", "columns": ["a", {"en": "b"}], "rows": [[1, 2.5], [3, None]]},
            {"type": "scalars", "items": [{"label": {"en": "p-value"}, "value": 0.03}]},
            {"type": "equation", "latex": "x^2", "mathml": "<math><mi>x</mi><mo>+</mo><mn>1</mn></math>"},
            {"type": "plot", "title": "P", "series": [{"name": "s", "x": [1], "y": [2]}]},
        ],
        "metrics": {"p": 0.03},
        "warnings": [{"en": "careful", "es": "cuidado"}, "plain"],
    },
}


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test", max_retries=0)
    c._http.sleep = lambda s: None
    c.science.use("w1")
    return c


def mock_catalog():
    return respx.get(f"{API}/science/catalog").mock(return_value=httpx.Response(200, json=CATALOG))


@respx.mock
def test_catalog_describe_and_docs(client):
    route = mock_catalog()
    tools = client.science.tools("stats")
    assert [t.id for t in tools] == ["stats.ttest", "stats.anova_oneway"]
    spec = client.science.describe("stats.ttest")
    assert "Compare means." in spec.doc() and "alpha : number, default 0.05" in spec.doc()
    assert route.call_count == 1  # cached
    with pytest.raises(ScienceError) as ei:
        client.science.describe("nope.x")
    assert ei.value.code == "science_tool_not_found"
    fn = client.science.stats.load().anova_oneway
    assert "One-way." in fn.__doc__ and "data" in fn.__signature__.parameters
    assert client.science.stats.tool("anova_oneway").spec.id == "stats.anova_oneway"


@respx.mock
def test_run_dataframe_kwargs_merge(client):
    pd = pytest.importorskip("pandas")
    mock_catalog()
    route = respx.post(f"{WS}/run").mock(return_value=httpx.Response(200, json=RUN))
    df = pd.DataFrame({"x": [1.0, float("nan")], "y": ["a", "b"]})
    r = client.science.run("stats.ttest", {"alpha": 0.1}, name="mine", data=df, values=pd.Series([1, 2]), sample="x")
    body = json.loads(route.calls[0].request.content)
    assert body["name"] == "mine"
    assert body["params"]["data"] == {"columns": {"x": [1.0, None], "y": ["a", "b"]}}
    assert body["params"]["values"] == [1, 2] and body["params"]["alpha"] == 0.1
    assert isinstance(r, ScienceResult) and r.id == "r1"
    # explicit wrapper, dict of columns, dataset reference
    client.science.stats.ttest(data={"x": (1, 2)})
    assert json.loads(route.calls[1].request.content)["params"]["data"] == {"columns": {"x": [1, 2]}}
    client.science.stats.ttest(data=client.science.dataset("ds1", ["x", "y"]))
    assert json.loads(route.calls[2].request.content)["params"]["data"] == {
        "dataset_id": "ds1",
        "select": ["x", "y"],
    }
    client.science.stats.ttest(data="ds9")
    assert json.loads(route.calls[3].request.content)["params"]["data"] == {"dataset_id": "ds9"}


@respx.mock
def test_coded_error_keeps_code_and_params(client):
    mock_catalog()
    body = {
        "detail": "x",
        "code": "science_cap_reached",
        "params": {"limit": 5, "what": "sweep_points", "detail": "Cap of 5", "detail_es": "Tope de 5"},
    }
    respx.post(f"{WS}/run").mock(return_value=httpx.Response(403, json=body))
    with pytest.raises(ScienceError) as ei:
        client.science.run("stats.ttest", data={"x": [1]})
    e = ei.value
    assert e.code == "science_cap_reached" and e.params["limit"] == 5 and e.message == "Cap of 5"
    assert isinstance(e, APIError) and e.status_code == 403
    # an uncoded error stays a plain classified error
    respx.post(f"{WS}/run").mock(return_value=httpx.Response(404, json={"detail": "gone"}))
    with pytest.raises(APIError) as ei2:
        client.science.run("stats.ttest", data={"x": [1]})
    assert not isinstance(ei2.value, ScienceError)


@respx.mock
def test_limits_runs_track_delete(client):
    respx.get(f"{WS}/limits").mock(return_value=httpx.Response(200, json={"seconds": 30}))
    assert client.science.limits()["seconds"] == 30
    lst = respx.get(f"{WS}/runs").mock(return_value=httpx.Response(200, json={"items": [{"id": "r1"}], "total": 1}))
    assert client.science.runs(tool="stats.ttest") == [{"id": "r1"}]
    assert lst.calls[0].request.url.params["tool"] == "stats.ttest"
    respx.get(f"{WS}/runs/r1").mock(return_value=httpx.Response(200, json=RUN))
    assert client.science.get_run("r1").tool == "stats.ttest"
    tr = respx.post(f"{WS}/runs/r1/track").mock(return_value=httpx.Response(200, json={"tracking_run_id": "t"}))
    client.science.track("r1", project="p1")
    assert json.loads(tr.calls[0].request.content) == {"project_id": "p1"}
    d = respx.delete(f"{WS}/runs/r1").mock(return_value=httpx.Response(204))
    client.science.delete_run("r1")
    assert d.called


@respx.mock
def test_sweep_wait_poll(client):
    mock_catalog()
    sweep = {"id": "s1", "status": "queued", "total": 2, "done": 0, "failed": 0}
    post = respx.post(f"{WS}/sweeps").mock(return_value=httpx.Response(200, json=sweep))
    pts = [
        {"index": 0, "params": {"k": 0.1}, "status": "succeeded", "metrics": {"y": 1.0}, "error": None},
        {"index": 1, "params": {"k": 0.2}, "status": "failed", "metrics": {}, "error": {"code": "science_numeric_failure"}},
    ]
    respx.get(f"{WS}/sweeps/s1").mock(
        side_effect=[
            httpx.Response(200, json={**sweep, "status": "running", "done": 1}),
            httpx.Response(200, json={**sweep, "status": "succeeded", "done": 2, "points": pts}),
        ]
    )
    h = client.science.sweep(
        "stats.ttest", {"alpha": 0.1}, {"k": [0.1, 0.2], "T": (1, 10, 5), "c": (1e-3, 1, 4, "log")},
        output_metric="y", wait=True,
    )
    body = json.loads(post.calls[0].request.content)
    assert body["axes"][0] == {"param": "k", "mode": "values", "values": [0.1, 0.2]}
    assert body["axes"][1] == {"param": "T", "mode": "linear", "start": 1, "stop": 10, "count": 5}
    assert body["axes"][2]["mode"] == "log" and body["method"] == "grid" and "samples" not in body
    assert h.status == "succeeded" and h.finished and len(h.points) == 2
    pd = pytest.importorskip("pandas")
    df = h.to_dataframe()
    assert list(df["k"]) == [0.1, 0.2] and df["error_code"].iloc[1] == "science_numeric_failure"
    assert isinstance(df, pd.DataFrame)


@respx.mock
def test_sweep_timeout_and_cancel(client, monkeypatch):
    mock_catalog()
    sweep = {"id": "s1", "status": "running", "total": 2, "done": 0}
    respx.post(f"{WS}/sweeps").mock(return_value=httpx.Response(200, json=sweep))
    respx.get(f"{WS}/sweeps/s1").mock(return_value=httpx.Response(200, json=sweep))
    h = client.science.sweep("stats.ttest", {}, {"alpha": [0.1]})
    with pytest.raises(WaitTimeoutError):
        h.wait(timeout=0)
    c = respx.post(f"{WS}/sweeps/s1/cancel").mock(return_value=httpx.Response(200, json={"status": "cancelled"}))
    assert h.cancel().status == "cancelled" and c.called


def test_result_helpers_and_escaping(tmp_path):
    r = ScienceResult(RUN)
    assert r.metrics == {"p": 0.03} and r.warnings == ["careful", "plain"]
    assert r.scalars() == {"p-value": 0.03} and r.equations() == ["x^2"]
    assert r.plot_data()[0]["series"][0]["name"] == "s"
    assert r._repr_latex_() == "$$x^2$$"
    h = r._repr_html_()
    assert "<math>" in h and "<td>2.5</td>" in h
    p = r.save_json(tmp_path / "o.json")
    assert json.load(open(p))["id"] == "r1"
    pd = pytest.importorskip("pandas")
    df = r.table(0)
    assert list(df.columns) == ["a", "b"] and isinstance(df, pd.DataFrame)


def test_html_escapes_hostile_strings():
    evil = "<script>alert(1)</script>"
    raw = {
        "tool": evil,
        "result": {
            "blocks": [
                {"type": "table", "title": evil, "columns": [evil], "rows": [[evil]], "note": evil},
                {"type": "scalars", "items": [{"label": evil, "value": evil, "unit": evil}]},
                {"type": "text", "text": evil},
                {"type": "molecule", "smiles": evil, "svg": "<svg onload=alert(1)>"},
                {"type": "equation", "latex": evil, "mathml": "<math><script>alert(1)</script><mi onclick='x'>a</mi></math>"},
                {"type": "equation", "latex": evil, "mathml": "<!DOCTYPE x [<!ENTITY a 'b'>]><math>&a;</math>"},
                {"type": "equation", "latex": evil, "mathml": "<svg><math/></svg>"},
            ],
            "warnings": [evil],
            "metrics": {evil: 1.0},
        },
    }
    h = ScienceResult(raw)._repr_html_()
    assert "<script" not in h and "onclick" not in h and "onload" not in h and "<svg" not in h
    assert "&lt;script&gt;" in h


@respx.mock
def test_file_param_and_size_refusal(client, tmp_path):
    mock_catalog()
    f = tmp_path / "s.jdx"
    f.write_bytes(b"##TITLE=x")
    route = respx.post(f"{WS}/run").mock(return_value=httpx.Response(200, json=RUN))
    client.science.labio.parse_jcamp(f)
    fp = json.loads(route.calls[0].request.content)["params"]["file"]
    assert fp["filename"] == "s.jdx" and base64.b64decode(fp["content_b64"]) == b"##TITLE=x"
    big = tmp_path / "big.jdx"
    with open(big, "wb") as fh:
        fh.truncate(8 * 1024 * 1024 + 1)
    with pytest.raises(ScienceInputError) as ei:
        client.science.labio.parse_jcamp(big)
    assert ei.value.code == "science_too_large" and route.call_count == 1
    with pytest.raises(ScienceInputError):
        client.science.labio.parse_jcamp(tmp_path / "missing.jdx")


@respx.mock
def test_reports(client):
    created = respx.post(f"{WS}/reports").mock(return_value=httpx.Response(200, json={"id": "p1"}))
    client.science.create_report("R", ["hello", ScienceResult(RUN)])
    assert json.loads(created.calls[0].request.content)["blocks"] == [
        {"type": "text", "text": "hello"},
        {"type": "run", "run_id": "r1"},
    ]
    respx.get(f"{WS}/reports/p1").mock(return_value=httpx.Response(200, json={"id": "p1", "blocks": [{"type": "heading", "text": "H"}]}))
    patch = respx.patch(f"{WS}/reports/p1").mock(return_value=httpx.Response(200, json={"id": "p1"}))
    client.science.add_to_report("p1", "more", {"type": "equation", "latex": "a"})
    assert len(json.loads(patch.calls[0].request.content)["blocks"]) == 3
    exp = respx.get(f"{WS}/reports/p1/export").mock(return_value=httpx.Response(200, text="# R"))
    assert client.science.export_report("p1", "md") == "# R"
    assert exp.calls[0].request.url.params["format"] == "md"
    with pytest.raises(ScienceInputError):
        client.science.export_report("p1", "pdf")
    respx.post(f"{WS}/latex").mock(return_value=httpx.Response(200, json={"mathml": "<math/>"}))
    assert client.science.render_latex("x^2") == "<math/>"
    with pytest.raises(ScienceInputError):
        client.science.add_to_report("p1", ScienceResult({"result": {}}))


@respx.mock
def test_workspace_resolution():
    c = Client(BASE, api_key="pck_test", max_retries=0)
    c.workspace_id = None
    respx.get(f"{API}/workspaces").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    with pytest.raises(ConfigurationError):
        c.science.limits()
