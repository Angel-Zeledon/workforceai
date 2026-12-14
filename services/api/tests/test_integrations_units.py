"""Pure-logic tests of the wave 13 integrations (no network, no optional packages needed)."""

from __future__ import annotations

import pytest

from pycaret_server.interop import huggingface as hf
from pycaret_server.interop import runs as run_import
from pycaret_server.interop.errors import InteropError


@pytest.mark.parametrize(
    ("lic", "cls"),
    [
        (["apache-2.0"], "permissive"),
        ("mit", "permissive"),
        (["cc-by-nc-4.0"], "non_commercial"),
        (["cc-by-sa-4.0"], "conditional"),
        (["openrail"], "conditional"),
        (["other"], "unknown"),
        ([], "unknown"),
        (None, "unknown"),
    ],
)
def test_license_class(lic, cls):
    assert hf.license_class(lic) == cls


def test_require_acceptance():
    perm = {"license": ["mit"], "license_class": "permissive"}
    hf.require_acceptance(perm, accept_license=False)
    nc = {"license": ["cc-by-nc-4.0"], "license_class": "non_commercial"}
    with pytest.raises(InteropError) as e:
        hf.require_acceptance(nc, accept_license=False)
    assert e.value.code == "hf_license_needs_acceptance"
    hf.require_acceptance(nc, accept_license=True)


@pytest.mark.parametrize("bad", ["", "a/b/c", "../x", "a b/c", "x/" + "y" * 200])
def test_repo_id_rejected(bad):
    with pytest.raises(InteropError):
        hf.check_repo_id(bad)


def test_pick_model_files_skips_pickles():
    card = {
        "files": [
            {"name": "model.safetensors", "size": 10},
            {"name": "pytorch_model.bin", "size": 10},
            {"name": "config.json", "size": 1},
        ]
    }
    names = [f["name"] for f in hf.pick_model_files(card, max_bytes=100)]
    assert names == ["model.safetensors", "config.json"]


def test_pick_model_files_only_pickles_and_too_large():
    with pytest.raises(InteropError) as e:
        hf.pick_model_files({"files": [{"name": "w.pt", "size": 1}]}, max_bytes=100)
    assert e.value.code == "hf_no_safe_files"
    with pytest.raises(InteropError) as e:
        hf.pick_model_files({"files": [{"name": "w.safetensors", "size": 500}]}, max_bytes=100)
    assert e.value.code == "hf_too_large"


def test_model_card_has_license_and_metrics():
    text = hf.render_model_card(
        name="m", license_id="apache-2.0", task=None, metrics={"auc": 0.91234},
        params={"k": 1}, export_format="onnx", source_note="n",
    )
    assert "license: apache-2.0" in text and "0.9123" in text


def test_translate_hub_errors():
    class GatedRepoError(Exception):
        pass

    class RepositoryNotFoundError(Exception):
        pass

    assert hf.translate(GatedRepoError()).code == "hf_gated_no_access"
    assert hf.translate(RepositoryNotFoundError()).code == "hf_repo_not_found"


def test_flatten_and_thin():
    assert run_import.flatten({"a": {"b": 1}, "c": 2}) == {"a.b": 1, "c": 2}
    pts = [{"key": "loss", "value": float(i), "step": i} for i in range(1000)]
    out = run_import.thin(pts, 50)
    assert len(out) <= 50 and out[0]["step"] == 0 and out[-1]["step"] == 999


def test_clean_metrics_drops_nonfinite_and_adds_summary():
    ext = run_import.ExternalRun(
        external_id="r",
        metrics=[{"key": "a", "value": float("nan"), "step": 0}, {"key": "a", "value": 1.0, "step": 1}],
        summary={"a": 5, "b": 2.5, "c": "text"},
    )
    out = run_import.clean_metrics(ext, 100)
    assert {(p["key"], p["value"]) for p in out} == {("a", 1.0), ("b", 2.5)}


def test_wandb_name_validation():
    from pycaret_server.interop import wandb_source

    assert wandb_source.check_name("team-1", "entity") == "team-1"
    with pytest.raises(InteropError):
        wandb_source.check_name("a/b", "entity")


def test_databricks_sql_guard_accepts_select_rejects_write():
    from pycaret_server.datasources import sql_guard

    # ``limited_select`` only wraps; the read-only check is ``validate_readonly_query``.
    sql_guard.limited_select("databricks", sql_guard.validate_readonly_query("SELECT 1", dialect="databricks"), 10)
    with pytest.raises(sql_guard.QueryRejectedError):
        sql_guard.validate_readonly_query("DROP TABLE t", dialect="databricks")


def test_type_mapping_normalise_frame_is_noop_on_plain_frames():
    pd = pytest.importorskip("pandas")
    from pycaret_server.datasources.type_mapping import normalise_frame

    df = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    assert normalise_frame(df)["a"].tolist() == [1, 2]


def test_databricks_table_names_split_into_catalog_schema_table():
    from pycaret_server.datasources.databricks_driver import DatasourceDriverError, _parts

    base = {"catalog": "main", "schema": "dflt"}
    assert _parts({**base, "table": "orders"}) == ["`main`", "`dflt`", "`orders`"]
    assert _parts({**base, "table": "sales.orders"}) == ["`main`", "`sales`", "`orders`"]
    # The three-part name the catalog browser lists wins over the connection's defaults.
    assert _parts({**base, "table": "other.sales.orders"}) == ["`other`", "`sales`", "`orders`"]
    assert _parts({"table": "other.sales.orders"}) == ["`other`", "`sales`", "`orders`"]
    with pytest.raises(DatasourceDriverError):
        _parts({"table": "a.b.c.d"})


def test_databricks_three_part_table_reaches_the_driver_whole():
    from pycaret_server.api.connections import _target_config
    from pycaret_server.datasources.databricks_driver import _resolve_query
    from pycaret_server.db import Connection

    conn = Connection(name="dbx", kind="databricks", config={"server_hostname": "x", "catalog": "main"})
    cfg = _target_config(conn, "cat2.sales.orders", None)
    assert cfg["table"] == "cat2.sales.orders"
    assert "schema" not in cfg
    assert _resolve_query(cfg) == "SELECT * FROM `cat2`.`sales`.`orders`"
