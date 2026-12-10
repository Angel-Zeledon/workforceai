"""AutoDoc: template rules, sections, HTML / PDF / DOCX output, routes, training notebook, ONNX reasons."""

from __future__ import annotations

import base64
import io
import json
import zipfile

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_model_report import _pdf_text, _setup

from pycaret_server.autodoc import content, render
from pycaret_server.autodoc import template as tpl
from pycaret_server.errors import ApiError

_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _facts() -> dict:
    return {
        "task": "classification",
        "target": "churn",
        "model_id": "rf",
        "model_name": "rf",
        "metrics": {"Accuracy": 0.83, "AUC": 0.9},
        "baseline_metrics": {"Accuracy": 0.6},
        "n_rows": 300,
        "n_features": 4,
        "folds": 5,
        "train_size": 0.7,
        "steps": ["imputation"],
        "warnings": [{"kind": "class_imbalance", "column": None, "params": {}}],
        "classes": [{"value": "yes", "count": 100, "pct": 0.33}, {"value": "no", "count": 200, "pct": 0.67}],
        "explain": {"importance": [{"column": "a", "mean": 0.3}, {"column": "b", "mean": 0.1}]},
        "is_baseline": False,
        "automl": {"mode": "autopilot", "stages": 2, "sample": 0.32},
        "run_id": "r1",
        "trial_id": "t1",
    }


_BP = {
    "nodes": [
        {"kind": "input", "label": "input"},
        {"kind": "scale", "label": "StandardScaler"},
        {"kind": "model", "label": "RandomForest"},
        {"kind": "output", "label": "prediction"},
    ],
    "model": {"params": {"n_estimators": 100}},
}


# --------------------------------------------------------------- template


def test_template_defaults_and_validation() -> None:
    t = tpl.normalise({"sections": ["data", "overview"], "title": " My doc "})
    assert t["sections"] == ["data", "overview"] and t["title"] == "My doc"
    for bad, code in (
        ({"sections": ["nope"]}, "autodoc_section_unknown"),
        ({"sections": []}, "autodoc_template_invalid"),
        ({"surprise": 1}, "autodoc_template_invalid"),
        ({"title": "x" * 500}, "autodoc_template_invalid"),
        ({"logo_png_b64": "not-base64!!"}, "autodoc_logo_invalid"),
        ({"logo_png_b64": base64.b64encode(b"GIF89a....").decode()}, "autodoc_logo_invalid"),
        ({"logo_png_b64": base64.b64encode(_PNG + b"0" * 200_000).decode()}, "autodoc_logo_too_large"),
    ):
        with pytest.raises(ApiError) as err:
            tpl.normalise(bad)
        assert err.value.code == code


def test_logo_kept_and_removed() -> None:
    logo = base64.b64encode(_PNG).decode()
    saved = tpl.normalise({"logo_png_b64": logo})
    assert tpl.normalise({"title": "a"}, saved)["logo_png_b64"] == logo
    assert tpl.normalise({"logo_png_b64": ""}, saved)["logo_png_b64"] is None
    assert tpl.public(saved)["has_logo"] is True


# ---------------------------------------------------------------- content


@pytest.mark.parametrize("lang", ["en", "es"])
def test_sections_follow_the_template(lang: str) -> None:
    template = tpl.normalise({"sections": ["limitations", "overview"], "header_text": "ACME"})
    doc = content.build(_facts(), _BP, lang, "mymlflow", template)
    assert [s["id"] for s in doc["sections"]] == ["limitations", "overview"]
    assert doc["header"] == "ACME"
    full = content.build(_facts(), _BP, lang, "mymlflow", tpl.default() | {"sections": list(tpl.SECTIONS)})
    assert [s["id"] for s in full["sections"]] == list(tpl.SECTIONS)
    flat = json.dumps(full, ensure_ascii=False)
    assert "StandardScaler" in flat and "churn" in flat and "32" in flat


def test_features_and_blueprint_text_is_localised() -> None:
    en = content.build(_facts(), _BP, "en", "x", tpl.default())
    es = content.build(_facts(), _BP, "es", "x", tpl.default())
    assert en["sections"][3]["title"] == "Blueprint" and es["sections"][3]["title"] == "Plano del modelo"
    assert "Fill missing" not in json.dumps(es)


def test_missing_blueprint_is_said() -> None:
    doc = content.build(_facts(), None, "en", "x", tpl.default())
    bp = next(s for s in doc["sections"] if s["id"] == "blueprint")
    assert "could not be read" in bp["blocks"][0][1]


# ----------------------------------------------------------------- render


def _doc(**template) -> tuple[dict, dict]:
    t = tpl.normalise(template)
    return content.build(_facts(), _BP, "en", "mymlflow", t), t


def test_html_escapes_and_embeds_logo() -> None:
    doc, t = _doc(title="<script>x</script>", logo_png_b64=base64.b64encode(_PNG).decode())
    html = render.to_html(doc, t)
    assert "<script>x" not in html and "&lt;script&gt;" in html
    assert "data:image/png;base64," in html and html.startswith("<!doctype html>")


