"""Transport behaviour: auth headers, retries, Retry-After, error classes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
import respx

from mlflow_es import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    Client,
    ConfigurationError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
)
from mlflow_es._http import parse_retry_after

BASE = "https://api.test"


@pytest.fixture
def sleeps() -> list[float]:
    return []


def _client(sleeps: list[float], **kw) -> Client:
    c = Client(BASE, api_key="pck_test", **kw)
    c._http.sleep = sleeps.append
    return c


@respx.mock
def test_api_key_sent_in_configured_header(sleeps):
    route = respx.get(f"{BASE}/api/v1/workspaces").mock(return_value=httpx.Response(200, json=[]))
    _client(sleeps).workspaces.list()
    req = route.calls.last.request
    assert req.headers["X-API-Key"] == "pck_test"
    assert "x-pycaret-key" not in req.headers
    assert "authorization" not in req.headers
    assert req.headers["user-agent"].startswith("mlflow-es-python/")


@respx.mock
def test_api_key_as_bearer_and_custom_prefix(sleeps):
    route = respx.get(f"{BASE}/v2/workspaces").mock(return_value=httpx.Response(200, json=[]))
    _client(sleeps, api_key_header="Authorization", api_prefix="/v2").workspaces.list()
    assert route.calls.last.request.headers["authorization"] == "Bearer pck_test"


@respx.mock
def test_token_auth(sleeps):
    route = respx.get(f"{BASE}/api/v1/auth/me").mock(
        return_value=httpx.Response(200, json={"id": "u1", "email": "a@b.c"})
    )
    me = Client(BASE, token="jwt.x.y", api_key="").auth.me()
    assert me.email == "a@b.c"
    assert route.calls.last.request.headers["authorization"] == "Bearer jwt.x.y"


def test_env_configuration(monkeypatch):
    monkeypatch.setenv("MLFLOW_ES_URL", "https://env.test/")
    monkeypatch.setenv("MLFLOW_ES_API_KEY", "pck_env")
    monkeypatch.setenv("MLFLOW_ES_API_PREFIX", "/api/v9")
    c = Client.from_env()
    assert c.base_url == "https://env.test"
    assert c._http.url("/x") == "https://env.test/api/v9/x"
    assert c._http.headers["X-API-Key"] == "pck_env"


def test_missing_credentials(monkeypatch):
    monkeypatch.delenv("MLFLOW_ES_API_KEY", raising=False)
    monkeypatch.delenv("MLFLOW_ES_TOKEN", raising=False)
    with pytest.raises(ConfigurationError):
        Client(BASE)


@respx.mock
def test_login_exchanges_password_for_token():
    respx.post(f"{BASE}/api/v1/auth/login").mock(
        return_value=httpx.Response(200, json={"access_token": "jwt1", "refresh_token": "r"})
    )
    c = Client.login("a@b.c", "pw", base_url=BASE)
    assert c._http.headers["Authorization"] == "Bearer jwt1"


@pytest.mark.parametrize(
    ("status", "cls"),
    [
        (400, BadRequestError),
        (401, AuthenticationError),
        (403, PermissionDeniedError),
        (404, NotFoundError),
        (409, ConflictError),
        (422, BadRequestError),
    ],
)
@respx.mock
def test_errors_are_classified(sleeps, status, cls):
    respx.get(f"{BASE}/api/v1/workspaces/w").mock(
        return_value=httpx.Response(
            status, json={"detail": "nope"}, headers={"X-Request-ID": "req-9"}
        )
    )
    with pytest.raises(cls) as info:
        _client(sleeps).workspaces.get("w")
    assert info.value.status_code == status
    assert info.value.detail == "nope"
    assert info.value.request_id == "req-9"
    assert sleeps == []  # 4xx (other than 429) is never retried


@respx.mock
def test_429_retries_honouring_retry_after(sleeps):
    route = respx.get(f"{BASE}/api/v1/workspaces").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}, json={"detail": "slow down"}),
            httpx.Response(200, json=[{"id": "w1", "name": "Default"}]),
        ]
    )
    ws = _client(sleeps).workspaces.list()
    assert [w.id for w in ws] == ["w1"]
    assert sleeps == [7.0]
    assert route.call_count == 2


@respx.mock
def test_429_post_is_retried_too(sleeps):
    route = respx.post(f"{BASE}/api/v1/workspaces").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "1"}),
            httpx.Response(201, json={"id": "w2", "name": "x"}),
        ]
    )
    assert _client(sleeps).workspaces.create("x").id == "w2"
    assert route.call_count == 2


@respx.mock
def test_429_gives_up_when_retry_after_too_long(sleeps):
    respx.get(f"{BASE}/api/v1/workspaces").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "3600"})
    )
    with pytest.raises(RateLimitError) as info:
        _client(sleeps).workspaces.list()
    assert info.value.retry_after == 3600
    assert sleeps == []


@respx.mock
def test_5xx_get_retries_with_backoff_then_raises(sleeps):
    route = respx.get(f"{BASE}/api/v1/workspaces").mock(
        return_value=httpx.Response(502, text="bad gateway")
    )
    with pytest.raises(ServerError):
        _client(sleeps, max_retries=2, backoff_factor=1.0).workspaces.list()
    assert route.call_count == 3
    assert len(sleeps) == 2
    assert 1.0 <= sleeps[0] <= 1.25 and 2.0 <= sleeps[1] <= 2.5


@respx.mock
def test_5xx_post_not_retried_unless_503(sleeps):
    # A POST without an Idempotency-Key (e.g. register / deploy / create workspace)
    # may already have taken effect when a 5xx arrives: never resent.
    route = respx.post(f"{BASE}/api/v1/pipelines/p/deployments").mock(
        return_value=httpx.Response(502)
    )
    with pytest.raises(ServerError):
        _client(sleeps).deployments.create("p", "slug-v1")
    assert route.call_count == 1

    route503 = respx.post(f"{BASE}/api/v1/workspaces").mock(
        side_effect=[httpx.Response(503), httpx.Response(201, json={"id": "w", "name": "x"})]
    )
    assert _client(sleeps).workspaces.create("x").id == "w"
    assert route503.call_count == 2


@respx.mock
def test_connect_error_retried_then_wrapped(sleeps):
    respx.get(f"{BASE}/api/v1/workspaces").mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(APIConnectionError):
        _client(sleeps, max_retries=1).workspaces.list()
    assert len(sleeps) == 1


def test_parse_retry_after_http_date():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    stamp = format_datetime(now + timedelta(seconds=30), usegmt=True)
    assert parse_retry_after(stamp, now=now) == pytest.approx(30)
    assert parse_retry_after("garbage") is None
    assert parse_retry_after(None) is None


@respx.mock
def test_download_redirect_drops_credentials(sleeps, tmp_path):
    respx.get(f"{BASE}/api/v1/runs/r/trials/t/download").mock(
        return_value=httpx.Response(302, headers={"Location": "https://s3.test/obj?sig=1"})
    )
    s3 = respx.get("https://s3.test/obj").mock(return_value=httpx.Response(200, content=b"PKL"))
    out = _client(sleeps).runs.download_trial("r", "t", tmp_path / "m.pkl")
    assert out.read_bytes() == b"PKL"
    sent = s3.calls.last.request.headers
    assert "x-api-key" not in sent and "authorization" not in sent


@respx.mock
def test_legacy_key_header_still_configurable(sleeps, monkeypatch):
    monkeypatch.setenv("MLFLOW_ES_API_KEY_HEADER", "X-PyCaret-Key")
    route = respx.get(f"{BASE}/api/v1/workspaces").mock(return_value=httpx.Response(200, json=[]))
    _client(sleeps).workspaces.list()
    assert route.calls.last.request.headers["X-PyCaret-Key"] == "pck_test"


@respx.mock
def test_create_run_sends_idempotency_key_and_reuses_it_on_retry(sleeps):
    route = respx.post(f"{BASE}/api/v1/experiments/e/runs").mock(
        side_effect=[
            httpx.Response(502),
            httpx.ReadTimeout("slow"),
            httpx.Response(409, json={"detail": "request with this Idempotency-Key in progress"}),
            httpx.Response(202, json={"id": "r1", "status": "queued"}),
        ]
    )
    run = _client(sleeps, max_retries=3).runs.create("e", sklearn_dataset="iris")
    assert run.id == "r1" and route.call_count == 4
    keys = {c.request.headers["idempotency-key"] for c in route.calls}
    assert len(keys) == 1 and len(keys.pop()) >= 32


@respx.mock
def test_explicit_idempotency_key_and_batch(sleeps, tmp_path):
    runs = respx.post(f"{BASE}/api/v1/experiments/e/runs").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    _client(sleeps).runs.create("e", sklearn_dataset="iris", idempotency_key="nightly-2026-11-21")
    assert runs.calls.last.request.headers["idempotency-key"] == "nightly-2026-11-21"

    f = tmp_path / "x.csv"
    f.write_bytes(b"x\n1\n")
    batch = respx.post(f"{BASE}/api/v1/deployments/m-v1/batch").mock(
        side_effect=[
            httpx.Response(504),
            httpx.Response(202, json={"id": "b1", "status": "queued"}),
        ]
    )
    assert _client(sleeps).deployments.batch_predict("m-v1", f).id == "b1"
    assert len({c.request.headers["idempotency-key"] for c in batch.calls}) == 1


@respx.mock
def test_plain_post_without_idempotency_key_still_not_retried_on_409(sleeps):
    route = respx.post(f"{BASE}/api/v1/workspaces").mock(
        return_value=httpx.Response(409, json={"detail": "exists"})
    )
    with pytest.raises(ConflictError):
        _client(sleeps).workspaces.create("x")
    assert route.call_count == 1 and "idempotency-key" not in route.calls.last.request.headers


@respx.mock
def test_rate_limit_headers_are_exposed(sleeps):
    respx.get(f"{BASE}/api/v1/workspaces").mock(
        return_value=httpx.Response(
            200,
            json=[],
            headers={
                "X-RateLimit-Limit": "600",
                "X-RateLimit-Remaining": "12",
                "X-RateLimit-Reset": "7",
            },
        )
    )
    c = _client(sleeps)
    c.workspaces.list()
    assert c.rate_limit == {"limit": 600, "remaining": 12, "reset": 7.0}
