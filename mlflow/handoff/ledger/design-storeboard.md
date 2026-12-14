# Design note: "My store" / "Mi tienda" (WAVE9-STOREBOARD, 2026-12-08)

Branch `feat/studio-v2-storeboard` (worktree `sv2-storeboard`, from int20 1a8672bb).
Source: market research 2026-12-07 rows 9 + 10 and section 3 ("start with a fixed 'My store'
template with the customer-pack KPIs"); reuses custfix, drvfix, forecastfix, recfix and actmon.

## Problem
An SME owner without a data scientist does not open a model, a run or a dataset profile. They want
one page on Monday morning: how did last week go, why, what is coming, who to call, and did last
month's calls work. Today those answers live on five screens (My customers, Why it changed, a
forecast run, the recommender tab, the deployment monitor) and none of them reach the owner's inbox.

## How real businesses do it
Shopify's home / Analytics overview, Lightspeed and Square dashboards: a fixed set of tiles
(net sales, orders, AOV, returning-customer rate) for "last week vs previous / same week last year".
Hex and Dataiku Stories push a refreshed page by email on a schedule. DataRobot Applications and
KNIME data apps are generic builders, which the research says is a slope into BI. We follow the
fixed-template route: one page per workspace, no editor.

## What we build
- **One board per workspace** (`store_boards`, unique `workspace_id`): the orders source, its
  column mapping (inherited from a customer-pack recipe on that source when there is one, so
  refunds, tax and guests mean the same thing), the period unit (week by default, or month), the
  language, the timezone and optional pinned forecast run / recommender. `latest` holds the last
  computed board (JSON), `built_at` is "updated at".
- **Blocks**, each `{status: ready | missing | error, reason?, action?, ...}` so the page degrades
  block by block with a plain explanation and one action:
  1. **KPIs**: from the cleaned orders (`customers.orders.clean_orders`): net sales, orders,
     customers, new vs returning, average order value, for the last complete week (or month) vs the
     previous one and vs the same period last year (52 weeks back, drivers' `resolve_sides`). The
     year-ago column only appears when the data covers it (13+ months, drivers' rule).
  2. **What changed and why**: the drivers engine on the cleaned orders (net sales, dimensions:
     new vs returning, channel, product when mapped), basis `auto`, deterministic template text.
     If the workspace already has an LLM-written saved summary on the same orders source, its text
     is shown below, labelled "Written by your AI assistant - advisory" (never on the public link).
     The board never calls an LLM itself.
  3. **Sales forecast**: the newest succeeded forecasting run (or the pinned one). Its best model
     forecasts the periods after the data it was trained on (a model fitted on the training part
     is asked for the steps after the test window). Models that need extra columns for future
     dates (calendar / exogenous) are not extrapolated: the block says so and links to the run.
     No forecast: CTA to the "Daily store sales" use-case template (the /start question flow is
     not on this branch).
  4. **Customers at risk this week**: the customer pack's overdue list: count, the money they spent
     in the last 12 months ("money at stake", a fact, not a prediction), the suggested 10% control
     group, and a link to My customers on that source's Overdue tab. No names on the board at all.
  5. **What to offer them**: with a recommender, the products it suggests most often to those
     at-risk customers (product names and counts only).
  6. **Did past lists work**: actmon outcomes of the workspace's deployments: per recent list with
     outcomes, the positive rate of acted vs control and the difference.
- **Refresh**: built on save, on "Refresh now", after the orders source refreshes with changed data
  (hook next to the recommender refresh in `data_refresh.run_after_refresh`, the manual refresh and
  "accept held version"), and weekly (APScheduler cron, Monday 07:00 board timezone, job `sb:<id>`).
- **Share**: the run-share mechanism re-used for a board link: 32-byte token, SHA-256 stored, 7/30/90
  days (or never), workspace "public sharing" switch honoured (turning it off revokes the link),
  link dies when its creator leaves, same headers, rate limits and server-rendered page without
  scripts. URLs: `/s/store/<token>` (page) and `/api/v1/public/shares/store/<token>` (JSON), both
  already proxied by nginx. The public payload is a whitelist of aggregate numbers; the advisory
  LLM text, source names and ids are left out.
- **Weekly email**: opt-in per member, for themselves only (`PUT .../store-board/subscription`),
  verified addresses only (`pred_schedules.recipients`), sent after the weekly build via
  `mailer.send_email`, with an unsubscribe link `/s/u/<token>` (HMAC of board + user with the
  server secret; GET shows a confirm button, POST unsubscribes, so mail scanners cannot unsubscribe).
- en + es UI, HelpTips <= 320 chars, coded errors en + es, docs en + es, pytest + vitest.

## API
- `GET /workspaces/{ws}/store-board` (member): `{board | null, suggestion: {orders_source_id}}`.
- `PUT /workspaces/{ws}/store-board` (writer, rate limited): create / update and build.
- `POST /workspaces/{ws}/store-board/refresh` (writer, rate limited), `DELETE` (writer).
- `PUT /workspaces/{ws}/store-board/subscription` `{weekly_email}` (member, own address; demo blocked).
- `POST|DELETE /workspaces/{ws}/store-board/share` (writer; demo blocked).
- Public: `GET /api/v1/public/shares/store/{token}`, `GET /s/store/{token}`, `GET|POST /s/u/{token}`.

## What we don't build
No dashboard editor, no custom tiles, no LLM call from the board, no PDF (the public page prints
cleanly from the browser; the model report PDF pipeline is per model), no per-customer data on the
board or in mail, no "List-Unsubscribe" header (the mailer has no header hook), no new dependencies.

## Limits
Orders read with the customer-pack caps; drivers with its time limit; one board per workspace;
refresh / save rate limited per user; forecast horizon = the run's own horizon (max 60 points
shown); outcomes: up to 3 deployments x 3 lists.

## Open questions
1. Week starts Monday and the weekly build runs Monday 07:00 board time: OK for LatAm/ES.
2. "Money at stake" = their last-12-month spend (fact). An alternative is the value model's
   prediction, which needs a built pack project.
3. Nav: entry from Data (secondary action), My customers and the workspace project page; not a
   sidebar item (would change the 7-item nav that other branches also edit).