def test_pdf_has_text_and_many_pages_allowed() -> None:
    doc, t = _doc(title="Churn model doc")
    data = render.to_pdf(doc, t)
    assert data.startswith(b"%PDF-")
    assert "Churn model doc" in _pdf_text(data)


def test_docx_is_a_valid_package() -> None:
    doc, t = _doc()
    data = render.to_docx(doc, t)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml"} <= set(z.namelist())
        import xml.etree.ElementTree as ET

        root = ET.fromstring(z.read("word/document.xml"))
    text = "".join(root.itertext())
    assert "churn" in text and "StandardScaler" in text


# ----------------------------------------------------------------- routes


def _autodoc(w: World, who="viewer", **params):
    return w.client.get(
        f"/api/v1/runs/{w.run}/trials/{w.trial}/autodoc", params=params, headers=w.h(who)
    )


def test_route_formats(world: World) -> None:
    _setup(world, "classification")
    html = _autodoc(world, format="html", lang="en")
    assert html.status_code == 200, html.text
    assert html.headers["content-type"].startswith("text/html")
    assert "Model documentation" in html.text
    pdf = _autodoc(world, format="pdf", lang="es")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert "Documentación del modelo" in _pdf_text(pdf.content)
    docx = _autodoc(world, format="docx")
    assert docx.status_code == 200 and docx.content[:2] == b"PK"
    assert _autodoc(world, format="exe").status_code == 422


def test_route_access(world: World) -> None:
    _setup(world, "classification")
    assert _autodoc(world, who="outsider").status_code in (403, 404)
    anon = world.client.get(f"/api/v1/runs/{world.run}/trials/{world.trial}/autodoc")
    assert anon.status_code == 401


def test_template_routes_and_use(world: World) -> None:
    base = f"/api/v1/workspaces/{world.ws}/autodoc-template"
    got = world.client.get(base, headers=world.h("viewer"))
    assert got.status_code == 200 and got.json()["sections"] == list(tpl.SECTIONS)
    body = {"title": "Acme model book", "sections": ["overview", "validation"]}
    assert world.client.put(base, json=body, headers=world.h("viewer")).status_code == 403
    put = world.client.put(base, json=body, headers=world.h("wsadmin"))
    assert put.status_code == 200, put.text
    bad = world.client.put(base, json={"sections": ["x"]}, headers=world.h("wsadmin"))
    assert bad.status_code == 422 and bad.json()["code"] == "autodoc_section_unknown"
    _setup(world, "classification")
    html = _autodoc(world, format="html", lang="en").text
    assert "Acme model book" in html and 'id="data"' not in html and 'id="validation"' in html


def test_openapi_lists_the_routes(world: World) -> None:
    paths = world.client.get("/openapi.json").json()["paths"]
    assert "/api/v1/runs/{run_id}/trials/{trial_id}/autodoc" in paths
    assert "put" in paths["/api/v1/workspaces/{workspace_id}/autodoc-template"]


# ------------------------------------------------- training notebook / ONNX


def test_training_notebook_reproduces_the_recipe() -> None:
    import nbformat
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    from pycaret_server.exports.common import ExportContext
    from pycaret_server.exports.training_notebook import render as nb_render

    pipe = Pipeline([("s", StandardScaler()), ("m", LogisticRegression())])
    ctx = ExportContext(
        run_id="r", trial_id="t", model_id="lr", task="classification", target="y",
        metrics={"Accuracy": 0.9}, params={"C": 2.0, "_notes": ["x"]}, pipeline=pipe,
        setup_params={"fold": 5, "session_id": 7, "_date_column": "d"},
    )
    nb = nbformat.reads(nb_render(ctx).decode(), as_version=4)
    code = "\n".join(c.source for c in nb.cells if c.cell_type == "code")
    assert "ClassificationExperiment" in code and "create_model('lr'" in code
    assert "'fold': 5" in code and "'C': 2.0" in code
    assert "_notes" not in code and "_date_column" not in code
    assert "mlflow" not in code


def test_training_notebook_is_an_export_format() -> None:
    from pycaret_server.api import runs

    assert "training_notebook" in runs._EXPORT_FORMATS


def test_new_engine_steps_have_a_reason_for_onnx() -> None:
    from pycaret.steps.autofe import onnx_blocker

    for step in ("target_encoding_plus", "lag_features", "stability_selection"):
        assert onnx_blocker(step)


def test_onnx_refuses_the_new_transformers_with_a_reason() -> None:
    from pycaret_server.exports import onnx_graph

    class _LagFeaturesTransformer:  # same class name as the engine's
        pass

    assert onnx_graph.display_name(_LagFeaturesTransformer()) == "Lag features"
    assert "series" in onnx_graph._NO_ONNX_REASON["_LagFeaturesTransformer"]
