"""The pipeline version diff engine (pure function, no database)."""

from __future__ import annotations

from pycaret_server.pipeline_diff import (
    MAX_ITEMS,
    MAX_PARAMS,
    MAX_VALUE_CHARS,
    diff_specs,
    diff_steps,
)


def step(sid, typ="standard_scaler", columns=(), params=None, enabled=True):
    return {
        "id": sid,
        "type": typ,
        "columns": list(columns),
        "params": params or {},
        "enabled": enabled,
    }


def spec(steps=(), selection=None, dataset="d1", name="P", target="y"):
    return {
        "steps": list(steps),
        "model_selection": selection if selection is not None else {"mode": "single", "model_id": "lr"},
        "dataset_id": dataset,
        "name": name,
        "target": target,
    }


def test_identical_versions_have_no_changes():
    a = spec([step("s1", columns=["x"])])
    d = diff_specs(a, spec([step("s1", columns=["x"])]), task="classification")
    assert d["identical"] is True
    assert d["steps"]["counts"] == {"added": 0, "removed": 0, "changed": 0}
    assert d["dataset"] is None and d["truncated"] is False


def test_steps_added_and_removed():
    a = spec([step("s1", "drop_columns", ["id"])])
    b = spec([step("s2", "standard_scaler", ["x"])])
    d = diff_specs(a, b, task="classification")
    assert [s["type"] for s in d["steps"]["removed"]] == ["drop_columns"]
    assert [s["type"] for s in d["steps"]["added"]] == ["standard_scaler"]
    assert d["steps"]["added"][0]["index"] == 1
    assert d["identical"] is False


def test_step_changed_per_column_and_per_parameter():
    a = spec([step("s1", "pca", ["a", "b"], {"n": 2, "whiten": False})])
    b = spec([step("s1", "pca", ["b", "c"], {"n": 3, "seed": 1}, enabled=False)])
    [c] = diff_specs(a, b)["steps"]["changed"]
    assert c["enabled"] == {"from": True, "to": False}
    assert c["columns"] == {"added": ["c"], "removed": ["a"]}
    by_key = {p["key"]: p for p in c["params"]}
    assert by_key["n"] == {"key": "n", "kind": "changed", "from": 2, "to": 3}
    assert by_key["whiten"]["kind"] == "removed" and by_key["whiten"]["to"] is None
    assert by_key["seed"]["kind"] == "added" and by_key["seed"]["from"] is None


def test_column_order_alone_is_not_a_change():
    a = spec([step("s1", columns=["a", "b"])])
    b = spec([step("s1", columns=["b", "a"])])
    assert diff_specs(a, b)["identical"] is True


def test_recreated_step_with_a_new_id_is_matched_by_type():
    a = spec([step("s1", "pca", ["a"], {"n": 2})])
    b = spec([step("zz", "pca", ["a"], {"n": 5})])
    d = diff_steps(a["steps"], b["steps"])
    assert d["counts"] == {"added": 0, "removed": 0, "changed": 1}
    assert d["changed"][0]["params"][0]["to"] == 5


def test_identical_settings_win_over_leftovers_when_ids_differ():
    a = [step("a1", "pca", ["a"], {"n": 2}), step("a2", "pca", ["b"], {"n": 9})]
    b = [step("b1", "pca", ["b"], {"n": 9}), step("b2", "pca", ["a"], {"n": 2})]
    d = diff_steps(a, b)
    assert d["counts"] == {"added": 0, "removed": 0, "changed": 0}
    assert d["reordered"] is True


def test_same_id_with_another_type_is_removed_and_added():
    d = diff_steps([step("s1", "pca")], [step("s1", "standard_scaler")])
    assert d["counts"] == {"added": 1, "removed": 1, "changed": 0}


def test_reorder_is_reported():
    a = [step("s1", "pca"), step("s2", "standard_scaler")]
    b = [step("s2", "standard_scaler"), step("s1", "pca")]
    d = diff_specs(spec(a), spec(b))
    assert d["steps"]["reordered"] is True
    assert d["identical"] is False


def test_recipe_variants():
    sel_a = {
        "mode": "compare",
        "models": [{"id": "lr", "mode": "auto", "params": {}}],
        "recipe_variants": [
            {"id": "v1", "name": "Plain", "steps": [step("t1", "pca", ["a"], {"n": 2})]},
            {"id": "v2", "name": "Old", "steps": []},
        ],
    }
    sel_b = {
        "mode": "compare",
        "models": [{"id": "lr", "mode": "auto", "params": {}}],
        "recipe_variants": [
            {"id": "v1", "name": "Plain+", "steps": [step("t1", "pca", ["a"], {"n": 4})]},
            {"id": "v3", "name": "New", "steps": [step("t2")]},
        ],
    }
    r = diff_specs(spec(selection=sel_a), spec(selection=sel_b), task="classification")["recipes"]
    assert r["counts"] == {"added": 1, "removed": 1, "changed": 1}
    assert r["added"][0] == {"id": "v3", "name": "New", "steps": 1}
    assert r["changed"][0]["renamed_from"] == "Plain"
    assert r["changed"][0]["steps"]["changed"][0]["params"][0]["to"] == 4


