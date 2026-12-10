# design-klaviyo (WAVE9-KLAVIYO): Klaviyo (source + destination) and Holded (source)

Problem. SMBs keep customers in an email tool (Klaviyo) and invoices in an ERP (Holded, common in Spain). Without
connectors every retrain is a manual export and scores never reach the tool that sends the emails.

How real businesses do it. Email tools hold suppression (unsubscribed, bounced, spam) apart from consent; a
sync never writes to or emails suppressed people; scores live as custom profile properties that segments/flows
filter on. ERPs give net amounts without VAT; credit notes ("rectificativas") offset invoices; drafts are not sales.

What we build (same patterns as the store connectors: guarded egress client, 429 retry, page/row/time caps,
secret via the existing secret mechanism, Experimental badge).
- Klaviyo driver (`datasources/klaviyo_driver.py`): header `Authorization: Klaviyo-API-Key`, `revision: 2026-10-15`
  (overridable by `config.revision`), JSON:API cursor (`links.next`). Tables: `profiles` (consent, suppression),
  `orders` (Placed Order events in the orders shape: order_id, created_at, customer_key, net_sales, counts_as_sale),
  `email_opens`, `email_clicks`, `unsubscribes`, `events` (any metric by name). Metric name -> id lookup first.
- Klaviyo write-back through the existing governed push (opt-out first, rule, stable control marker, preview+confirm,
  background job, run log, clearing): target `profiles`, id = profile id or email (`id_property="email"`, looked up
  100 at a time), property `mymlflow_score` / `mymlflow_decision` via `PATCH /api/profiles/{id}`; clearing uses
  `meta.patch_properties.unset`.
- DECISION on Klaviyo suppressions: respected AT PUSH TIME, not copied into the workspace opt-out list. A suppressed
  profile is never written (`PushResult.skipped_ids`, counted `suppressed_at_destination`, not a failure, not
  recorded as acted on); clearing still reaches them. Reason: an email unsubscribe is not a request not to be
  scored, so it must not silently become a GDPR opt-out for the whole workspace (which would also hide them from
  lists on other channels); the `profiles` table exposes `email_suppressed` for users who want to import them.
- Holded driver (`datasources/holded_driver.py`), read only, header `key`: `contacts`, `orders` (invoice +
  salesreceipt; `net_sales` = subtotal without VAT; draft and cancelled `counts_as_sale=false`; credit notes with
  `from.id` subtracted as `returns`), `order_lines`, `refunds` (credit notes). `customer_key` = contact email
  lower-case, else contact id. Pagination by `page`, stops on an empty page or a page with nothing new.

What we don't. No Klaviyo list/segment membership, no event writes, no predictive analytics fields (stricter rate
limit); no Holded writes; no order lines/refunds for Klaviyo (value only, `net_sales_basis=klaviyo_event_value`);
no auto-detection of Holded cancelled status numbers (users can list them in `cancelled_status`); `metric` and
`cancelled_status` are API-level config, not form fields.

Unverified assumptions (docs fetched 2026-12-08 covered the rest). Klaviyo verified: Klaviyo-API-Key header,
revision header 2026-10-15, page[cursor]/links.next, events filters + include=profile, profiles filter
`greater-than(updated,...)`, `additional-fields[profile]=subscriptions`, PATCH profile body, `unset`, 429 Retry-After,
tiers. NOT verified: exact datetime literal in filters, double-quoted ids, comma = AND for several filters,
`any(email,[...])` list limit of 100, metric names `Placed Order/Opened Email/Clicked Email/Unsubscribed`,
event property names (`$value`, `OrderId`, `Items`, `$currency_code`), content-type vnd.api+json on GET.
Holded (official reference pages were not fetchable; only an unofficial OpenAPI mirror): base URL, `key` header, doc
types invoice/salesreceipt/creditnote, `starttmp` were confirmed; `page` pagination, `subtotal`/`total`/`draft`/
`status`/`from` fields, unix-second dates, contact fields and any rate limit are ASSUMED.
