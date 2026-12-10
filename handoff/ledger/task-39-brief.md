## Task 39: Data step — upload CSV, Excel or Parquet, and connect a database, from one place

**Context.** The owner's core idea: "connect a dataset, from any database or a
CSV or Excel file". The API already supports `POST
/workspaces/{ws}/data-sources/upload` (CSV), `/upload-excel` (.xlsx/.xls via the
optional `excel` extra) and a Parquet upload (check `api/data_sources.py` for
the exact route), plus database connections (`api/connections.py`, the
`Connections.tsx` page, drivers for Postgres, MySQL, SQL Server, Oracle,
BigQuery, Snowflake, Redshift, HTTP with a stable/experimental `maturity`
label from `GET /datasource-kinds`). The Data step UI
(`apps/web/src/components/DataSourcesSection.tsx` — its upload dialog) accepts
only `.csv`, and database sources live on a separate page.

**Do:**
1. One "Add data" entry point in `DataSourcesSection` (Studio v2 style) with
   two tabs via `SegmentedControl`: **Upload a file** and **Connect a
   database**.
2. Upload: a drop zone + file picker accepting `.csv`, `.xlsx`, `.xls`,
   `.parquet`; route to the right endpoint by extension; for Excel, if the
   API exposes sheet selection, offer a sheet picker (otherwise first sheet,
   stated in the UI); show upload progress, size limit from the server
   error, and clear errors (e.g. 422 when the `excel` extra is not installed:
   "Excel support isn't installed on this server").
3. Connect a database: pick a connector kind (list from `GET
   /datasource-kinds`, with the "Experimental" badge for experimental
   kinds), reuse an existing saved connection or create one inline (the
   same fields and secret handling the Connections page uses — reuse its
   form component if one exists, otherwise extract one), "Test connection",
   then choose a table or write a SQL query (whatever the API supports for
   creating a data source from a connection), preview the first rows, and
   register it as a data source in the workspace.
4. Replace the remaining `window.confirm` on data-source delete with the
   in-app `Dialog`.
5. Tests: extension routing for each file type; Excel-extra-missing error;
   database flow (kind list with experimental badge, test connection success
   and failure, table/query selection, preview, register); delete confirm
   dialog. Pristine test output (mock APIs).
6. Release-notes text in the report (do not edit docs/revamp).

**Depends on:** Tasks 15, 21 (both merged).
