"""Live Google Sheets as a data source (``kind = "google_sheets"``).

Three ways in, chosen by ``config["auth"]``:

- ``link`` (default): the sheet is shared as "anyone with the link can view". Read as CSV from
  ``docs.google.com``; no secret.
- ``api_key``: the secret is a Google API key restricted to the Sheets API; works for sheets shared
  by link. Reads through ``sheets.googleapis.com``.
- ``service_account``: the secret is the JSON key of a service account; the person shares the sheet
  with the account's e-mail address (viewer) and nothing else of theirs is reachable. The driver signs
  a short-lived assertion (RS256, scope ``spreadsheets.readonly``, read-only) and exchanges it at
  Google's token endpoint.

Only fixed Google hosts are ever contacted (the URL is built here from the spreadsheet id, never taken
from the config), through the egress-guarded client, with a byte cap, a row cap and a redirect rule
(at most two hops, only within Google). A sheet that asks for a login is reported as "not shared".
Refreshing it works like any source: ``data_refresh`` reads it again on a schedule and alerts on failure.
"""

from __future__ import annotations

import io
import json
import re
import time
from typing import Any
from urllib.parse import quote, urlsplit

from pycaret_server.datasources.base import DatasourceDriverError, ProbedConnection, SchemaDescription
from pycaret_server.datasources.http_driver import MAX_RESPONSE_BYTES, _send_capped
from pycaret_server.datasources.store_common import StoreApiError

AUTH_MODES = ("link", "api_key", "service_account")
SHEETS_HOST = "https://sheets.googleapis.com"
DOCS_HOST = "https://docs.google.com"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
MAX_ROWS = 500_000
PREVIEW_ROWS = 100
_ID = re.compile(r"[A-Za-z0-9_-]{20,100}")
_URL_ID = re.compile(r"^https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]{20,100})(?:[/?#].*)?$")
_RANGE = re.compile(r"[A-Za-z]{1,3}[0-9]{0,7}(?::[A-Za-z]{1,3}[0-9]{0,7})?")
_ALLOWED_REDIRECT = ("docs.google.com", "googleusercontent.com")

# Patched by the tests so no test touches the network.
_client_factory: Any = None


def _fail(message: str, status: int | None = None) -> StoreApiError:
    return StoreApiError(message, status=status)


def spreadsheet_id(config: dict[str, Any]) -> str:
    raw = str(config.get("spreadsheet") or "").strip()
    m = _URL_ID.match(raw)
    if m:
        return m.group(1)
    if _ID.fullmatch(raw):
        return raw
    raise _fail("Paste the link of the Google Sheet (https://docs.google.com/spreadsheets/d/...) or its id.")


def _tab(config: dict[str, Any]) -> str | None:
    tab = str(config.get("sheet") or "").strip()
    if len(tab) > 100 or any(ord(c) < 32 for c in tab):
        raise _fail("The sheet (tab) name is not valid.")
    return tab or None


def _range(config: dict[str, Any]) -> str | None:
    r = str(config.get("range") or "").strip()
    if r and not _RANGE.fullmatch(r):
        raise _fail("The range must look like A1:F200.")
    return r or None


def _auth(config: dict[str, Any]) -> str:
    a = str(config.get("auth") or "link")
    if a not in AUTH_MODES:
        raise _fail(f"The sign-in mode must be one of: {', '.join(AUTH_MODES)}.")
    return a


def _client() -> Any:
    if _client_factory is not None:
        return _client_factory()
    from pycaret_server.security.egress import guarded_http_client

    return guarded_http_client(timeout=30.0, follow_redirects=False)


def _get(client: Any, url: str, headers: dict[str, str], params: dict[str, Any] | None) -> Any:
    """GET with at most two redirects inside Google; a redirect to a login page means "not shared"."""
    for _hop in range(3):
        resp = _send_capped(client, "GET", url, headers, params, MAX_RESPONSE_BYTES)
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("location") or ""
            host = urlsplit(loc).hostname or ""
            if host == "accounts.google.com":
                raise _fail("The sheet is not shared. Share it by link (viewer) or use a service account.", 401)
            if loc.startswith("/"):
                loc = f"{DOCS_HOST}{loc}"
            elif not any(host == h or host.endswith("." + h) for h in _ALLOWED_REDIRECT):
                raise _fail("Google sent the request somewhere unexpected; it was not followed.")
            url, params = loc, None
            continue
        return resp
    raise _fail("Too many redirects from Google.")


def _check(resp: Any) -> None:
    code = resp.status_code
    if code == 200:
        return
    if code in (401, 403):
        raise _fail("Google refused access to the sheet. Share it with the account or by link, then try again.", code)
    if code == 404:
        raise _fail("The sheet or the tab was not found.", 404)
    if code == 429:
        raise _fail("Google is limiting requests right now; try again in a minute.", 429)
    raise _fail(f"Google answered with an error ({code}).", code)


