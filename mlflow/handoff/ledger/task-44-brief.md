# Task 44: "Deploy & export" panel (web)

Owner (2026-11-11): users choose where to run their model — our server, any
cloud, or just download the model file.

## Do
On the Results screen (`/runs/:runId/results`, `RunResults.tsx`) and on the
trial detail page, add a **Deploy & export** panel for a chosen succeeded,
non-baseline trial (default: the best one), in the Studio v2 style, with
three tabs (`Tabs` primitive):

1. **Download** — buttons for the model as-is: joblib, pickle, ONNX (disable
   with a reason when the server says ONNX isn't available for this model),
   and the full bundle (zip: pipeline + Python script + requirements +
   schema + README). Use the existing trial export route (`format=…`). A
   short trust note: "Model files run code when loaded — only load files you
   trust."
2. **Deploy anywhere** — a card per target (Docker, AWS ECS, AWS SageMaker,
   Azure Container Apps, Google Cloud Run, Kubernetes) with a platform icon
   (lucide generic icons — no brand logos), one-line description, "Download
   kit" (`export/kit?target=…`), and an expandable "How to deploy" section
   rendering the target's key steps (fetch them from the kit README section
   if the API exposes it; otherwise a concise static summary per target that
   points to the README inside the zip). Security note: "The service has no
   authentication — put it behind your gateway or a private network."
3. **Monitor it** — register this trial as an external deployment
   (`POST /workspaces/{ws}/external-deployments` with name + platform),
   show the ingestion key ONCE in a copy-to-clipboard field with a clear
   "you won't see this again" warning, show `monitor_url`, the two env vars
   for the kit (`PYCARET_MONITOR_URL`, `PYCARET_MONITOR_KEY`) and a
   copyable `pycaret-monitor` SDK snippet (Python, ~8 lines). List existing
   external deployments for this trial with rotate-key and delete (in-app
   Dialog confirm), and a link to their monitoring/drift view.
   Also keep the existing in-house "Deploy on PyCaret" action (promote to a
   Deployment) as the first card of tab 2 if the page had it, so all
   deployment options live in one place.

Also: the RunResults "best model" selection must exclude baseline trials
(`is_baseline` — added by the baseline-model task; if the field isn't in the
API types yet, add it as optional and exclude when true).

## Tests
Download buttons hit the right URLs; ONNX disabled state; kit buttons per
target; register flow shows the key once and hides it after leaving; rotate +
delete with confirm; SDK snippet contains the monitor URL; baseline excluded
from best. Pristine output (mock APIs). typecheck/lint/test/build green.

## Constraints
Global constraints (tokens, Geist, lucide, no emojis/glyphs, light+dark,
375px, English). No backend changes unless a contract gap blocks the UI — then
the smallest route + test, and say so. Release-notes text in the report.
