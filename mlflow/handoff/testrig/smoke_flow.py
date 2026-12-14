"""image-smoke flow: bootstrap -> login -> upload -> quick classification run -> deploy best trial -> predict.

stdlib only. Runs INSIDE a container on the smoke network (see image-smoke.sh), talking to the web nginx
(so the /api proxy is exercised too) and to the api directly for the health probes.

    python -I smoke_flow.py <web_base> <api_base> <csv_path> <target_column> [timeout_s]

Prints one `STEP <name> PASS|FAIL <detail>` line per step and exits 1 on the first failure.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

WEB, API, CSV, TARGET = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/"), sys.argv[3], sys.argv[4]
TIMEOUT = int(sys.argv[5]) if len(sys.argv) > 5 else 600
EMAIL = "smoke-admin@example.com"
PASSWORD = os.environ.get("SMOKE_PASSWORD") or "smoke-" + uuid.uuid4().hex[:12]
TOKEN = ""


def call(method, url, body=None, *, raw=None, ctype=None, auth=True, timeout=60):
    data, headers = None, {}
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if raw is not None:
        data, headers["Content-Type"] = raw, ctype
    if auth and TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = r.read().decode("utf-8", "replace")
            code = r.status
    except urllib.error.HTTPError as e:
        txt, code = e.read().decode("utf-8", "replace"), e.code
    except Exception as e:  # noqa: BLE001 - connection refused etc.
        return 0, str(e)
    try:
        return code, json.loads(txt)
    except ValueError:
        return code, txt


def step(name, ok, detail=""):
    print(f"STEP {name} {'PASS' if ok else 'FAIL'} {str(detail)[:300]}", flush=True)
    if not ok:
        sys.exit(1)


def items(x):
    return x if isinstance(x, list) else (x.get("items") or x.get("trials") or [])


# 1. health ---------------------------------------------------------------------------------------------
c, b = call("GET", API + "/healthz", auth=False)
step("api /healthz", c == 200, f"{c} {b}")
c, b = call("GET", API + "/readyz", auth=False)
step("api /readyz (db ok)", c == 200, f"{c} {b}")
c, b = call("GET", WEB + "/", auth=False)
step("web / serves the SPA", c == 200 and "<div id=\"root\"" in str(b), f"{c} {str(b)[:80]}")
c, b = call("GET", WEB + "/api/v1/setup/status", auth=False)
step("web proxies /api -> api", c == 200 and "is_bootstrapped" in str(b), f"{c} {b}")

# 2. admin ----------------------------------------------------------------------------------------------
c, b = call("POST", WEB + "/api/v1/setup/bootstrap", {"email": EMAIL, "password": PASSWORD,
                                                       "display_name": "Smoke", "workspace_name": "smoke-ws"}, auth=False)
step("bootstrap admin", c == 201 and b.get("access_token"), f"{c} {str(b)[:120]}")
c, b = call("POST", WEB + "/api/v1/auth/login", {"email": EMAIL, "password": PASSWORD}, auth=False)
step("login", c == 200 and b.get("access_token"), f"{c} {str(b)[:120]}")
TOKEN = b["access_token"]
c, b = call("GET", WEB + "/api/v1/auth/me")
step("auth/me", c == 200 and b.get("email") == EMAIL, f"{c}")
c, b = call("GET", WEB + "/api/v1/workspaces")
step("list workspaces", c == 200 and len(b) >= 1, f"{c} {str(b)[:100]}")
WS = b[0]["id"]
c, b = call("POST", f"{WEB}/api/v1/workspaces/{WS}/projects", {"name": "smoke-project"})
step("create project", c == 201, f"{c} {str(b)[:100]}")
PROJ = b["id"]

# 3. dataset --------------------------------------------------------------------------------------------
bd = "----smoke" + uuid.uuid4().hex
with open(CSV, "rb") as fh:
    content = fh.read()
parts = (f'--{bd}\r\nContent-Disposition: form-data; name="name"\r\n\r\nsmoke-data\r\n'
         f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="{os.path.basename(CSV)}"\r\n'
         f"Content-Type: text/csv\r\n\r\n").encode() + content + f"\r\n--{bd}--\r\n".encode()
c, b = call("POST", f"{WEB}/api/v1/workspaces/{WS}/data-sources/upload", raw=parts,
            ctype=f"multipart/form-data; boundary={bd}", timeout=120)
step("upload dataset", c == 201 and b.get("id"), f"{c} {str(b)[:120]}")
DS = b["id"]

# 4. run ------------------------------------------------------------------------------------------------
c, b = call("POST", f"{WEB}/api/v1/projects/{PROJ}/experiments",
            {"name": "smoke-exp", "task": "classification", "target": TARGET, "setup_params": {"session_id": 1, "fold": 3}})
step("create experiment", c == 201, f"{c} {str(b)[:120]}")
EXP = b["id"]
c, b = call("POST", f"{WEB}/api/v1/experiments/{EXP}/runs",
            {"plan": "compare", "plan_params": {"include_models": ["lr", "dt"]}, "data_source_id": DS, "target": TARGET})
step("submit compare run (lr, dt)", c == 202 and b.get("id"), f"{c} {str(b)[:160]}")
RUN = b["id"]
t0, st = time.time(), "queued"
while time.time() - t0 < TIMEOUT:
    c, b = call("GET", f"{WEB}/api/v1/runs/{RUN}")
    st = b.get("status") if isinstance(b, dict) else "?"
    if st not in ("queued", "running"):
        break
    time.sleep(3)
step("run finished (worker picked it up)", st == "succeeded", f"status={st} after {int(time.time() - t0)}s {str(b)[:200] if st != 'succeeded' else ''}")
c, b = call("GET", f"{WEB}/api/v1/runs/{RUN}/trials")
ok = [t for t in items(b) if t.get("status") == "succeeded" and not t.get("is_baseline")]
step("trials succeeded", c == 200 and len(ok) >= 1, f"{c} {len(ok)} succeeded trials of {len(items(b))}")
best = ok[0]  # list is ordered by rank (best first)
TR = best["id"]

# 5. deploy + predict -----------------------------------------------------------------------------------
c, b = call("POST", f"{WEB}/api/v1/runs/{RUN}/trials/{TR}/promote", {"name": "smoke-model"})
step("promote best trial", c == 201, f"{c} {str(b)[:160]}")
PIPE = b.get("pipeline_id") or b.get("id")
slug = "smoke-" + uuid.uuid4().hex[:6]
c, b = call("POST", f"{WEB}/api/v1/pipelines/{PIPE}/deployments",
            {"name": "smoke-dep", "endpoint_slug": slug, "auth_mode": "workspace"})
step("deploy", c in (200, 201) and b.get("id"), f"{c} {str(b)[:160]}")
# a real row: first data line of the CSV, without the target column
lines = content.decode().splitlines()
hdr, vals = lines[0].split(","), lines[1].split(",")
row = {h: (float(v) if v.replace(".", "", 1).replace("-", "", 1).isdigit() else v) for h, v in zip(hdr, vals) if h != TARGET}
c, b = call("POST", f"{WEB}/api/v1/deployments/{slug}/predict", {"rows": [row]}, timeout=120)
pred = (b.get("predictions") or b.get("prediction") or b.get("results")) if isinstance(b, dict) else None
step("predict via deployment", c == 200 and pred not in (None, [], ""), f"{c} {str(b)[:200]}")
c, b = call("POST", f"{WEB}/api/v1/runs/{RUN}/trials/{TR}/predict", {"rows": [row]}, timeout=120)
step("predict via trial", c == 200, f"{c} {str(b)[:120]}")
print("FLOW ALL OK")
