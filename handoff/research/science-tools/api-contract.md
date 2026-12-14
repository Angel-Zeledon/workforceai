# Science API contract (backend implemented by the lead; web and SDK are built against this)

All paths under `/api/v1`. `{ws}` = workspace id. Errors are the platform's coded errors
(`{"detail", "code", "params"}`); every `science_*` error carries `params.detail` (English sentence)
and `params.detail_es` (Spanish sentence): errors.json templates are `{{detail}}` / `{{detail_es}}`.
Codes: science_bad_input, science_expression_invalid, science_numeric_failure, science_unsupported,
science_missing_dependency (params.package), science_too_large, science_timeout (params.seconds),
science_memory, science_busy (429), science_tool_failed, science_tool_not_found,
science_not_found, science_cap_reached (params.limit, params.what), science_sweep_invalid,
science_dataset_unavailable, science_export_format.

## Catalog
`GET /science/catalog` ->
```
{"areas": [{"id": "stats", "title": {"en","es"}, "help": {"en","es"}}],
 "tools": [{"id": "stats.ttest", "area": "stats", "title": {en,es}, "summary": {en,es},
            "params": [{"name","kind","label":{en,es},"help":{en,es},"required","default",
                        "choices":[{"value","label":{en,es}}],"min","max","table_param","multi","unit"}],
            "example": {...}, "heavy": false, "dependencies": ["rdkit"]}],
 "optional": {"rdkit": true, "pint": false}}      # which optional libraries the server has
```
Param kinds: number, integer, text, textarea, choice, bool, expression, numbers, table, column, smiles, file, json.
- `table` value: `{"columns": {"x": [..], "y": [..]}}` (pasted / typed) or `{"dataset_id": "<data source id>", "select": ["x","y"]}`.
- `column` value: a column name of the `table_param` table (`multi` -> list of names).
- `numbers` value: list of numbers or a string "1, 2.5 3".
- `file` value: `{"filename": str, "content_b64": str}`.
- `smiles` value: string (one per line for lists).

## Limits
`GET /workspaces/{ws}/science/limits` -> `{"seconds", "max_seconds", "sweep_points", "sweep_points_ceiling",
"saved_reports", "saved_reports_used", "history_keep", "max_input_mb", "max_rows"}` (null = unlimited).

## Dataset columns for `table` params
`GET /workspaces/{ws}/science/datasets/{data_source_id}/columns` -> `{"columns": [{"name","kind"}], "rows": int}`

## Runs
`POST /workspaces/{ws}/science/run` body `{"tool": "stats.ttest", "params": {...}, "name"?: str}` ->
```
{"id","workspace_id","tool","area","name","params","status":"succeeded","duration_ms",
 "result": {"blocks": [...], "metrics": {"name": 0.5}, "warnings": [ {en,es} | str ]},
 "tracking_run_id": null, "created_by": {"id","name"}, "created_at"}
```
`GET /workspaces/{ws}/science/runs?tool=&area=&limit=50&offset=0` -> `{"items": [{id, tool, area, name, metrics, duration_ms, tracking_run_id, created_at, created_by}], "total"}`
`GET .../runs/{id}` (full as above) · `PATCH .../runs/{id}` `{"name"}` · `DELETE .../runs/{id}`
`POST .../runs/{id}/track` body `{"project_id": str, "name"?: str}` -> `{"tracking_run_id","experiment_id","project_id"}` (a tracking run with params, metrics, tags and files result.json + result.tex).

### Result blocks (all labels are a plain string or `{"en","es"}`)
- `{"type":"table","title","columns":[label],"rows":[[...]],"note","truncated"}`
- `{"type":"scalars","title","items":[{"label","value","unit"}]}`
- `{"type":"plot","title","series":[{"name","kind":"line|scatter|bar|step|band","x":[],"y":[],"y_lo"?,"y_hi"?}],"x_label","y_label","x_log","y_log"}`
- `{"type":"heatmap","title","z":[[...]],"x":[],"y":[],"x_label","y_label"}`
- `{"type":"equation","label","latex","mathml"}` (mathml is a `<math>` element built by SymPy / the server; render by sanitising: parse with DOMParser and keep only MathML elements/attributes, drop everything else)
- `{"type":"text","text"}` (string or {en,es})
- `{"type":"molecule","smiles","svg","label"}` (svg produced by RDKit on the server; sanitise: drop script/foreignObject/on* attributes before inserting)

## Sweeps
`POST /workspaces/{ws}/science/sweeps` body:
```
{"name": str, "tool": "numeric.ode_ivp", "base_params": {...},
 "axes": [{"param": "k", "mode": "values", "values": [0.1, 0.2]},
          {"param": "T", "mode": "linear"|"log", "start": 1, "stop": 10, "count": 5}],
 "method": "grid"|"lhs"|"sobol"|"random", "samples": 50 (lhs/sobol/random only; axes then use start/stop, mode linear|log),
 "seed": 0, "output_metric": "name of a key of result.metrics" | null, "backend": "local"|"agents"}
```
-> sweep `{"id","name","tool","status":"queued|running|succeeded|failed|cancelled","backend","method","total","done","failed",
"axes","base_params","output_metric","created_by","created_at","finished_at"}`.
`GET /workspaces/{ws}/science/sweeps` -> `{"items":[sweep], "total"}` · `GET .../sweeps/{id}` -> sweep + `"points": [{"index","params":{varied only},"status":"queued|running|succeeded|failed","metrics":{},"error":{"code","detail","detail_es"}|null}]`
`POST .../sweeps/{id}/cancel` · `DELETE .../sweeps/{id}` · `POST .../sweeps/{id}/track` `{"project_id"}` -> tracking run per sweep (parent) with the table logged.
Compute agents advertise `frameworks.science_v1` and use `/agent/science/claim`, `/agent/science/tasks/{id}/result`, `/agent/science/tasks/{id}/heartbeat` (lead implements).

## Reports
`POST /workspaces/{ws}/science/reports` `{"name","blocks":[...]}` · `GET .../reports` -> `{"items":[{id,name,updated_at,blocks_count}],"total"}` · `GET .../reports/{id}` -> `{"id","name","blocks":[...],"created_at","updated_at"}` · `PATCH` (name and/or blocks) · `DELETE`
Report blocks: `{"type":"heading","text"}`, `{"type":"text","text"}` (Markdown subset: paragraphs, **bold**, *italic*, `code`, lists, inline `$latex$` and display `$$latex$$`), `{"type":"equation","latex"}`, `{"type":"run","run_id","blocks"?: [indices]}` (embeds the stored run result: its tables, scalars, equations and plots (plots exported as data tables), plus the tool, parameters and time for reproducibility).
`GET .../reports/{id}/export?format=md|tex|html` -> file download (`Content-Disposition: attachment`), HTML uses MathML (self-contained, no scripts), `.tex` compiles with `amsmath`.
`POST /workspaces/{ws}/science/latex` `{"latex"}` -> `{"mathml"}` (LaTeX subset to MathML for live previews).
