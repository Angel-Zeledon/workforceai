# task-recfix report (BIZFIX-RECSYS, finding BA-P8)

Branch feat/studio-v2-recsys (worktree sv2-recsys), base db48e607. Commits: dd9924dd (backend), 1c058828 (web + docs).
Submitted, awaiting controller: **recfix-py1** (test_recsys_engine, test_recommenders_api, test_error_codes, test_public_api, test_data_refresh) and **recfix-ci1 ALL**. Nothing was run locally.

## BA-P8 -> what changed
(a) Catalogue. New table `recommender_catalog_items` (item, available, discontinued, category, margin) + columns on `recommenders` (allow_repeat, auto_refresh, refresh_info, catalog_updated_at, catalog_summary). Migration f2a6d8c4b1e3 on top of e4b7c9d2a6f1, reversible, batch ops for SQLite (single head asserted in a test). API: PUT/GET/DELETE /recommenders/{id}/catalog (editor+ to write, rate-limited with the build bucket, 50,000-product cap, coded errors recsys_catalog_invalid / recsys_catalog_too_big en+es). Out-of-stock or discontinued products are removed from recommend (known customers, cold-start best sellers) and from similar, at serving time, no rebuild. UI: card section "Business rules" with CSV upload (es/en headers, any separator).
(b) Buy again. prepare() measures the share of customer-product pairs seen on more than one row (metrics.repeat; threshold 15%). Default = detected; user override via PATCH /recommenders/{id} {allow_repeat: true|false|null}, also accepted at create. `exclude_seen` in /recommend is now optional: empty follows the recommender, an explicit value still wins (old clients unchanged). Old recommenders have no repeat metrics, so they keep excluding seen products. The offline test hides whole pairs, so it cannot measure repeats; the API says `repeat.evaluated=false` and the UI says so.
(c) New products + refresh. Catalogue products with no history take about 1 slot in 5 (min 1), ranked by the customer's categories, then category popularity, then margin; each item now carries `source` (model/popular/new); `include_new:false` turns it off. Auto refresh: `auto_refresh` flag; `data_refresh.run_after_refresh` (changed, not held) calls `refresh_recommenders_for_source`, which rebuilds in place (same id/endpoint/settings/catalogue), uses the same build locks, records `refresh_info`, and on failure keeps the old model. Link/DB sources read their active snapshot. Manual: POST /recommenders/{id}/refresh.
Docs en+es updated (the "does not update itself" sentences replaced, new Business rules and Keeping it up to date sections, new error codes). Help tips: recsysBuyAgain, recsysCatalogue, recsysAutoRefresh.

## Tests
Engine: repeat detection, buy-again suggestions, hidden products for known/unknown customers and similar, new-product ranking by category then margin. API: catalogue hide/restore, roles, validation, size cap, new products, repeat default/override/null/explicit, create options, auto refresh through run_after_refresh (new product learned, manual one untouched, unchanged does nothing), failed refresh keeps the model, manual refresh, delete removes catalogue, migration up/down. Web: rules card (repeat radios, summary, auto-update, upload) and CSV parser.

## recsys-py3 failure (test_similar_items_share_the_group) - fixed at the root
Cause: ALS regularisation (0.1) was too low, so item factors were noisy and the similar-products result changed with the seed (2 to 5 of 5 in the group, measured locally with a small numpy script, no pytest). Fix: default `reg` 5.0 in `engine.als` (seed was already fixed; 5 seeds x 3 products now give 15/15 group hits, and the offline precision on the synthetic orders is unchanged: 0.215 vs 0.0525 for best sellers). The assertion stays at >= 3, not loosened.

## Manual refresh (controller decision)
POST /data-sources/{id}/refresh and "accept held version" now also rebuild the auto_refresh recommenders of that source (same function as the scheduled path, `data_refresh.refresh_recommenders_after_change`); only when the data changed and was not held. The manual response carries `refresh.recommenders`. Test: test_manual_data_refresh_also_updates_recommenders. Runs: recfix-py2 (recsys tests + test_error_codes + test_data_refresh); recfix-ci1 is from the earlier commit (web unchanged since).

## Open questions for the owner
1. 15% repeat threshold and "1 slot in 5" for new products are my defaults.
2. Catalogue is per recommender (re-upload after creating a new one) and JSON/CSV only; a link to a live product table (Shopify connector) would be a follow-up.
3. (decided) manual data-source refresh also rebuilds auto_refresh recommenders.
4. The global-timeline leakage in evaluation (also in BA-P8 text) was not in the assigned change and is untouched.

## Web run
recfix-ci1 failed only on a syntax error in my recsys.test.tsx (newlines inside string literals); fixed, plus the file is now read with FileReader (jsdom-safe). Resubmitted as recfix-ci2 (ALL), awaiting controller. recfix-py2 was green.

Correction: my first fix for the web test did not apply (the shell mangled backslashes), so recfix-ci2 ran on the still-broken test file. The real fix is commit after 536e5624; resubmitted as **recfix-ci3 ALL**. Please cancel/ignore recfix-ci2.