def test_forecast_pipelines_ignore_recipes():
    sel_a = {"mode": "compare", "models": [{"id": "naive", "mode": "auto", "params": {}}]}
    sel_b = {
        "mode": "compare",
        "models": [{"id": "naive", "mode": "auto", "params": {}, "recipe": {"mode": "auto"}}],
        "recipe_variants": [{"id": "v1", "name": "X", "steps": []}],
        "validation": {"fold": 3},
        "forecast": {"fh": 12},
    }
    d = diff_specs(spec(selection=sel_a), spec(selection=sel_b), task="time_series")
    assert d["recipes"]["counts"] == {"added": 0, "removed": 0, "changed": 0}
    assert d["models"]["counts"]["changed"] == 0
    assert d["validation"] == []
    assert d["forecast"][0]["key"] == "fh" and d["forecast"][0]["to"] == 12


def test_models_added_removed_manual_params_and_tuning():
    sel_a = {
        "mode": "compare",
        "models": [
            {"id": "lr", "mode": "manual", "params": {"C": 1.0}},
            {"id": "rf", "mode": "auto", "params": {}},
        ],
        "n_select": 1,
    }
    sel_b = {
        "mode": "compare",
        "models": [
            {
                "id": "lr",
                "mode": "manual",
                "params": {"C": 0.5},
                "tuning": {"method": "random", "n_iter": 10},
            },
            {"id": "xgb", "mode": "auto", "params": {}},
        ],
        "n_select": 3,
        "sort": "AUC",
    }
    m = diff_specs(spec(selection=sel_a), spec(selection=sel_b), task="classification")["models"]
    assert [e["id"] for e in m["added"]] == ["xgb"]
    assert [e["id"] for e in m["removed"]] == ["rf"]
    [lr] = m["changed"]
    assert lr["params"][0] == {"key": "C", "kind": "changed", "from": 1.0, "to": 0.5}
    assert lr["tuning"]["from"] is None and lr["tuning"]["to"]["method"] == "random"
    assert {o["key"] for o in m["options"]} == {"n_select", "sort"}


def test_tuning_method_none_equals_no_tuning():
    a = {"mode": "compare", "models": [{"id": "lr", "mode": "auto", "params": {}}]}
    b = {
        "mode": "compare",
        "models": [{"id": "lr", "mode": "auto", "params": {}, "tuning": {"method": "none"}}],
    }
    assert diff_specs(spec(selection=a), spec(selection=b))["identical"] is True


def test_legacy_selection_shapes_compare_with_models_lists():
    a = {"mode": "single", "model_id": "lr"}
    b = {"mode": "compare", "models": [{"id": "lr", "mode": "auto", "params": {}}]}
    assert diff_specs(spec(selection=a), spec(selection=b))["models"]["counts"] == {
        "added": 0,
        "removed": 0,
        "changed": 0,
    }


def test_recipe_choice_of_an_algorithm_changes():
    variants = [{"id": "v1", "name": "Plain", "steps": []}]
    a = {"mode": "compare", "models": [{"id": "lr", "mode": "auto", "params": {}}]}
    b = {
        "mode": "compare",
        "models": [
            {"id": "lr", "mode": "auto", "params": {}, "recipe": {"mode": "custom", "variant_id": "v1"}}
        ],
        "recipe_variants": variants,
    }
    [c] = diff_specs(spec(selection=a), spec(selection=b), task="classification")["models"]["changed"]
    assert c["recipe"]["from"]["mode"] == "base"
    assert c["recipe"]["to"] == {"mode": "custom", "variant_id": "v1", "name": "Plain"}


def test_validation_dataset_and_name_changes():
    a = spec(selection={"mode": "single", "model_id": "lr", "validation": {"fold": 5}})
    b = spec(
        selection={"mode": "single", "model_id": "lr", "validation": {"fold": 10, "fold_groups": "g"}},
        dataset="d2",
        name="Q",
        target="z",
    )
    d = diff_specs(a, b, task="classification")
    assert {v["key"] for v in d["validation"]} == {"fold", "fold_groups"}
    assert d["dataset"] == {"from": "d1", "to": "d2"}
    assert d["name"] == {"from": "P", "to": "Q"}
    assert d["target"] == {"from": "y", "to": "z"}


def test_huge_pipelines_are_capped_but_counts_are_true():
    n = MAX_ITEMS + 50
    a = spec([])
    b = spec([step(f"s{i}", "standard_scaler", [f"c{i}"]) for i in range(n)])
    d = diff_specs(a, b)
    assert len(d["steps"]["added"]) == MAX_ITEMS
    assert d["steps"]["counts"]["added"] == n
    assert d["summary"]["steps"]["added"] == n
    assert d["truncated"] is True


def test_many_parameters_and_long_values_are_capped():
    many = {f"k{i}": i for i in range(MAX_PARAMS + 10)}
    d = diff_specs(spec([step("s1", params={})]), spec([step("s1", params=many)]))
    assert len(d["steps"]["changed"][0]["params"]) == MAX_PARAMS
    assert d["truncated"] is True
    big = {"mapping": {f"col{i}": f"name{i}" for i in range(200)}}
    d = diff_specs(spec([step("s1", params={})]), spec([step("s1", params=big)]))
    value = d["steps"]["changed"][0]["params"][0]["to"]
    assert isinstance(value, str) and len(value) <= MAX_VALUE_CHARS + 1
    assert d["truncated"] is True


def test_garbage_input_does_not_raise():
    d = diff_specs(
        {"steps": "nope", "model_selection": None},
        {"steps": [1, None, {"id": 3}], "model_selection": {"models": "x"}},
    )
    assert d["steps"]["counts"]["added"] == 1
