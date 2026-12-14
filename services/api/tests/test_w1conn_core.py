"""w1-connectors core: the spec catalogue, options, coded errors, incremental sync, plan caps.

Everything here is pure (no client library, no network) except the API tests at the bottom,
which use the in-process app.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.connectors import errors as cerr
from pycaret_server.connectors import incremental, options
from pycaret_server.connectors.spec import (
    COMMON_OPTION_KEYS,
    GROUPS,
    Field,
    all_specs,
    option_keys,
    role_gated_kinds,
    spec_for,
)
from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources import sql_guard
from pycaret_server.datasources.factory import availability, catalogue, list_kinds, maturity

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
#: Licences the owner allows (a "/" joins alternatives we may choose from).
ALLOWED_LICENSES = {"MIT", "BSD-3-Clause", "BSD-2-Clause", "Apache-2.0", "ISC", "PSF-2.0", "UPL-1.0"}
#: Registered kinds that are deliberately not gallery entries (uploads, hubs, internal).
NOT_IN_GALLERY = {
    "csv_upload",
    "excel_upload",
    "parquet_upload",
    "derived",
    "images",
    "parquet_dataset",
    "huggingface",
    "wandb",
    "comet",
}


def _extras() -> dict[str, list[str]]:
    data = tomllib.loads(PYPROJECT.read_text())
    return data["project"]["optional-dependencies"]


# ------------------------------------------------------------------ catalogue


def test_every_group_is_known_and_every_gallery_group_has_sources() -> None:
    specs = all_specs()
    used = {s.group for s in specs.values()} | {g for s in specs.values() for g in s.also_in}
    assert used <= set(GROUPS)
    # Files, databases, the three clouds, NoSQL, warehouses and APIs all have entries.
    assert set(GROUPS) <= used


def test_every_registered_driver_has_a_spec_except_the_hidden_ones() -> None:
    missing = [k for k in list_kinds() if k not in all_specs() and k not in NOT_IN_GALLERY]
    assert not missing, f"add a spec for {missing}"


def test_every_spec_that_is_a_connection_has_a_driver() -> None:
    registered = set(list_kinds())
    orphans = [
        k
        for k, s in all_specs().items()
        if not s.upload_format and s.group != "files" and k not in registered
    ]
    assert not orphans, f"specs without a driver: {orphans}"


def test_spec_dialects_are_known_to_the_sql_guard() -> None:
    for kind, s in all_specs().items():
        if s.sql:
            assert s.dialect, kind
            assert sql_guard.dialect_of(s.dialect) in sql_guard.SQL_DIALECTS, kind
        else:
            assert s.dialect is None or "sql" not in s.capabilities, kind


def test_fields_are_well_formed_and_never_collide_with_server_only_keys() -> None:
    from pycaret_server.datasources.uploads import SERVER_ONLY_CONFIG_KEYS

    for kind, s in all_specs().items():
        keys = [f.key for f in (*s.fields, *s.options)]
        assert len(keys) == len(set(keys)), f"{kind}: duplicate field keys"
        for f in (*s.fields, *s.options):
            assert re.fullmatch(r"[a-z][a-z0-9_]*", f.key), f"{kind}.{f.key}"
            assert f.key not in SERVER_ONLY_CONFIG_KEYS, f"{kind}.{f.key} is server-only"
            if f.type == "select":
                assert f.options
        assert 2 <= len(s.badge) <= 4


def test_licences_are_permissive_and_each_package_is_in_its_extra() -> None:
    extras = _extras()
    for kind, s in all_specs().items():
        if s.package is None:
            continue
        for lic in (s.license or "").split("/"):
            lic = lic.strip()
            assert lic.split(" ")[0] in ALLOWED_LICENSES or "pre-existing" in s.license, (
                kind,
                s.license,
            )
        assert s.extra in extras, f"{kind}: extra {s.extra!r} is not in pyproject"
        base = re.split(r"[\[<>=!~ ]", s.package)[0].lower().replace("_", "-")
        listed = " ".join(extras[s.extra]).lower().replace("_", "-")
        assert base in listed, f"{kind}: {s.package} is not in the {s.extra} extra"


def test_a_spec_rejects_bad_input() -> None:
    from pycaret_server.connectors.spec import ConnectorSpec

    with pytest.raises(ValueError):
        ConnectorSpec("x", "X", "nowhere", "XX")
    with pytest.raises(ValueError):
        ConnectorSpec("x", "X", "databases", "X")
    with pytest.raises(ValueError):
        ConnectorSpec("x", "X", "databases", "XX", fields=(Field("a", type="select"),))
    with pytest.raises(ValueError):
        ConnectorSpec("x", "X", "databases", "XX", capabilities=frozenset({"fly"}))


def test_factory_catalogue_carries_the_spec_and_availability() -> None:
    rows = {r["kind"]: r for r in catalogue()}
    pg = rows["postgres"]
    assert pg["spec"]["group"] == "databases" and pg["spec"]["legacy_form"] is True
    assert pg["maturity"] == "stable"
    for kind, row in rows.items():
        ok, pkg = availability(kind)
        assert row["available"] is ok and row["missing_package"] == pkg
        assert row["maturity"] == maturity(kind)


def test_role_gating_covers_every_connection_but_not_files_or_public_http() -> None:
    gated = role_gated_kinds()
    assert "postgres" in gated and "s3" in gated
    assert "http" not in gated
    assert not any(k.startswith("file_") for k in gated)


# -------------------------------------------------------------------- options


def test_options_keep_only_known_keys_and_store_json_as_text() -> None:
    out = options.clean(
        "postgres",
        {"limit": 5, "incremental_key": "id", "evil": "x", "filter": None, "sample_size": ""},
    )
    assert out == {"limit": 5, "incremental_key": "id"}
    kind = next((k for k, s in all_specs().items() if "filter" in {f.key for f in s.options}), None)
    if kind:
        got = options.clean(kind, {"filter": {"a": {"$gt": 1}}})
        assert json.loads(got["filter"]) == {"a": {"$gt": 1}}
    assert option_keys("no-such-kind") == frozenset(COMMON_OPTION_KEYS)


def test_options_refuse_a_huge_text() -> None:
    from pycaret_server.errors import ApiError

    with pytest.raises(ApiError) as e:
        options.clean("postgres", {"incremental_key": "x" * 9000})
    assert e.value.code == "connector_option_too_long"


def test_collection_kinds_are_not_split_on_a_dot() -> None:
    assert options.is_collection_kind("postgres") is False
    assert options.is_collection_kind("s3") is False
    mongo = spec_for("mongodb")
    assert mongo is None or options.is_collection_kind("mongodb") is True


# ------------------------------------------------------------- coded errors


def test_new_error_codes_have_text_and_are_found_from_the_stored_message() -> None:
    for code in cerr.ALL_CODES:
        text = ce.MESSAGES[code]
        assert text and ce.code_for_message(text) == code
        assert "plan" not in text.lower() and "upgrade" not in text.lower()
        assert "sales" not in text.lower()


def test_library_exceptions_are_classified_by_module_and_name() -> None:
    def exc(module: str, name: str, *args, **attrs) -> Exception:
        cls = type(name, (Exception,), {"__module__": module})
        e = cls(*args)
        for k, v in attrs.items():
            setattr(e, k, v)
        return e

    assert ce.classify_connect_error(exc("pymongo.errors", "ServerSelectionTimeoutError")).code == "host_unreachable"
    assert ce.classify_connect_error(exc("pymongo.errors", "OperationFailure", "bad auth", code=18)).code == "auth_failed"
    assert ce.classify_connect_error(exc("pymongo.errors", "OperationFailure", "ns", code=26)).code == "collection_not_found"
    assert ce.classify_connect_error(exc("redis.exceptions", "AuthenticationError")).code == "auth_failed"
    assert ce.classify_connect_error(exc("cassandra.cluster", "NoHostAvailable")).code == "host_unreachable"
    assert ce.classify_connect_error(exc("pyodbc", "Error", "Can't open lib 'ODBC Driver 18'")).code == "odbc_driver_missing"
    assert ce.classify_connect_error(exc("azure.core.exceptions", "ClientAuthenticationError")).code == "iam_auth_failed"
    aws = exc("botocore.exceptions", "ClientError", response={"Error": {"Code": "ExpiredTokenException"}})
    assert ce.classify_connect_error(aws).code == "token_expired"
    throttled = exc("botocore.exceptions", "ClientError", response={"Error": {"Code": "ThrottlingException"}})
    assert ce.classify_connect_error(throttled).code == "quota_exceeded"
    # Existing behaviour is untouched: Google auth failures stay auth_failed.
    assert ce.classify_connect_error(exc("google.auth.exceptions", "RefreshError", "invalid_grant")).code == "auth_failed"


def test_a_failing_classifier_never_breaks_the_test() -> None:
    def boom(_e: BaseException) -> str:
        raise RuntimeError("bug")

    cerr.register_classifier(boom)
    try:
        assert cerr.extra_code(ValueError("x")) is None
    finally:
        cerr._CLASSIFIERS.remove(boom)  # noqa: SLF001


# ------------------------------------------------------------ incremental sync


def test_watermark_of_numbers_dates_and_text() -> None:
    pd = pytest.importorskip("pandas")
    assert incremental.compute_watermark(pd.Series([1, 5, 3])) == 5
    assert incremental.compute_watermark(pd.Series([None, None], dtype="float64")) is None
    assert incremental.compute_watermark(pd.Series(["2026-01-01", "2026-03-05"])) == "2026-03-05"
    assert (
        incremental.compute_watermark(pd.Series(["2026-01-01 10:00:00", "2026-01-02 08:30:00"]))
        == "2026-01-02 08:30:00"
    )
    assert incremental.compute_watermark(pd.Series(["a", "c", "b"])) == "c"


def test_literal_is_quoted_typed_and_refuses_unsafe_text() -> None:
    assert incremental.literal(7, "postgres") == "7"
    assert incremental.literal("o'brien", "postgres") == "'o''brien'"
    assert incremental.literal("2026-01-02", "oracle") == "DATE '2026-01-02'"
    assert incremental.literal("2026-01-02 03:04:05", "trino") == "TIMESTAMP '2026-01-02 03:04:05'"
    assert incremental.literal("2026-01-02 03:04:05", "postgres") == "'2026-01-02 03:04:05'"
    for bad in ("a\\b", "x\x00y", "line\nbreak", "z" * 300):
        with pytest.raises(sql_guard.InvalidNameError):
            incremental.literal(bad, "mysql")
    with pytest.raises(sql_guard.InvalidNameError):
        incremental.literal(True, "mysql")
    with pytest.raises(sql_guard.InvalidNameError):
        incremental.literal(float("nan"), "mysql")


def test_wrap_query_adds_the_condition_only_with_a_watermark() -> None:
    q = 'SELECT * FROM "t"'
    quote = lambda n: '"' + n + '"'  # noqa: E731
    assert incremental.wrap_query(q, {}, "postgres", quote) == q
    cfg = {"_increment": {"key": "id", "after": 10}}
    assert (
        incremental.wrap_query(q, cfg, "postgres", quote)
        == 'SELECT * FROM (SELECT * FROM "t") AS _pc_inc WHERE "id" > 10'
    )
    # Oracle takes no AS before a derived-table alias.
    assert " _pc_inc WHERE" in incremental.wrap_query(q, cfg, "oracle", quote)
    assert " AS _pc_inc" not in incremental.wrap_query(q, cfg, "oracle", quote)


def test_finish_appends_and_upserts() -> None:
    pd = pytest.importorskip("pandas")
    prev = pd.DataFrame({"id": [1, 2], "v": ["a", "b"]})
    plan = incremental.Plan("id", None, 2, prev, "h")
    new = pd.DataFrame({"id": [3], "v": ["c"], "extra": [1]})
    merged, unchanged = incremental.finish(plan, new)
    assert not unchanged and merged["id"].tolist() == [1, 2, 3] and "extra" in merged.columns
    # Unchanged when nothing new arrived.
    same, unchanged = incremental.finish(plan, new.iloc[0:0])
    assert unchanged and same is prev
    # An upsert replaces the older copy of a changed row.
    plan_u = incremental.Plan("updated", "id", 5, pd.DataFrame({"id": [1, 2], "updated": [1, 5]}), "h")
    out, _ = incremental.finish(plan_u, pd.DataFrame({"id": [2], "updated": [9]}))
    assert out.sort_values("id")["updated"].tolist() == [1, 9]
    # A first import (no previous version) is just the read.
    assert incremental.finish(None, new)[0] is new


def test_enabled_needs_a_key_and_not_full_refresh() -> None:
    assert not incremental.enabled({})
    assert incremental.enabled({"incremental_key": "id"})
    assert not incremental.enabled({"incremental_key": "id", "incremental_full": True})
    assert incremental.enabled({"incremental_key": "id", "incremental_full": "false"})


# ----------------------------------------------------------- document base


class _FakeDocs:
    """Minimal DocumentDriver over a list of dicts (no client library)."""

    def make(self, docs):
        from pycaret_server.connectors.document import DocumentDriver

        outer = docs

        class Fake(DocumentDriver):
            kind = "fake"

            def _connect(self, config, secret):
                return object()

            def _close(self, client):
                return None

            def _ping(self, client, config):
                return None

            def _names(self, client, config):
                return ["b", "a"]

            def _documents(self, client, config, *, target, limit, increment):
                rows = [d for d in outer if increment is None or d[increment.key] > increment.after]
                yield from rows[:limit]

            def _estimate(self, client, config, target):
                return len(outer)

        return Fake()


def test_document_driver_flattens_infers_and_caps() -> None:
    pytest.importorskip("pandas")
    docs = [{"id": i, "a": {"b": i, "c": [1, 2]}} for i in range(5)]
    d = _FakeDocs().make(docs)
    assert d.list_tables(config={}, secret_value=None) == ["a", "b"]
    desc = d.introspect(config={"collection": "a"}, secret_value=None, sample_rows=2)
    assert [c["name"] for c in desc.columns] == ["id", "a.b", "a.c"]
    assert desc.row_count == 5 and len(desc.sample_rows) == 2
    assert d.describe_table(config={}, secret_value=None, table="a")[0]["name"] == "id"
    df = d.read_full(config={"collection": "a"}, secret_value=None)
    assert len(df) == 5 and df["a.c"].iloc[0] == "[1, 2]"
    # The reader's limit truncates on purpose; the plan's cap is an error.
    assert len(d.read_full(config={"collection": "a", "limit": 2}, secret_value=None)) == 2
    with pytest.raises(sql_guard.RowCapExceededError):
        d.read_full(config={"collection": "a", "_row_cap": 3}, secret_value=None)
    # Incremental: only rows newer than the stamped watermark.
    inc = d.read_full(
        config={"collection": "a", "_increment": {"key": "id", "after": 2}}, secret_value=None
    )
    assert inc["id"].tolist() == [3, 4]
    with pytest.raises(sql_guard.InvalidNameError):
        d.read_full(config={}, secret_value=None)


def test_common_coercion_and_json_options() -> None:
    import datetime as dt
    import decimal
    import uuid

    from pycaret_server.connectors import common

    assert common.jsonable_cell(decimal.Decimal("1.5")) == 1.5
    assert common.jsonable_cell(dt.date(2026, 1, 2)) == "2026-01-02"
    assert common.jsonable_cell(b"hi") == "hi"
    assert common.jsonable_cell(b"\xff\xfe") == "//4="
    assert common.jsonable_cell({"a": {1, 2}}) == '{"a": "[1, 2]"}'
    assert common.jsonable_cell(uuid.UUID(int=1)).endswith("0001")
    assert common.flatten_doc({"a": {"b": {"c": {"d": {"e": 1}}}}}, max_depth=2) == {
        "a.b": '{"c": {"d": {"e": 1}}}'
    }
    assert common.projection_list("a, b") == ["a", "b"] and common.projection_list('["x"]') == ["x"]
    with pytest.raises(Exception) as e:
        common.json_option("{bad", what="filter")
    assert getattr(e.value, "code", None) == cerr.INVALID_FILTER
    with pytest.raises(Exception):
        common.reject_operators({"a": [{"$where": "1"}]}, frozenset({"$where"}))
    assert common.user_limit({"limit": "3"}) == 3 and common.user_limit({}) is None
    with pytest.raises(sql_guard.InvalidNameError):
        common.user_limit({"limit": "0"})


# ------------------------------------------------------------ API (in process)


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def test_catalog_route_lists_groups_specs_and_gaps(world: World) -> None:
    r = world.client.get("/api/v1/connectors/catalog")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["groups"] == list(GROUPS)
    kinds = {c["kind"] for c in body["connectors"]}
    assert {"postgres", "s3", "bigquery", "http"} <= kinds
    pg = next(c for c in body["connectors"] if c["kind"] == "postgres")
    assert pg["registered"] is True and pg["legacy_form"] is True and "available" in pg
    assert {g["kind"] for g in body["gaps"]} >= {"sftp", "db2"}
    assert all(g["alternative"] for g in body["gaps"])


def test_describe_a_table_through_the_driver(world: World, monkeypatch) -> None:
    from pycaret_server.connectors import browse

    seen = {}

    def fake(driver, config, secret, table):
        seen.update(kind=driver.kind, table=table, secret=secret)
        return [{"name": "id", "dtype": "int64", "nullable": False, "sample": None}]

    monkeypatch.setattr(browse, "describe_table", fake)
    r = world.client.post(
        f"/api/v1/workspaces/{world.ws}/connections",
        headers=world.h("admin"),
        json={"name": "pg", "kind": "postgres", "config": {"host": "h", "database": "d"}},
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    d = world.client.get(
        f"/api/v1/workspaces/{world.ws}/connections/{cid}/describe",
        params={"table": "public.orders"},
        headers=world.h("admin"),
    )
    assert d.status_code == 200, d.text
    assert d.json()["columns"][0]["name"] == "id"
    assert seen["kind"] == "postgres" and seen["table"] == "public.orders"
    # A viewer may not browse customer data.
    v = world.client.get(
        f"/api/v1/workspaces/{world.ws}/connections/{cid}/describe",
        params={"table": "x"},
        headers=world.h("viewer"),
    )
    assert v.status_code == 403


def test_connection_quota_counts_every_kind(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    monkeypatch.setenv("PYCARET_PLAN_LIMITS", json.dumps({"evaluation": {"max_connections": 2}}))
    get_settings.cache_clear()
    try:
        for i in range(2):
            r = world.client.post(
                f"/api/v1/workspaces/{world.ws}/connections",
                headers=world.h("admin"),
                json={"name": f"c{i}", "kind": "http", "config": {"url": "https://example.invalid/x"}},
            )
            assert r.status_code == 201, r.text
        r = world.client.post(
            f"/api/v1/workspaces/{world.ws}/connections",
            headers=world.h("admin"),
            json={"name": "c3", "kind": "postgres", "config": {"host": "h", "database": "d"}},
        )
        assert r.status_code == 402 and r.json()["code"] == "connection_limit"
        text = json.dumps(r.json()).lower()
        assert "upgrade" not in text and "contact sales" not in text
        usage = world.client.get(
            f"/api/v1/workspaces/{world.ws}/billing", headers=world.h("admin")
        ).json()
        row = next(u for u in usage["usage"] if u["key"] == "connections")
        assert row["current"] == 2 and row["max"] == 2
        assert usage["limits"]["max_connections"] == 2
        assert "max_connector_import_rows" in usage["limits"]
    finally:
        get_settings.cache_clear()


def test_row_cap_is_stamped_from_the_plan_and_never_from_a_stored_config(world: World, monkeypatch) -> None:
    from pycaret_server.api.connections import stamp_caps
    from pycaret_server.config import get_settings
    from pycaret_server.db import session as sess_mod

    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    get_settings.cache_clear()
    try:
        with sess_mod.session_factory() as db:
            cfg = stamp_caps(db, world.ws, "postgres", {"_row_cap": 10**9})
            assert cfg["_row_cap"] == 250_000  # the evaluation default replaced the forged value
    finally:
        get_settings.cache_clear()
    from pycaret_server.datasources.uploads import strip_server_only_keys

    assert "_row_cap" not in strip_server_only_keys({"_row_cap": 1, "_increment": {}, "host": "h"})


def test_row_cap_scope_lowers_max_rows_only_inside_the_block() -> None:
    base = sql_guard.max_rows()
    with sql_guard.row_cap_scope({"_row_cap": 10}):
        assert sql_guard.max_rows() == 10
    assert sql_guard.max_rows() == base
    with sql_guard.row_cap_scope({"_row_cap": base * 10}):
        assert sql_guard.max_rows() == base  # a plan cap never raises the server's own cap
    with sql_guard.row_cap_scope(None):
        assert sql_guard.max_rows() == base
