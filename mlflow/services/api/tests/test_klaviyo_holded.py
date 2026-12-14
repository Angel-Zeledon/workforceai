"""Klaviyo (read + governed write-back) and Holded (read) connectors.

Every external API is mocked with ``respx``. The API shapes are the ones documented by the vendors
(see design-klaviyo.md for what could not be verified).
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from _project_world import World, client, make_world  # noqa: F401
from test_batch_predictions import _make_deployment
from test_crm_push import (  # noqa: F401
    _connection,
    _opt_out,
    _push,
    _real,
    _rule,
    _source,
    _wait,
    env,
    world,
)

from pycaret_server.datasources import get_driver, list_kinds, store_common
from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import StoreApiError

KL = "https://a.klaviyo.com/api"
HD = "https://api.holded.com/api/invoicing/v1"
N = 40


@pytest.fixture(autouse=True)
def _no_waiting(env, monkeypatch):  # after ``env``, which also silences the waits
    waits: list[float] = []
    monkeypatch.setattr(store_common, "_sleep", waits.append)
    return waits


def test_kinds_registered():
    assert {"klaviyo", "holded"} <= set(list_kinds())
    assert get_driver("klaviyo").push_tables == ("profiles",)
    assert get_driver("holded").push_tables == ()


# ------------------------------------------------------------------ Klaviyo: reading


def _profile(pid: str, email: str, suppression=None, consent="SUBSCRIBED") -> dict:
    return {
        "type": "profile",
        "id": pid,
        "attributes": {
            "email": email,
            "external_id": None,
            "created": "2026-01-01T00:00:00+00:00",
            "updated": "2026-02-01T00:00:00+00:00",
            "location": {"country": "ES", "city": "Madrid"},
            "properties": {},
            "subscriptions": {
                "email": {"marketing": {"consent": consent, "suppression": suppression or []}}
            },
        },
    }


@respx.mock
def test_profiles_auth_revision_cursor_pagination_and_suppression_mapping():
    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page[cursor]") == "c2":
            return httpx.Response(200, json={"data": [_profile("P2", "Bob@X.com", [{"reason": "USER_SUPPRESSED", "timestamp": "2026-03-01T00:00:00+00:00"}], "UNSUBSCRIBED")], "links": {"next": None}})
        return httpx.Response(
            200,
            json={"data": [_profile("P1", " Ana@X.com ")], "links": {"next": f"{KL}/profiles/?page%5Bcursor%5D=c2"}},
        )

    route = respx.get(url__regex=rf"{KL}/profiles/?(\?.*)?$").mock(side_effect=reply)
    df = get_driver("klaviyo").read_full(
        config={"table": "profiles", "since": "2026-01-31"}, secret_value="pk_secret"
    )
    first = route.calls[0].request
    assert first.headers["authorization"] == "Klaviyo-API-Key pk_secret"
    assert first.headers["revision"] == "2026-10-15"
    assert first.url.params["page[size]"] == "100"
    assert first.url.params["filter"] == "greater-than(updated,2026-01-31T00:00:00+00:00)"
    assert list(df["email"]) == ["ana@x.com", "bob@x.com"]
    assert list(df["customer_key"]) == ["ana@x.com", "bob@x.com"]
    assert list(df["email_suppressed"]) == [False, True]
    assert df["email_suppression_reason"].iloc[1] == "USER_SUPPRESSED"
    assert route.call_count == 2


@respx.mock
def test_revision_override_and_bad_values():
    route = respx.get(f"{KL}/profiles").mock(return_value=httpx.Response(200, json={"data": [], "links": {}}))
    get_driver("klaviyo").read_full(config={"table": "profiles", "revision": "2025-07-15"}, secret_value="k")
    assert route.calls[0].request.headers["revision"] == "2025-07-15"
    with pytest.raises(InvalidNameError):
        get_driver("klaviyo").read_full(config={"table": "profiles", "revision": "latest"}, secret_value="k")
    with pytest.raises(InvalidNameError):
        get_driver("klaviyo").read_full(config={"table": "profiles"}, secret_value=None)
    with pytest.raises(InvalidNameError):
        get_driver("klaviyo").read_full(config={"table": "profiles", "since": "yesterday"}, secret_value="k")


@respx.mock
def test_429_waits_retry_after_then_succeeds(_no_waiting):
    respx.get(f"{KL}/profiles").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json={"data": [_profile("P1", "a@x.com")], "links": {}}),
        ]
    )
    df = get_driver("klaviyo").read_full(config={"table": "profiles"}, secret_value="k")
    assert len(df) == 1 and 7.0 in _no_waiting


@respx.mock
def test_rejected_key_is_a_clear_error():
    respx.get(f"{KL}/profiles").mock(return_value=httpx.Response(401, json={"errors": []}))
    with pytest.raises(StoreApiError) as exc:
        get_driver("klaviyo").check_connection(config={}, secret_value="bad")
    assert exc.value.status == 401 and "bad" not in str(exc.value)


@respx.mock
def test_orders_come_from_placed_order_events_in_the_orders_shape():
    respx.get(f"{KL}/metrics").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"type": "metric", "id": "M0", "attributes": {"name": "Opened Email"}},
                    {"type": "metric", "id": "M1", "attributes": {"name": "Placed Order"}},
                ],
                "links": {},
            },
        )
    )

    def ev(i: str, pid: str, value: float) -> dict:
        return {
            "type": "event",
            "id": i,
            "attributes": {"datetime": "2026-03-01T10:00:00+00:00", "event_properties": {"$value": value, "OrderId": f"O{i}", "Items": [{}, {}]}},
            "relationships": {"profile": {"data": {"type": "profile", "id": pid}}},
        }

    route = respx.get(f"{KL}/events").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [ev("E1", "P1", 49.5), ev("E2", "PX", 10)],
                "included": [{"type": "profile", "id": "P1", "attributes": {"email": "Ana@X.com"}}],
                "links": {},
            },
        )
    )
    df = get_driver("klaviyo").read_full(config={"table": "orders"}, secret_value="k")
    req = route.calls[0].request
    assert req.url.params["filter"] == 'equals(metric_id,"M1")'
    assert req.url.params["include"] == "profile"
    assert list(df["order_id"]) == ["OE1", "OE2"]
    assert list(df["customer_key"]) == ["ana@x.com", "PX"]  # unknown profile: its id, never merged
    assert list(df["net_sales"]) == [49.5, 10.0] and list(df["items"]) == [2, 2]
    assert df["counts_as_sale"].all() and set(df["net_sales_basis"]) == {"klaviyo_event_value"}


@respx.mock
def test_missing_metric_and_unknown_event_table():
    respx.get(f"{KL}/metrics").mock(return_value=httpx.Response(200, json={"data": [], "links": {}}))
    with pytest.raises(StoreApiError, match="no metric called"):
        get_driver("klaviyo").read_full(config={"table": "email_clicks"}, secret_value="k")
    with pytest.raises(InvalidNameError):
        get_driver("klaviyo").read_full(config={"table": "events"}, secret_value="k")  # no metric named


# ------------------------------------------------------------------ Klaviyo: writing


def _lookup_reply(profiles: dict[str, tuple[str, bool]], by="email"):
    """Route for the lookup: ``{asked: (profile id, suppressed)}``."""

    def reply(request: httpx.Request) -> httpx.Response:
        data = []
        for asked, (pid, sup) in profiles.items():
            attrs = _profile(pid, asked if by == "email" else f"{pid}@x.com", [{"reason": "USER_SUPPRESSED"}] if sup else None)
            data.append(attrs)
        return httpx.Response(200, json={"data": data, "links": {}})

    return reply


@respx.mock
def test_push_sets_a_property_by_email_skips_unsubscribed_and_clears():
    respx.get(f"{KL}/profiles").mock(
        side_effect=_lookup_reply({"ana@x.com": ("P1", False), "bob@x.com": ("P2", True)})
    )
    patch = respx.patch(url__regex=rf"{KL}/profiles/P\d").mock(return_value=httpx.Response(200, json={}))
    res = get_driver("klaviyo").push(
        config={},
        secret_value="k",
        table="profiles",
        field_name="mymlflow_score",
        records=[
            {"id": "Ana@X.com", "value": "0.8123"},
            {"id": "bob@x.com", "value": "0.5"},
            {"id": "ghost@x.com", "value": "0.1"},
        ],
        id_property="email",
    )
    assert res.updated == 1 and res.skipped_ids == ["bob@x.com"] and res.failed_ids == ["ghost@x.com"]
    assert patch.call_count == 1
    req = patch.calls[0].request
    assert req.headers["content-type"] == "application/vnd.api+json"
    assert json.loads(req.content) == {
        "data": {"type": "profile", "id": "P1", "attributes": {"properties": {"mymlflow_score": "0.8123"}}}
    }
    # Clearing also reaches a suppressed profile and uses unset.
    patch.reset()
    res = get_driver("klaviyo").push(
        config={}, secret_value="k", table="profiles", field_name="mymlflow_score",
        records=[{"id": "bob@x.com", "value": ""}], id_property="email", clear=True,
    )
    assert res.updated == 1 and not res.skipped_ids
    body = json.loads(patch.calls[0].request.content)
    assert body["data"]["meta"] == {"patch_properties": {"unset": ["mymlflow_score"]}}
    assert body["data"]["attributes"] == {}


@respx.mock
def test_push_stops_on_a_rejected_key_and_rejects_bad_id_property():
    respx.get(f"{KL}/profiles").mock(side_effect=_lookup_reply({"P1": ("P1", False)}, by="id"))
    respx.patch(f"{KL}/profiles/P1").mock(return_value=httpx.Response(403))
    with pytest.raises(StoreApiError):
        get_driver("klaviyo").push(
            config={}, secret_value="k", table="profiles", field_name="mymlflow_x",
            records=[{"id": "P1", "value": "1"}],
        )
    with pytest.raises(InvalidNameError):
        get_driver("klaviyo").push(
            config={}, secret_value="k", table="profiles", field_name="mymlflow_x",
            records=[{"id": "P1", "value": "1"}], id_property="phone",
        )


# --------------------------------------------- Klaviyo: through the governed CRM push


def _klaviyo_world_mock():
    written: dict[str, dict[str, str]] = {}
    cleared: dict[str, set[str]] = {}
    suppressed = {"p5@x.com"}

    def lookup(request: httpx.Request) -> httpx.Response:
        filt = request.url.params["filter"]
        mails = [m for m in filt[filt.index("[") + 1 : filt.rindex("]")].replace('"', "").split(",") if m]
        data = [
            _profile("K" + m.split("@")[0], m, [{"reason": "USER_SUPPRESSED"}] if m in suppressed else None)
            for m in mails
        ]
        return httpx.Response(200, json={"data": data, "links": {}})

    def patch(request: httpx.Request) -> httpx.Response:
        data = json.loads(request.content)["data"]
        for k in (data.get("meta") or {}).get("patch_properties", {}).get("unset", []):
            cleared.setdefault(k, set()).add(data["id"])
        for k, v in (data["attributes"].get("properties") or {}).items():
            written.setdefault(k, {})[data["id"]] = v
        return httpx.Response(200, json={})

    respx.get(f"{KL}/profiles").mock(side_effect=lookup)
    respx.patch(url__regex=rf"{KL}/profiles/K.*").mock(side_effect=patch)
    return written, cleared


@respx.mock
def test_governed_push_to_klaviyo_opt_out_unsubscribed_control_and_clearing(world: World) -> None:
    w = world
    dep = _make_deployment(w.ws)
    _rule(w, dep)
    _opt_out(w, "p3@x.com")
    written, cleared = _klaviyo_world_mock()
    body = {
        "connection_id": _connection(w, "klaviyo", {}, "pk_x"),
        "data_source_id": _source(w),
        "target": "profiles",
        "id_column": "email",
        "id_property": "email",
        "control_pct": 30,
    }
    preview = _push(w, dep, body).json()
    assert preview["counts"]["opted_out"] == 1 and preview["counts"]["to_write"] == N - 1
    assert preview["fields"] == {
        "score": "mymlflow_score",
        "decision": "mymlflow_decision",
        "reasons": None,
    }
    run = _real(w, dep, body)
    c = run["counts"]
    assert run["status"] == "succeeded", run
    assert c["opted_out"] == 1 and c["suppressed_at_destination"] == 1  # p5 is unsubscribed in Klaviyo
    assert c["written"] == N - 2 and c["failed"] == 0
    decisions, scores = written["mymlflow_decision"], written["mymlflow_score"]
    assert "Kp3" not in decisions and "Kp5" not in decisions and "Kp5" not in scores
    assert set(decisions.values()) <= {"yes", "no", "control"}
    assert not {k for k, v in decisions.items() if v == "control"} & set(scores)  # control: no score
    # Somebody opts out later: both properties are removed from their profile.
    _opt_out(w, "p4@x.com")
    again = _real(w, dep, body)
    assert again["counts"]["cleared"] == 1
    assert cleared["mymlflow_score"] == {"Kp4"} and cleared["mymlflow_decision"] == {"Kp4"}


# ------------------------------------------------------------------ Holded


CONTACTS = [
    {"id": "c1", "name": "Ana SL", "email": "Ana@Empresa.es", "vatnumber": "B123", "type": "client"},
    {"id": "c2", "name": "Sin correo", "email": "", "type": "client"},
]


def _doc(i: str, contact: str, subtotal: float, total: float, **extra) -> dict:
    return {
        "id": i, "contact": contact, "contactName": "x", "docNumber": f"F-{i}", "date": 1767312000,
        "currency": "eur", "subtotal": subtotal, "total": total, "draft": None, "status": 1,
        "products": [{"name": "Servicio", "units": 2, "price": subtotal / 2, "discount": 0, "tax": 21, "sku": "S1"}],
        **extra,
    }


def _holded_routes(invoices: list, receipts: list | None = None, credits: list | None = None):
    def paged(rows):
        def reply(request: httpx.Request) -> httpx.Response:
            page = int(request.url.params.get("page", "1"))
            return httpx.Response(200, json=rows if page == 1 else [])
        return reply

    respx.get(f"{HD}/contacts").mock(side_effect=paged(CONTACTS))
    respx.get(f"{HD}/documents/invoice").mock(side_effect=paged(invoices))
    respx.get(f"{HD}/documents/salesreceipt").mock(side_effect=paged(receipts or []))
    respx.get(f"{HD}/documents/creditnote").mock(side_effect=paged(credits or []))


@respx.mock
def test_holded_orders_are_net_of_vat_drafts_and_cancelled_flagged_credit_notes_netted():
    invoices = [
        _doc("i1", "c1", 100.0, 121.0),
        _doc("i2", "c2", 50.0, 60.5),
        _doc("i3", "c1", 30.0, 36.3, draft=1),
        _doc("i4", "c1", 20.0, 24.2, status="Cancelled"),
    ]
    credits = [{**_doc("n1", "c1", 40.0, 48.4), "from": {"id": "i1", "docType": "invoice"}}]
    _holded_routes(invoices, [_doc("r1", "c2", 10.0, 12.1)], credits)
    drv = get_driver("holded")
    df = drv.read_full(config={"table": "orders", "since": "2026-01-01"}, secret_value="hk")
    by = df.set_index("order_id")
    assert by.loc["i1", "net_sales"] == 60.0 and by.loc["i1", "returns"] == 40.0  # 100 - credit note 40
    assert by.loc["i1", "taxes"] == 21.0 and by.loc["i1", "customer_key"] == "ana@empresa.es"
    assert by.loc["i2", "customer_key"] == "c2"  # no e-mail: the contact id
    assert bool(by.loc["i3", "counts_as_sale"]) is False and bool(by.loc["i3", "draft"]) is True
    assert bool(by.loc["i4", "counts_as_sale"]) is False and bool(by.loc["i4", "cancelled"]) is True
    assert bool(by.loc["r1", "counts_as_sale"]) is True and by.loc["r1", "document_type"] == "salesreceipt"
    assert by.loc["i1", "created_at"] == "2026-01-02T00:00:00Z"
    sent = respx.calls.last.request  # auth header on every call
    assert sent.headers["key"] == "hk"
    inv_call = next(c for c in respx.calls if c.request.url.path.endswith("/documents/invoice"))
    assert inv_call.request.url.params["starttmp"] == "1767225600"


@respx.mock
def test_holded_lines_refunds_and_contacts():
    credits = [_doc("n1", "c1", 40.0, 48.4, from_={}), {**_doc("n2", "c1", 5.0, 6.05), "draft": 1}]
    _holded_routes([_doc("i1", "c1", 100.0, 121.0, status=0)], None, credits)
    drv = get_driver("holded")
    lines = drv.read_full(config={"table": "order_lines"}, secret_value="k")
    assert list(lines["net_sales"]) == [100.0] and list(lines["quantity"]) == [2.0] and list(lines["sku"]) == ["S1"]
    refunds = drv.read_full(config={"table": "refunds"}, secret_value="k")
    assert list(refunds["refund_id"]) == ["n1"] and list(refunds["refunded_amount"]) == [40.0]  # draft credit note left out
    contacts = drv.read_full(config={"table": "contacts"}, secret_value="k")
    assert list(contacts["email"].dropna()) == ["ana@empresa.es"]


@respx.mock
def test_holded_stops_when_page_is_ignored_and_pages_when_it_is_honoured():
    # A list that answers in full whatever the page says must not loop.
    route = respx.get(f"{HD}/contacts").mock(return_value=httpx.Response(200, json=CONTACTS))
    df = get_driver("holded").read_full(config={"table": "contacts"}, secret_value="k")
    assert len(df) == 2 and route.call_count == 2
    # Two real pages.
    def reply(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        return httpx.Response(200, json={1: CONTACTS[:1], 2: CONTACTS[1:]}.get(page, []))

    route.mock(side_effect=reply)
    assert len(get_driver("holded").read_full(config={"table": "contacts"}, secret_value="k")) == 2


@respx.mock
def test_holded_errors_and_limits(_no_waiting):
    route = respx.get(f"{HD}/contacts").mock(
        side_effect=[httpx.Response(429, headers={"Retry-After": "4"}), httpx.Response(200, json=[])]
    )
    get_driver("holded").read_full(config={"table": "contacts"}, secret_value="k")
    assert 4.0 in _no_waiting
    route.mock(return_value=httpx.Response(401))
    with pytest.raises(StoreApiError) as exc:
        get_driver("holded").check_connection(config={}, secret_value="bad")
    assert exc.value.status == 401
    with pytest.raises(InvalidNameError):
        get_driver("holded").read_full(config={"table": "orders"}, secret_value=None)
    with pytest.raises(StoreApiError):
        get_driver("holded").push(config={}, secret_value="k", table="contacts", field_name="x", records=[])