def _service_token(client: Any, secret: str | None) -> str:
    if not secret:
        raise _fail("A service account key is required (paste the JSON key).")
    try:
        key = json.loads(secret)
        email, pem = str(key["client_email"]), str(key["private_key"])
    except (ValueError, KeyError, TypeError):
        raise _fail("The service account key is not a valid Google JSON key.") from None
    if key.get("token_uri") not in (None, TOKEN_URI):
        raise _fail("The service account key points at an unexpected token address.")
    import jwt

    now = int(time.time())
    try:
        assertion = jwt.encode(
            {"iss": email, "scope": SCOPE, "aud": TOKEN_URI, "iat": now, "exp": now + 600}, pem, algorithm="RS256"
        )
    except Exception:  # noqa: BLE001 - a malformed private key: say so without echoing it
        raise _fail("The service account private key could not be used.") from None
    resp = _send_capped(
        client, "POST", TOKEN_URI, {}, None, 1_000_000,
        form={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
    )
    if resp.status_code != 200:
        raise _fail("Google did not accept the service account key.", resp.status_code)
    token = (resp.json() or {}).get("access_token")
    if not token:
        raise _fail("Google did not return an access token.")
    return str(token)


def _frame(values: list[list[Any]]) -> Any:
    import pandas as pd

    if not values:
        raise DatasourceDriverError("The sheet is empty.")
    header, rows = values[0], values[1:]
    width = max([len(header)] + [len(r) for r in rows[:2000]])
    names: list[str] = []
    for i in range(width):
        name = str(header[i]).strip() if i < len(header) and str(header[i]).strip() else f"column_{i + 1}"
        while name in names:
            name += "_2"
        names.append(name)
    if len(rows) > MAX_ROWS:
        raise _fail(f"The sheet has more than {MAX_ROWS} rows; choose a smaller range.")
    padded = [list(r) + [None] * (width - len(r)) for r in rows]
    df = pd.DataFrame(padded, columns=names)
    return df.replace("", None).infer_objects()


def read_frame(config: dict[str, Any], secret: str | None) -> Any:
    sid, tab, rng, mode = spreadsheet_id(config), _tab(config), _range(config), _auth(config)
    client = _client()
    try:
        if mode == "link":
            params: dict[str, Any] = {"tqx": "out:csv"}
            if tab:
                params["sheet"] = tab
            if rng:
                params["range"] = rng
            resp = _get(client, f"{DOCS_HOST}/spreadsheets/d/{sid}/gviz/tq", {}, params)
            _check(resp)
            import pandas as pd

            text = resp.text
            if text.lstrip().lower().startswith("<!doctype html") or "<html" in text[:200].lower():
                raise _fail("The sheet is not shared. Share it by link (viewer) or use a service account.", 401)
            if text.count("\n") > MAX_ROWS:
                raise _fail(f"The sheet has more than {MAX_ROWS} rows; choose a smaller range.")
            return pd.read_csv(io.StringIO(text))
        a1 = quote(f"{tab}!{rng}" if tab and rng else (tab or rng or "A:ZZ"), safe="!:")
        if tab and not rng:
            a1 = quote(tab, safe="")
        headers: dict[str, str] = {}
        params = {"valueRenderOption": "UNFORMATTED_VALUE", "dateTimeRenderOption": "FORMATTED_STRING"}
        if mode == "api_key":
            if not secret:
                raise _fail("An API key is required.")
            params["key"] = secret
        else:
            headers["Authorization"] = f"Bearer {_service_token(client, secret)}"
        if not tab and not rng:
            # The first tab: ask for its name, then its values.
            meta = _get(client, f"{SHEETS_HOST}/v4/spreadsheets/{sid}", headers, {"fields": "sheets.properties.title", **({"key": secret} if mode == "api_key" else {})})
            _check(meta)
            sheets = (meta.json() or {}).get("sheets") or []
            if not sheets:
                raise DatasourceDriverError("The spreadsheet has no tabs.")
            a1 = quote(str(sheets[0]["properties"]["title"]), safe="")
        resp = _get(client, f"{SHEETS_HOST}/v4/spreadsheets/{sid}/values/{a1}", headers, params)
        _check(resp)
        return _frame((resp.json() or {}).get("values") or [])
    finally:
        client.close()


class GoogleSheetsDriver(ProbedConnection):
    kind = "google_sheets"

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        df = read_frame({**config, "range": config.get("range") or "A1:Z50"}, secret_value) if _auth(config) != "link" else read_frame(config, secret_value)
        if len(df.columns) == 0:
            raise DatasourceDriverError("The sheet has no columns.")

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        mode = _auth(config)
        if mode == "link":
            return [_tab(config) or "Sheet1"]
        sid = spreadsheet_id(config)
        client = _client()
        try:
            headers: dict[str, str] = {}
            params: dict[str, Any] = {"fields": "sheets.properties.title"}
            if mode == "api_key":
                params["key"] = secret_value or ""
            else:
                headers["Authorization"] = f"Bearer {_service_token(client, secret_value)}"
            resp = _get(client, f"{SHEETS_HOST}/v4/spreadsheets/{sid}", headers, params)
            _check(resp)
            return [s["properties"]["title"] for s in (resp.json() or {}).get("sheets", [])][:200]
        finally:
            client.close()

    def introspect(self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20) -> SchemaDescription:
        df = read_frame(config, secret_value)
        cols = [
            {
                "name": str(c),
                "dtype": str(df[c].dtype),
                "nullable": bool(df[c].isna().any()),
                "sample": (None if df[c].dropna().empty else _plain(df[c].dropna().iloc[0])),
            }
            for c in df.columns
        ]
        head = df.head(min(sample_rows, PREVIEW_ROWS))
        return SchemaDescription(
            columns=cols,
            row_count=len(df),
            byte_count=None,
            sample_rows=[{str(k): _plain(v) for k, v in r.items()} for r in head.to_dict("records")],
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        return read_frame(config, secret_value)


def _plain(v: Any) -> Any:
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
    except ImportError:  # pragma: no cover
        pass
    return v if isinstance(v, str | int | float | bool) or v is None else str(v)
